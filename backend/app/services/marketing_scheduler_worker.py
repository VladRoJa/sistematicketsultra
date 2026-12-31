from __future__ import annotations

import logging
import os
import signal
import time
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from app import create_app
from app.extensions import db
from app.services.automation_control.effective_schedule_service import schedule_spec
from app.services.automation_control.worker_health_service import emit_worker_heartbeat
from app.warehouse.services.scheduler_priority_service import (
    get_secondary_job_block_reason,
)
from app.services.marketing_iventas_fx_scheduler_service import (
    fx_capture_enabled, run_iventas_fx_capture_if_due,
)
from app.services.marketing_iventas_costs_scheduler_service import (
    costs_capture_enabled, run_iventas_costs_capture_if_due,
)
from app.services.marketing_iventas_period_service import (
    resolve_iventas_month_period,
    resolve_iventas_previous_month_reread,
)
from app.services.marketing_iventas_run_sync_service import (
    sync_iventas_full_run,
)
from app.services.marketing_meta_run_sync_service import (
    MarketingMetaAccount,
    sync_meta_full_run,
)
from app.services.marketing_campaign_v2_commercial_materialization_service import (
    run_multichild_commercial_materialization_cycle,
)
from app.services.marketing_campaign_v2_provider_stats_scheduler_service import (
    CampaignV2ProviderStatsCycleResult,
    run_campaign_v2_provider_stats_capture_cycle,
)


LOGGER = logging.getLogger(__name__)

logging.basicConfig(
    level=logging.INFO,
    format=(
        "%(asctime)s [%(levelname)s] "
        "[marketing-scheduler] %(message)s"
    ),
)

DEFAULT_TIMEZONE = "America/Tijuana"
DEFAULT_RUN_TIMES = (
    (8, 20),
    (12, 20),
    (16, 20),
    (20, 20),
)
DEFAULT_POLL_SECONDS = 60
DEFAULT_RETRY_MINUTES = 15

CAMPAIGN_V2_PROVIDER_STATS_ENABLED_ENV = (
    "CAMPAIGN_V2_PROVIDER_STATS_AUTO_CAPTURE_ENABLED"
)
CAMPAIGN_V2_PROVIDER_STATS_INTERVAL_SECONDS_ENV = (
    "CAMPAIGN_V2_PROVIDER_STATS_INTERVAL_SECONDS"
)
CAMPAIGN_V2_PROVIDER_STATS_HORIZON_HOURS_ENV = (
    "CAMPAIGN_V2_PROVIDER_STATS_HORIZON_HOURS"
)
CAMPAIGN_V2_PROVIDER_STATS_MAX_PER_CYCLE_ENV = (
    "CAMPAIGN_V2_PROVIDER_STATS_MAX_CAMPAIGNS_PER_CYCLE"
)

DEFAULT_META_ACCOUNT_BINDINGS = (
    (
        "META_ACCESS_TOKEN_CP01_CP03",
        "META_AD_ACCOUNT_CP01",
    ),
    (
        "META_ACCESS_TOKEN_CP01_CP03",
        "META_AD_ACCOUNT_CP03",
    ),
    (
        "META_ACCESS_TOKEN_ULTRAGYM2",
        "META_AD_ACCOUNT_ULTRAGYM2",
    ),
    (
        "META_ACCESS_TOKEN_ULTRAGYM3",
        "META_AD_ACCOUNT_ULTRAGYM3",
    ),
    (
        "META_ACCESS_TOKEN_ULTRAGYM4",
        "META_AD_ACCOUNT_ULTRAGYM4",
    ),
)

_SHOULD_STOP = False

MarketingRunTime = tuple[int, int]
MarketingSlotKey = tuple[date, int, int]

_COMPLETED_SLOTS: set[MarketingSlotKey] = set()
_IVENTAS_COMPLETED_SLOTS: set[MarketingSlotKey] = set()
_IVENTAS_PREVIOUS_MONTH_COMPLETED_SLOTS: set[MarketingSlotKey] = set()
_META_COMPLETED_SLOTS: set[MarketingSlotKey] = set()

_NEXT_RETRY_BY_SLOT: dict[
    MarketingSlotKey,
    datetime,
] = {}

_NEXT_PROVIDER_STATS_CAPTURE_AT: datetime | None = None


@dataclass(frozen=True)
class CampaignV2ProviderStatsSchedulerConfig:
    interval_seconds: int
    horizon_hours: int
    max_campaigns_per_cycle: int


@dataclass(frozen=True)
class MarketingSyncResult:
    business_date: date
    iventas_completed: bool
    meta_completed: bool
    iventas_previous_month_completed: bool = True

    @property
    def completed(self) -> bool:
        return (
            self.iventas_completed
            and self.iventas_previous_month_completed
            and self.meta_completed
        )


def _handle_stop(signum, frame):  # noqa: ARG001
    global _SHOULD_STOP

    LOGGER.info(
        "Señal recibida=%s. Cerrando scheduler...",
        signum,
    )
    _SHOULD_STOP = True


def _env_bool(
    name: str,
    default: bool = False,
) -> bool:
    raw_value = os.getenv(name)

    if raw_value is None:
        return default

    return raw_value.strip().lower() in {
        "1",
        "true",
        "yes",
        "y",
        "on",
    }


def _required_positive_env_int(name: str) -> int:
    raw_value = os.getenv(name)

    if raw_value is None or not raw_value.strip():
        raise RuntimeError(
            f"{name} es obligatorio cuando la captura automática está habilitada."
        )

    try:
        value = int(raw_value)
    except ValueError as exc:
        raise RuntimeError(
            f"{name} debe ser un entero positivo."
        ) from exc

    if value <= 0:
        raise RuntimeError(
            f"{name} debe ser un entero positivo."
        )

    return value


def _load_campaign_v2_provider_stats_scheduler_config(
) -> CampaignV2ProviderStatsSchedulerConfig | None:
    if not _env_bool(
        CAMPAIGN_V2_PROVIDER_STATS_ENABLED_ENV,
        False,
    ):
        return None

    return CampaignV2ProviderStatsSchedulerConfig(
        interval_seconds=_required_positive_env_int(
            CAMPAIGN_V2_PROVIDER_STATS_INTERVAL_SECONDS_ENV
        ),
        horizon_hours=_required_positive_env_int(
            CAMPAIGN_V2_PROVIDER_STATS_HORIZON_HOURS_ENV
        ),
        max_campaigns_per_cycle=_required_positive_env_int(
            CAMPAIGN_V2_PROVIDER_STATS_MAX_PER_CYCLE_ENV
        ),
    )


def _env_int(
    name: str,
    default: int,
) -> int:
    raw_value = os.getenv(name)

    if (
        raw_value is None
        or not raw_value.strip()
    ):
        return default

    try:
        return int(raw_value)
    except ValueError:
        LOGGER.warning(
            "Variable %s inválida=%r. "
            "Usando default=%s.",
            name,
            raw_value,
            default,
        )
        return default


def _timezone() -> ZoneInfo:
    timezone_name = (
        os.getenv(
            "MARKETING_SCHEDULER_TZ",
            DEFAULT_TIMEZONE,
        )
        or DEFAULT_TIMEZONE
    ).strip()

    try:
        return ZoneInfo(timezone_name)
    except Exception:  # noqa: BLE001
        LOGGER.warning(
            "Zona horaria inválida=%r. "
            "Usando %s.",
            timezone_name,
            DEFAULT_TIMEZONE,
        )
        return ZoneInfo(DEFAULT_TIMEZONE)


def _now_local() -> datetime:
    return datetime.now(_timezone())


def _parse_run_times() -> tuple[MarketingRunTime, ...]:
    raw_value = str(
        os.getenv("MARKETING_SCHEDULER_RUN_TIMES")
        or ""
    ).strip()

    source_env = "MARKETING_SCHEDULER_RUN_TIMES"

    if not raw_value:
        legacy_raw_value = str(
            os.getenv("MARKETING_SCHEDULER_RUN_HOURS")
            or ""
        ).strip()

        if not legacy_raw_value:
            return DEFAULT_RUN_TIMES

        raw_value = legacy_raw_value
        source_env = "MARKETING_SCHEDULER_RUN_HOURS"

    values: set[MarketingRunTime] = set()

    for raw_time in raw_value.split(","):
        clean_time = raw_time.strip()

        if not clean_time:
            continue

        try:
            if ":" in clean_time:
                hour_text, minute_text = clean_time.split(
                    ":",
                    maxsplit=1,
                )
                hour = int(hour_text)
                minute = int(minute_text)
            else:
                hour = int(clean_time)
                minute = 0
        except ValueError as exc:
            raise RuntimeError(
                f"{source_env} contiene valor "
                f"inválido={clean_time!r}."
            ) from exc

        if (
            hour < 0
            or hour > 23
            or minute < 0
            or minute > 59
        ):
            raise RuntimeError(
                f"{source_env} fuera de rango="
                f"{clean_time!r}."
            )

        values.add((hour, minute))

    if not values:
        raise RuntimeError(
            f"{source_env} no contiene horarios válidos."
        )

    return tuple(sorted(values))


def _load_meta_accounts() -> tuple[
    MarketingMetaAccount,
    ...,
]:
    accounts: list[MarketingMetaAccount] = []

    for (
        token_env,
        account_env,
    ) in DEFAULT_META_ACCOUNT_BINDINGS:
        access_token = str(
            os.getenv(token_env) or ""
        ).strip()

        account_id = str(
            os.getenv(account_env) or ""
        ).strip()

        if not access_token:
            raise RuntimeError(
                "Falta variable de token Meta: "
                f"{token_env}."
            )

        if not account_id:
            raise RuntimeError(
                "Falta variable de cuenta Meta: "
                f"{account_env}."
            )

        accounts.append(
            MarketingMetaAccount(
                account_id=account_id,
                access_token=access_token,
            )
        )

    return tuple(accounts)


def _meta_period_key(
    business_date: date,
) -> str:
    return (
        f"META-{business_date.year:04d}-"
        f"{business_date.month:02d}"
    )


def _sync_iventas_previous_month(
    business_date: date,
) -> bool:
    """Relee el mes anterior completo del día 1 al 3; True si no hay pendiente.

    Sin scheduler_slot_at: ese slot pertenece al run del mes en curso.
    Si falla, el snapshot canónico previo se conserva.
    """

    period = resolve_iventas_previous_month_reread(
        today=business_date,
    )
    if period is None:
        return True

    try:
        result = sync_iventas_full_run(
            period_key=period.period_key,
            date_from=period.date_from,
            date_to=period.date_to,
        )
        LOGGER.info(
            "iVentas mes anterior terminado. "
            "period_key=%s run_id=%s status=%s canonical=%s "
            "branches=%s/%s",
            period.period_key,
            result.sync_run_id,
            result.status,
            result.is_canonical,
            result.branches_completed,
            result.branches_requested,
        )
        return result.status == "COMPLETED" and result.is_canonical

    except Exception:  # noqa: BLE001
        db.session.rollback()
        LOGGER.exception(
            "iVentas falló al releer el mes anterior. "
            "period_key=%s.",
            period.period_key,
        )
        return False

    finally:
        db.session.remove()


def execute_marketing_sync(
    *,
    business_date: date,
    run_iventas: bool = True,
    run_meta: bool = True,
    run_iventas_previous_month: bool = True,
    scheduler_slot_at: datetime | None = None,
) -> MarketingSyncResult:
    if scheduler_slot_at is not None:
        if scheduler_slot_at.tzinfo is None or scheduler_slot_at.utcoffset() is None:
            raise ValueError("scheduler_slot_at debe incluir timezone.")
        if scheduler_slot_at.astimezone(_timezone()).date() != business_date:
            raise ValueError("slot y business_date no coinciden.")

    period = resolve_iventas_month_period(
        month_date=business_date,
        today=business_date,
    )

    LOGGER.info(
        "Iniciando corte Marketing. "
        "business_date=%s date_from=%s date_to=%s",
        business_date.isoformat(),
        period.date_from.isoformat(),
        period.date_to.isoformat(),
    )

    iventas_completed = not run_iventas
    meta_completed = not run_meta

    # Antes del mes en curso: el monitoreo toma el run más reciente como estado.
    iventas_previous_month_completed = (
        _sync_iventas_previous_month(business_date)
        if run_iventas_previous_month
        else True
    )

    if run_iventas:
        try:
            iventas_result = sync_iventas_full_run(
                period_key=period.period_key,
                date_from=period.date_from,
                date_to=period.date_to,
                scheduler_slot_at=scheduler_slot_at,
            )

            iventas_completed = (
                iventas_result.status == "COMPLETED"
                and iventas_result.is_canonical
            )

            LOGGER.info(
                "iVentas terminado. "
                "run_id=%s status=%s canonical=%s "
                "branches=%s/%s",
                iventas_result.sync_run_id,
                iventas_result.status,
                iventas_result.is_canonical,
                iventas_result.branches_completed,
                iventas_result.branches_requested,
            )

        except Exception:  # noqa: BLE001
            db.session.rollback()
            LOGGER.exception(
                "iVentas falló en corte Marketing "
                "business_date=%s.",
                business_date.isoformat(),
            )

        finally:
            db.session.remove()

    if run_meta:
        try:
            meta_accounts = _load_meta_accounts()

            meta_result = sync_meta_full_run(
                period_key=_meta_period_key(
                    business_date
                ),
                date_from=period.date_from,
                date_to=period.date_to,
                scheduler_slot_at=scheduler_slot_at,
                accounts=meta_accounts,
            )

            meta_completed = (
                meta_result.status == "COMPLETED"
                and meta_result.is_canonical
            )

            LOGGER.info(
                "Meta terminado. "
                "run_id=%s status=%s canonical=%s "
                "accounts=%s/%s insights=%s",
                meta_result.sync_run_id,
                meta_result.status,
                meta_result.is_canonical,
                meta_result.accounts_completed,
                meta_result.accounts_requested,
                meta_result.insights_unique,
            )

        except Exception:  # noqa: BLE001
            db.session.rollback()
            LOGGER.exception(
                "Meta falló en corte Marketing "
                "business_date=%s.",
                business_date.isoformat(),
            )

        finally:
            db.session.remove()

    result = MarketingSyncResult(
        business_date=business_date,
        iventas_completed=iventas_completed,
        meta_completed=meta_completed,
        iventas_previous_month_completed=(
            iventas_previous_month_completed
        ),
    )

    LOGGER.info(
        "Corte Marketing terminado. "
        "business_date=%s "
        "iventas_completed=%s "
        "iventas_previous_month_completed=%s "
        "meta_completed=%s "
        "completed=%s",
        business_date.isoformat(),
        result.iventas_completed,
        result.iventas_previous_month_completed,
        result.meta_completed,
        result.completed,
    )

    return result


def _resolve_due_slot(
    *,
    now: datetime,
    run_times: tuple[MarketingRunTime, ...],
) -> MarketingSlotKey | None:
    current_time = (
        now.hour,
        now.minute,
    )

    eligible_times = tuple(
        run_time
        for run_time in run_times
        if run_time <= current_time
    )

    if not eligible_times:
        return None

    slot_hour, slot_minute = max(
        eligible_times
    )

    slot_key = (
        now.date(),
        slot_hour,
        slot_minute,
    )

    if slot_key in _COMPLETED_SLOTS:
        return None

    next_retry_at = (
        _NEXT_RETRY_BY_SLOT.get(
            slot_key
        )
    )

    if (
        next_retry_at is not None
        and now < next_retry_at
    ):
        return None

    return slot_key


def _run_campaign_v2_provider_stats_if_due(
    *,
    now: datetime,
    config: CampaignV2ProviderStatsSchedulerConfig | None,
) -> CampaignV2ProviderStatsCycleResult | None:
    global _NEXT_PROVIDER_STATS_CAPTURE_AT

    if config is None:
        return None

    if (
        _NEXT_PROVIDER_STATS_CAPTURE_AT is not None
        and now < _NEXT_PROVIDER_STATS_CAPTURE_AT
    ):
        return None

    _NEXT_PROVIDER_STATS_CAPTURE_AT = now + timedelta(
        seconds=config.interval_seconds
    )

    try:
        result = run_campaign_v2_provider_stats_capture_cycle(
            now=now,
            horizon_hours=config.horizon_hours,
            max_campaigns=config.max_campaigns_per_cycle,
        )
        LOGGER.info(
            "Campaign V2 provider stats cycle terminado. "
            "selected=%s attempted=%s created=%s unchanged=%s "
            "failed=%s skipped=%s",
            result.selected,
            result.attempted,
            result.created,
            result.unchanged,
            result.failed,
            result.skipped,
        )
        # Dedicated worker only: never run the commercial Gasca scan in Flask.
        # If this optional calculation fails, provider stats remain committed.
        try:
            commercial = run_multichild_commercial_materialization_cycle(
                now=now,
                max_campaigns=min(config.max_campaigns_per_cycle, 3),
            )
            LOGGER.info(
                "Campaign V2 commercial cycle. selected=%s ready=%s pending=%s failed=%s",
                commercial["selected"],
                commercial["ready"],
                commercial["pending"],
                commercial["failed"],
            )
        except Exception as exc:  # noqa: BLE001
            db.session.rollback()
            LOGGER.warning(
                "Campaign V2 commercial cycle falló. error_type=%s",
                type(exc).__name__,
            )
        finally:
            db.session.remove()
        return result
    except Exception as exc:  # noqa: BLE001
        db.session.rollback()
        LOGGER.warning(
            "Campaign V2 provider stats cycle falló. error_type=%s",
            type(exc).__name__,
        )
        return None
    finally:
        db.session.remove()


def run_scheduler_loop() -> None:
    run_times = _parse_run_times()

    try:
        provider_stats_config = (
            _load_campaign_v2_provider_stats_scheduler_config()
        )
    except RuntimeError as exc:
        LOGGER.error(
            "Campaign V2 provider stats auto-capture deshabilitado "
            "por configuración inválida. error_type=%s",
            type(exc).__name__,
        )
        provider_stats_config = None

    poll_seconds = max(
        _env_int(
            "MARKETING_SCHEDULER_POLL_SECONDS",
            DEFAULT_POLL_SECONDS,
        ),
        10,
    )

    retry_minutes = max(
        _env_int(
            "MARKETING_SCHEDULER_RETRY_MINUTES",
            DEFAULT_RETRY_MINUTES,
        ),
        5,
    )

    LOGGER.info(
        "Marketing scheduler iniciado. "
        "timezone=%s run_times=%s "
        "poll_seconds=%s retry_minutes=%s "
        "campaign_v2_provider_stats_enabled=%s",
        _timezone().key,
        ",".join(
            f"{hour:02d}:{minute:02d}"
            for hour, minute in run_times
        ),
        poll_seconds,
        retry_minutes,
        provider_stats_config is not None,
    )

    if provider_stats_config is not None:
        LOGGER.info(
            "Campaign V2 provider stats config. "
            "interval_seconds=%s horizon_hours=%s "
            "max_campaigns_per_cycle=%s",
            provider_stats_config.interval_seconds,
            provider_stats_config.horizon_hours,
            provider_stats_config.max_campaigns_per_cycle,
        )

    while not _SHOULD_STOP:
        try:
            emit_worker_heartbeat(
                'marketing-scheduler', poll_interval_seconds=poll_seconds,
                schedules_provider=lambda: {
                    "marketing.iventas_sync": schedule_spec(
                        enabled=True, timezone_name=_timezone().key,
                        kind="DAILY_SLOTS", conditional=True,
                        slots=sorted(f"{h:02d}:{m:02d}" for h, m in run_times),
                    ),
                    "marketing.meta_sync": schedule_spec(
                        enabled=True, timezone_name=_timezone().key,
                        kind="DAILY_SLOTS", conditional=True,
                        slots=sorted(f"{h:02d}:{m:02d}" for h, m in run_times),
                    ),
                    "marketing.campaign_v2_provider_stats": schedule_spec(
                        enabled=provider_stats_config is not None,
                        timezone_name=_timezone().key,
                        kind="INTERVAL", conditional=True,
                        interval_seconds=(
                            provider_stats_config.interval_seconds
                            if provider_stats_config else None
                        ),
                    ),
                },
            )
            now = _now_local()

            if provider_stats_config is not None:
                provider_stats_block_reason = (
                    get_secondary_job_block_reason(now)
                )
                if provider_stats_block_reason is None:
                    _run_campaign_v2_provider_stats_if_due(
                        now=now,
                        config=provider_stats_config,
                    )

            slot_key = _resolve_due_slot(
                now=now,
                run_times=run_times,
            )

            block_reason = (
                get_secondary_job_block_reason(now)
                if slot_key is not None
                else None
            )

            if (
                slot_key is not None
                and block_reason is None
            ):
                run_iventas = (
                    slot_key
                    not in _IVENTAS_COMPLETED_SLOTS
                )
                run_meta = (
                    slot_key
                    not in _META_COMPLETED_SLOTS
                )

                # El instante del slot es estable aunque el retry ocurra después.
                slot_at = now.replace(
                    hour=slot_key[1], minute=slot_key[2], second=0, microsecond=0,
                )
                result = execute_marketing_sync(
                    business_date=slot_key[0],
                    run_iventas=run_iventas,
                    run_meta=run_meta,
                    run_iventas_previous_month=(
                        slot_key
                        not in _IVENTAS_PREVIOUS_MONTH_COMPLETED_SLOTS
                    ),
                    scheduler_slot_at=slot_at,
                )

                if result.iventas_completed:
                    _IVENTAS_COMPLETED_SLOTS.add(
                        slot_key
                    )

                if result.iventas_previous_month_completed:
                    _IVENTAS_PREVIOUS_MONTH_COMPLETED_SLOTS.add(
                        slot_key
                    )

                if result.meta_completed:
                    _META_COMPLETED_SLOTS.add(
                        slot_key
                    )

                if result.completed:
                    _COMPLETED_SLOTS.add(
                        slot_key
                    )
                    _NEXT_RETRY_BY_SLOT.pop(
                        slot_key,
                        None,
                    )
                else:
                    next_retry_at = (
                        now
                        + timedelta(
                            minutes=retry_minutes
                        )
                    )

                    _NEXT_RETRY_BY_SLOT[
                        slot_key
                    ] = next_retry_at

                    LOGGER.warning(
                        "Corte incompleto. "
                        "slot=%s-%02d:%02d "
                        "next_retry_at=%s",
                        slot_key[0].isoformat(),
                        slot_key[1],
                        slot_key[2],
                        next_retry_at.isoformat(
                            timespec="seconds"
                        ),
                    )

            if costs_capture_enabled():
                costs_now = _now_local()
                if get_secondary_job_block_reason(costs_now) is None:
                    run_iventas_costs_capture_if_due(now=costs_now)

            if fx_capture_enabled():
                fx_now = _now_local()
                if get_secondary_job_block_reason(fx_now) is None:
                    run_iventas_fx_capture_if_due(now=fx_now)

        except Exception:  # noqa: BLE001
            LOGGER.exception(
                "Error no controlado en ciclo "
                "de Marketing scheduler."
            )

        finally:
            db.session.remove()

        time.sleep(poll_seconds)

    LOGGER.info(
        "Marketing scheduler detenido correctamente."
    )


def main() -> None:
    signal.signal(
        signal.SIGTERM,
        _handle_stop,
    )
    signal.signal(
        signal.SIGINT,
        _handle_stop,
    )

    app = create_app()

    with app.app_context():
        run_scheduler_loop()


if __name__ == "__main__":
    main()





