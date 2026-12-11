"""Validated provider costs, separate from Suite dispatch-cohort statistics.

No database writes, pricing guesses, currency conversions or attribution.
"""
from __future__ import annotations

from decimal import Decimal, InvalidOperation
from datetime import date, datetime


class ConsumptionValidationError(ValueError):
    pass


def _require(condition, message):
    if not condition:
        raise ConsumptionValidationError(message)


def _amount(value):
    try:
        result = Decimal(str(value))
    except (InvalidOperation, ValueError):
        raise ConsumptionValidationError("Importe inv?lido.") from None
    _require(result.is_finite() and result >= 0, "Importe negativo o no finito.")
    return result


def _count(value):
    _require(type(value) is int and value >= 0, "Cantidad inv?lida.")
    return value


def _object(value):
    _require(isinstance(value, dict), "Objeto requerido.")
    return value


def _array(value):
    _require(isinstance(value, list), "Lista requerida.")
    return value


def _money_fields(source):
    source = _object(source)
    subtotal = _amount(source.get("subtotal"))
    iva = _object(source.get("iva"))
    tax = _amount(iva.get("amount"))
    rate = _amount(iva.get("rate"))
    total = _amount(source.get("total"))
    _require(subtotal + tax == total, "Subtotal + IVA no coincide con total.")
    categories = []
    seen = set()
    for item in _array(source.get("categories")):
        item = _object(item)
        category = item.get("category")
        _require(isinstance(category, str) and bool(category) and category not in seen,
                 "Categor?a duplicada o inv?lida.")
        seen.add(category)
        quantity = _count(item.get("quantity"))
        billed = _count(item.get("billableQuantity"))
        free = _count(item.get("freeQuantity"))
        _require(quantity == billed + free, "Cantidad no coincide con cobrados + gratuitos.")
        categories.append({"category": category, "quantity": quantity,
                           "billable_quantity": billed, "free_quantity": free,
                           "cost_usd": str(_amount(item.get("cost")))})
    unpriced = _array(source.get("unpriced"))
    return {"subtotal_usd": str(subtotal), "iva_usd": str(tax), "iva_rate": str(rate),
            "total_usd": str(total), "categories": categories,
            "unpriced_count": len(unpriced),
            "billable_quantity": sum(x["billable_quantity"] for x in categories),
            "free_quantity": sum(x["free_quantity"] for x in categories)}


def normalize_provider_consumption(payload, start: date, end: date):
    """Normalize branch=all. Partial/unknown pricing is visible, never a zero."""
    payload = _object(payload)
    period = _object(payload.get("period"))
    _require(payload.get("currency") == "USD", "Moneda incompatible.")
    _require(period.get("from") == start.isoformat() and period.get("to") == end.isoformat()
             and period.get("timezone") == "America/Mexico_City"
             and period.get("days") == (end-start).days+1, "Per?odo incompatible.")
    _require(type(payload.get("complete")) is bool, "Falta indicador de completitud.")
    _require(type(period.get("includesToday")) is bool, "Falta indicador de corte abierto.")
    try:
        as_of = datetime.fromisoformat(payload["dataAsOf"].replace("Z", "+00:00"))
        _require(as_of.tzinfo is not None, "Corte sin zona horaria.")
    except (KeyError, ValueError, AttributeError):
        raise ConsumptionValidationError("Corte de proveedor inv?lido.") from None
    branches = []
    seen = set()
    for branch in _array(payload.get("branches")):
        branch = _object(branch)
        codes = _array(branch.get("codes"))
        _require(bool(codes) and all(isinstance(c, str) and c for c in codes)
                 and len(set(codes)) == len(codes) and not (seen & set(codes)),
                 "Cuenta/alias duplicado o inv?lido.")
        seen.update(codes)
        status = branch.get("status")
        _require(status in {"ok", "no_channel", "error"}, "Estado de cuenta desconocido.")
        label = branch.get("label")
        _require(isinstance(label, str) and bool(label), "Etiqueta de cuenta inv?lida.")
        money = _money_fields(branch) if status == "ok" else None
        branches.append({"codes": codes, "label": label, "status": status, "consumption": money})
    _require(bool(branches), "No hay cuentas en la respuesta.")
    totals = _money_fields(payload.get("consolidated"))
    ok = [b["consumption"] for b in branches if b["status"] == "ok"]
    _require(sum((_amount(b["subtotal_usd"]) for b in ok), Decimal(0))
             == _amount(totals["subtotal_usd"]), "Subtotal consolidado no concilia con cuentas.")
    _require(sum(b["billable_quantity"] for b in ok) == totals["billable_quantity"]
             and sum(b["free_quantity"] for b in ok) == totals["free_quantity"],
             "Cantidades consolidadas no concilian con cuentas.")
    complete = (payload["complete"] and all(b["status"] != "error" for b in branches)
                and totals["unpriced_count"] == 0
                and all(b["unpriced_count"] == 0 for b in ok))
    return {"source": "IVENTAS_COSTS_API", "currency": "USD",
            "period": dict(period), "data_as_of": payload["dataAsOf"],
            "complete": complete, "status": "COMPLETE" if complete else "PARTIAL",
            "reported_consumption": totals, "branches": branches,
            "observed_mx_rates": observed_mx_rates(payload["consolidated"])}


def compare_dispatch_cohort(provider_report, cohort):
    """A numerical comparison only: delivery-date and submission-date differ."""
    provider = provider_report["reported_consumption"]
    template_categories = {"marketing", "marketingLite", "utility", "authentication"}
    billable_templates = sum(r["billable_quantity"] for r in provider["categories"]
                             if r["category"] in template_categories)
    delivered = _count(cohort["received"])
    return {"basis": "PROVIDER_BILLING_PERIOD_VS_SUITE_SUBMISSION_COHORT",
            "provider_billable_templates": billable_templates,
            "suite_received": delivered,
            "difference": billable_templates - delivered if provider_report["complete"] and cohort.get("lots", 1) > 0 else None,
            "is_attribution": False}

def observed_mx_rates(consolidated):
    """Observed cost / billed count, not an invoice per recipient or a price list."""
    result = {}
    for line in _array(consolidated.get("lines", [])):
        line = _object(line)
        category = line.get("category")
        if line.get("country") != "MX" or category not in {"marketing", "marketingLite", "utility"}:
            continue
        quantity = _count(line.get("billableQuantity"))
        if quantity == 0:
            continue
        cost = _amount(line.get("cost"))
        if cost == 0:
            continue
        rate = cost / quantity
        result.setdefault(category, []).append(rate)
    return {category: {"low": str(min(rates)), "high": str(max(rates))}
            for category, rates in result.items()}


def estimate_requested_category_cost(totals, provider):
    """Conditional MX scenario for received messages with prior upload approval.

    Category requested at upload is not the effective billing classification.
    Unknown destination and free-window eligibility prevent actual attribution.
    """
    marketing = totals.get("requested_marketing_received", 0)
    utility = totals.get("requested_utility_received", 0)
    rates = provider.get("observed_mx_rates", {}) if provider else {}
    priced = 0
    low = high = Decimal(0)
    if marketing and "marketing" in rates and "marketingLite" in rates:
        options = [rates["marketing"], rates["marketingLite"]]
        low += marketing * min(_amount(r["low"]) for r in options)
        high += marketing * max(_amount(r["high"]) for r in options)
        priced += marketing
    if utility and "utility" in rates:
        low += utility * _amount(rates["utility"]["low"])
        high += utility * _amount(rates["utility"]["high"])
        priced += utility
    return {"basis": "REQUESTED_CATEGORY_MX_BILLABLE_SCENARIO",
            "estimated_received": priced,
            "unestimated_received": totals["received"] - priced,
            "low_usd": str(low.quantize(Decimal("0.01"))) if priced else None,
            "high_usd": str(high.quantize(Decimal("0.01"))) if priced else None,
            "is_billed": False}


def _attach_row_estimates(row, provider):
    row["cost_scenario"] = estimate_requested_category_cost(row, provider)
    observed = estimate_requested_category_cost({
        "received": row["received"],
        "requested_marketing_received": row.get("observed_marketing_received", 0),
        "requested_utility_received": row.get("observed_utility_received", 0),
    }, provider)
    observed["basis"] = "OBSERVED_CURRENT_CATEGORY_MX_BILLABLE_SCENARIO"
    row["observed_cost_scenario"] = observed


def attach_cost_estimates(cohort, provider):
    _attach_row_estimates(cohort["totals"], provider)
    for rows in cohort["dimensions"].values():
        for row in rows:
            _attach_row_estimates(row, provider)
    return cohort
