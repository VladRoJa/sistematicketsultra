"""Prepare a Campaign V2 audience from the existing per-branch cobranza XLSX files.

This service never contacts iVentas. The daily report remains successful even
when campaign preparation is impossible (for example, no template is assigned).
"""
from __future__ import annotations

import io
import os
import re
import unicodedata
from datetime import date
from pathlib import Path
from typing import Any

from openpyxl import Workbook, load_workbook

from app.extensions import db
from app.models.marketing import MarketingCampaignV2ORM
from app.services.marketing_phone import normalize_phone
from app.services.marketing_campaign_v2_channel_routing_service import (
    CampaignV2SenderRoutingConflict, resolve_configured_outbound_binding,
)
from app.services.marketing_campaign_v2_excel_import_service import (
    freeze_excel_campaign,
    preview_excel_campaign,
)
from app.services.marketing_campaign_v2_dispatch_branch_service import resolve_dispatch_branch_key
from app.services.marketing_campaign_v2_dispatch_config_service import (
    resolve_dispatch_channel_binding,
    resolve_dispatch_template,
    template_allows_channel,
)

CAMPAIGN_PREFIX = "COBRANZA RECURRENTE RECHAZADOS"
JOB_KEY = "cobranza_recurrente_rechazados"
PHONE_HEADERS = {
    "telefono", "telefono 1", "telefono celular", "celular",
    "numero telefonico", "numero de telefono", "numero de celular",
    "telefono socio", "tel",
}
MEMBER_ID_HEADERS = {"idsocio", "id socio", "id del socio"}


class CobranzaCampaignPreparationError(ValueError):
    pass


class AllContractPauseExcluded(CobranzaCampaignPreparationError):
    def __init__(self, exclusions):
        super().__init__("CONTRACT_PAUSE_NO_ELIGIBLE_RECIPIENTS")
        self.exclusions = exclusions


class NoUnambiguousMemberIdentity(CobranzaCampaignPreparationError):
    def __init__(self, exclusions):
        super().__init__('No hay identidades de socio inequivocas.')
        self.exclusions = exclusions


def _header(value: object) -> str:
    value = unicodedata.normalize("NFKD", str(value or ""))
    value = "".join(char for char in value if not unicodedata.combining(char))
    value = re.sub(r"[^a-zA-Z0-9]+", " ", value).strip().lower()
    return re.sub(r"\\s+", " ", value)


def _cell_text(value: object) -> str:
    if value is None:
        return ""
    if isinstance(value, float):
        if not value.is_integer():
            return ""
        return str(int(value))
    if isinstance(value, int):
        return str(value)
    return str(value).strip()


def build_import_bytes(
    artifacts: list[dict[str, Any]], *, allowed_phones: frozenset[str] | None = None,
    include_member_id: bool = False,
    identity_exclusions: list[dict[str, Any]] | None = None,
    pause_evidence=None,
    pause_exclusions: list[dict[str, Any]] | None = None,
) -> tuple[bytes, int]:
    """Translate generated XLSX to the exact Excel importer contract."""
    include_member_id = include_member_id or pause_evidence is not None
    recipients: dict[str, tuple[str, str]] = {}
    ambiguous: set[str] = set()
    identity_candidates: dict[str, set[str]] = {}
    for artifact in artifacts:
        branch = str(artifact.get("sucursal_raw") or "").strip()
        path = Path(str(artifact.get("path") or ""))
        if not branch or not path.is_file():
            raise CobranzaCampaignPreparationError("Falta un archivo o sucursal de cobranza.")
        source = load_workbook(path, read_only=True, data_only=True)
        try:
            values = source.active.iter_rows(values_only=True)
            headings = [_header(cell) for cell in (next(values, ()) or ())]
            matches = [index for index, heading in enumerate(headings) if heading in PHONE_HEADERS]
            if len(matches) != 1:
                raise CobranzaCampaignPreparationError(
                    f"La sucursal {branch} no tiene una columna de telefono unica."
                )
            column = matches[0]
            member_columns = [
                index for index, heading in enumerate(headings) if heading in MEMBER_ID_HEADERS
            ]
            member_column = member_columns[0] if include_member_id and len(member_columns) == 1 else None
            for cells in values:
                phone = normalize_phone(_cell_text(cells[column] if len(cells) > column else None))
                if (not phone or phone in ambiguous or
                        (allowed_phones is not None and phone not in allowed_phones)):
                    continue
                previous = recipients.get(phone)
                if previous is not None and previous[0] != branch:
                    ambiguous.add(phone)
                    recipients.pop(phone, None)
                    continue

                member_id = ""
                if member_column is not None and member_column < len(cells):
                    candidate = _cell_text(cells[member_column])
                    if re.fullmatch(r"[0-9]{1,64}", candidate) and any(c != "0" for c in candidate):
                        member_id = candidate
                if include_member_id and identity_exclusions is not None:
                    identity_candidates.setdefault(phone, set()).add(member_id)
                # A shared or incomplete identity must fail the required variable
                # check in preflight. Keep it empty even if the phone repeats again.
                if previous is not None and previous[1] != member_id:
                    member_id = ""
                recipients[phone] = (branch, member_id)
        finally:
            source.close()
    if pause_evidence is not None:
        from app.services.marketing_contract_pause_shared import filter_rows
        kept, counts = filter_rows(
            [(phone, branch, ident) for phone, (branch, ident) in recipients.items()],
            evidence=pause_evidence, member_id=lambda r:r[2],
            phone=lambda r:r[0], branch=lambda r:r[1],
        )
        recipients = {phone:(branch, ident) for phone, branch, ident in kept}
        if pause_exclusions is not None:
            pause_exclusions.extend(counts)
        if not recipients and counts:
            raise AllContractPauseExcluded(counts)
    if include_member_id and identity_exclusions is not None:
        for phone, ids in sorted(identity_candidates.items()):
            if phone not in recipients or (len(ids) == 1 and '' not in ids):
                continue
            valid_ids = sorted(ids - {''})
            reason = ('SHARED_PHONE_MULTIPLE_MEMBER_IDS' if len(valid_ids) > 1
                      else 'MISSING_OR_INCOMPLETE_MEMBER_ID')
            identity_exclusions.append({'reason': reason, 'member_ids': valid_ids})
            recipients.pop(phone)
        if not recipients and identity_exclusions:
            raise NoUnambiguousMemberIdentity(identity_exclusions)
    count = len(recipients)
    if not count:
        raise CobranzaCampaignPreparationError("Los archivos de cobranza no contienen telefonos validos.")
    # Allocate write-only worksheet only after validation; an invalid file
    # must not strand an open XML streaming writer inside the long-lived scheduler.
    book = Workbook(write_only=True)
    sheet = book.create_sheet("Destinatarios")
    columns = ["sucursal", "telefono"]
    if include_member_id:
        columns.append("id_socio")
    sheet.append(columns)
    for phone, (branch, member_id) in sorted(recipients.items()):
        row = [branch, phone]
        if include_member_id:
            row.append(member_id)
        sheet.append(row)
    output = io.BytesIO()
    book.save(output)
    return output.getvalue(), count


def _template_id_for_branch(default_id: int, isolated_branch_key: str | None) -> int:
    """An explicit per-branch exception preserves legacy delivery while channels approve.

    Format: COBRANZA_IVENTAS_BRANCH_TEMPLATE_OVERRIDES=INSURGENTES:14
    Only isolated multicursal campaigns may use this configuration.
    """
    raw = os.getenv("COBRANZA_IVENTAS_BRANCH_TEMPLATE_OVERRIDES", "").strip()
    if not raw:
        return default_id
    if isolated_branch_key is None:
        raise CobranzaCampaignPreparationError(
            "Las excepciones de plantilla requieren una campaña aislada por sucursal."
        )
    overrides: dict[str, int] = {}
    for item in raw.split(","):
        branch, separator, value = item.strip().partition(":")
        if (separator != ":" or not re.fullmatch(r"[A-Z0-9_]{2,100}", branch)
                or branch in overrides or not re.fullmatch(r"[1-9][0-9]*", value)):
            raise CobranzaCampaignPreparationError(
                "Excepciones de plantilla por sucursal inválidas."
            )
        overrides[branch] = int(value)
    return overrides.get(isolated_branch_key, default_id)


def prepare_cobranza_iventas_campaign(
    *, business_date: date | str, artifacts: list[dict[str, Any]],
    pilot_branch_key: str | None = None,
    auto_pilot_date: date | None = None,
    isolated_branch_key: str | None = None,
    allowed_phones: frozenset[str] | None = None,
) -> dict[str, Any]:
    """Freeze one idempotent daily campaign, without sending a message."""
    day = date.fromisoformat(str(business_date))
    if isolated_branch_key is not None:
        if (not re.fullmatch(r"[A-Z0-9_]{2,100}", isolated_branch_key)
                or pilot_branch_key is not None or auto_pilot_date is not None
                or allowed_phones is None):
            raise CobranzaCampaignPreparationError("Aislamiento de sucursal inválido.")
    name = f"{CAMPAIGN_PREFIX} - {day.isoformat()}"
    if isolated_branch_key is not None:
        name += f" - {isolated_branch_key}"
    if pilot_branch_key is not None and (
        not isinstance(pilot_branch_key, str) or
        not pilot_branch_key.strip() or pilot_branch_key != pilot_branch_key.strip()
    ):
        raise CobranzaCampaignPreparationError("Sucursal de piloto invalida.")
    existing = db.session.query(MarketingCampaignV2ORM).filter(
        MarketingCampaignV2ORM.name == name,
        MarketingCampaignV2ORM.source == "EXCEL_IMPORT",
    ).one_or_none()
    if existing:
        metadata = (existing.audience_definition_json or {}).get("source_metadata") or {}
        if metadata.get("automation_job") != JOB_KEY:
            raise CobranzaCampaignPreparationError("Nombre de campana reservado ocupado.")
        if (metadata.get("pilot_branch_key") != pilot_branch_key or
                metadata.get("isolated_branch_key") != isolated_branch_key or
                (isolated_branch_key is not None and
                 metadata.get("auto_multibranch_date") != day.isoformat())):
            raise CobranzaCampaignPreparationError(
                "Ya existe una campana del mismo corte con otro alcance. "
                "No se mezclaran un piloto y una campana general."
            )
        return {
            "status": "ALREADY_PREPARED", "campaign_id": int(existing.id),
            **({"identity_excluded_count": metadata.get("identity_excluded_count", 0)}
               if isolated_branch_key else {}),
            **({"pilot_branch_key": pilot_branch_key} if pilot_branch_key else {}),
            **({"isolated_branch_key": isolated_branch_key} if isolated_branch_key else {}),
        }

    # A fixed template binding is configuration, not a send switch. Missing
    # config never blocks the Gasca/Warehouse publishing job.
    template_raw = os.getenv("COBRANZA_IVENTAS_TEMPLATE_ID", "").strip()
    if not template_raw:
        return {"status": "TEMPLATE_NOT_CONFIGURED"}
    try:
        template_id = int(template_raw)
        actor_id = int(os.environ["WAREHOUSE_AUTOMATION_USER_ID"])
    except (KeyError, ValueError) as exc:
        raise CobranzaCampaignPreparationError(
            "Plantilla o usuario tecnico de cobranza invalido."
        ) from exc
    if template_id <= 0 or actor_id <= 0:
        raise CobranzaCampaignPreparationError("Plantilla o usuario tecnico invalido.")
    template_id = _template_id_for_branch(template_id, isolated_branch_key)

    template = resolve_dispatch_template(
        template_id=template_id, purpose="ACTIVE_MEMBERS", session=db.session,
    )
    from app.services.marketing_contract_pause_shared import current_marketing_pause
    pause_evidence = current_marketing_pause(session=db.session)
    include_member_id = pause_evidence is not None or "member_id" in (template.variables_json or {}).values()
    eligible: list[dict[str, Any]] = []
    skipped_branches: list[dict[str, str]] = []
    pilot_found = False
    for artifact in artifacts:
        branch_raw = str(artifact.get("sucursal_raw") or "").strip()
        branch = resolve_dispatch_branch_key(branch_raw, session=db.session)
        if branch is None:
            skipped_branches.append({"sucursal": branch_raw, "reason": "SIN_SUCURSAL_CANONICA"})
            continue
        if pilot_branch_key is not None and branch.sucursal_canon != pilot_branch_key:
            continue  # Intentionally out of scope, not a delivery error.
        if isolated_branch_key is not None and branch.sucursal_canon != isolated_branch_key:
            continue
        pilot_found = True
        binding = resolve_dispatch_channel_binding(
            sucursal_id=branch.sucursal_id, session=db.session,
        )
        if binding is not None:
            try:
                binding, _ = resolve_configured_outbound_binding(
                    branch=branch, source_binding=binding, session=db.session,
                )
            except CampaignV2SenderRoutingConflict as exc:
                raise CobranzaCampaignPreparationError(
                    "La ruta de envío configurada no es válida."
                ) from exc
        if binding is None or not template_allows_channel(
            template, str(binding.provider_channel_id),
        ):
            skipped_branches.append({"sucursal": branch_raw, "reason": "CANAL_O_PLANTILLA"})
            continue
        try:
            build_import_bytes([artifact], allowed_phones=allowed_phones)
        except CobranzaCampaignPreparationError:
            skipped_branches.append({"sucursal": branch_raw, "reason": "ARCHIVO_O_TELEFONOS"})
            continue
        eligible.append(artifact)
    if (pilot_branch_key is not None or isolated_branch_key is not None) and not pilot_found:
        raise CobranzaCampaignPreparationError("La sucursal piloto no aparece en el corte diario.")
    if not eligible:
        raise CobranzaCampaignPreparationError("Ninguna sucursal tiene cobranza enviable.")
    identity_exclusions: list[dict[str, Any]] = []
    pause_exclusions: list[dict[str, Any]] = []
    payload, rows = build_import_bytes(
        eligible, allowed_phones=allowed_phones, include_member_id=include_member_id,
        identity_exclusions=identity_exclusions if isolated_branch_key or pause_evidence is not None else None,
        pause_evidence=pause_evidence, pause_exclusions=pause_exclusions,
    )
    filename = f"cobranza_recurrente_{day.isoformat()}.xlsx"
    args = dict(
        file_bytes=payload, filename=filename, name=name,
        purpose="ACTIVE_MEMBERS", template_id=template_id,
        allowed_sucursal_keys=None, session=db.session,
    )
    preview = preview_excel_campaign(**args)
    result = freeze_excel_campaign(
        **args, expected_preview_fingerprint=preview["preview_fingerprint"],
        created_by_user_id=actor_id,
        source_metadata_extra={
            "automation_job": JOB_KEY,
            "business_date": day.isoformat(),
            "generated_rows_with_phone": rows,
            "identity_excluded_count": len(identity_exclusions),
            "identity_exclusions": identity_exclusions,
            "skipped_branches": skipped_branches,
            **({"contract_pause_exclusions": pause_exclusions,
                "contract_pause_capture_id": pause_evidence.capture_id}
               if pause_evidence is not None else {}),
            **({"pilot_branch_key": pilot_branch_key} if pilot_branch_key else {}),
            **({"auto_pilot_date": day.isoformat()} if auto_pilot_date == day else {}),
            **({
                "isolated_branch_key": isolated_branch_key,
                "auto_multibranch_date": day.isoformat(),
            } if isolated_branch_key else {}),
        },
    )
    return {
        "status": "PREPARED",
        **({"identity_excluded_count": len(identity_exclusions)} if isolated_branch_key else {}),
        "campaign_id": int(result["campaign_id"]),
        "recipient_count": int(result["recipient_count"]),
        "blacklist_excluded_count": int(result["blacklist_excluded_count"]),
        **({"contract_pause_exclusions": pause_exclusions,
            "contract_pause_excluded_count": sum(x["count"] for x in pause_exclusions)}
           if pause_evidence is not None else {}),
        "skipped_branches": skipped_branches,
        "pilot_branch_key": pilot_branch_key,
        "isolated_branch_key": isolated_branch_key,
    }
