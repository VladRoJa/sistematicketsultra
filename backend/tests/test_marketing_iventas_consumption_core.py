import unittest
from copy import deepcopy
from datetime import date
from app.integrations.iventas.costs_client import validate_period
from app.services.marketing_iventas_consumption_service import (
    normalize_provider_consumption, compare_dispatch_cohort, ConsumptionValidationError,
    observed_mx_rates, estimate_requested_category_cost,
)

START = date(2026, 11, 1)
END = date(2026, 11, 30)

def fixture():
    money = {"subtotal": "1.00", "iva": {"rate": "0.16", "amount": "0.16"},
             "total": "1.16", "unpriced": [], "categories": [
                 {"category": "marketingLite", "quantity": 12, "billableQuantity": 10,
                  "freeQuantity": 2, "cost": "1.00"}]}
    return {"currency": "USD", "complete": True, "dataAsOf": "2026-12-01T00:00:00Z",
            "period": {"from": START.isoformat(), "to": END.isoformat(), "days": 30,
                       "timezone": "America/Mexico_City", "includesToday": False},
            "branches": [{"codes": ["tecnologico", "tecnologico-2"], "label": "Tecnologico",
                          "status": "ok", **deepcopy(money)}],
            "consolidated": deepcopy(money)}

class ConsumptionTests(unittest.TestCase):
    def test_aliases_count_once(self):
        result = normalize_provider_consumption(fixture(), START, END)
        self.assertTrue(result["complete"])
        self.assertEqual(len(result["branches"]), 1)
        self.assertEqual(result["reported_consumption"]["total_usd"], "1.16")
        self.assertEqual(result["reported_consumption"]["billable_quantity"], 10)
    def test_partial_error(self):
        p = fixture()
        p["complete"] = False
        p["branches"].append({"codes": ["other"], "label": "Other", "status": "error"})
        report = normalize_provider_consumption(p, START, END)
        self.assertFalse(report["complete"])
        self.assertIsNone(report["branches"][-1]["consumption"])
        self.assertIsNone(compare_dispatch_cohort(report, {"received": 7})["difference"])
    def test_unpriced_is_partial(self):
        p = fixture()
        p["consolidated"]["unpriced"] = [{"reason": "UNKNOWN_CATEGORY"}]
        self.assertFalse(normalize_provider_consumption(p, START, END)["complete"])
    def test_duplicate_alias_rejected(self):
        p = fixture()
        p["branches"].append(deepcopy(p["branches"][0]))
        with self.assertRaises(ConsumptionValidationError):
            normalize_provider_consumption(p, START, END)
    def test_bad_quantity_rejected(self):
        p = fixture()
        p["consolidated"]["categories"][0]["quantity"] = 99
        with self.assertRaises(ConsumptionValidationError):
            normalize_provider_consumption(p, START, END)
    def test_wrong_period_rejected(self):
        with self.assertRaises(ConsumptionValidationError):
            normalize_provider_consumption(fixture(), START, date(2026, 11, 29))
    def test_comparison_not_attribution(self):
        r = compare_dispatch_cohort(normalize_provider_consumption(fixture(), START, END), {"received": 7})
        self.assertEqual(r["difference"], 3)
        self.assertFalse(r["is_attribution"])
    def test_mx_rate_scenario_only_prices_evidenced_messages(self):
        rates = observed_mx_rates({"lines": [
            {"country":"MX","category":"marketing","billableQuantity":100,"cost":"5"},
            {"country":"MX","category":"marketingLite","billableQuantity":100,"cost":"4"},
            {"country":"MX","category":"utility","billableQuantity":100,"cost":"1"},
            {"country":"US","category":"marketing","billableQuantity":100,"cost":"99"},
        ]})
        r = estimate_requested_category_cost(
            {"received":200,"requested_marketing_received":100,"requested_utility_received":50},
            {"observed_mx_rates":rates})
        self.assertEqual(r["low_usd"], "4.50")
        self.assertEqual(r["high_usd"], "5.50")
        self.assertEqual(r["estimated_received"],150)
        self.assertEqual(r["unestimated_received"],50)
        self.assertFalse(r["is_billed"])

    def test_missing_modality_rate_or_category_never_zero_cost(self):
        r = estimate_requested_category_cost(
            {"received":100,"requested_marketing_received":50},
            {"observed_mx_rates":{"marketing":{"low":"0.05","high":"0.05"}}})
        self.assertIsNone(r["low_usd"])
        self.assertEqual(r["unestimated_received"],100)

    def test_no_v2_lots_not_comparable(self):
        r = compare_dispatch_cohort(normalize_provider_consumption(fixture(),START,END),
                                    {"received":0,"lots":0})
        self.assertIsNone(r["difference"])

    def test_invalid_range(self):
        with self.assertRaises(ValueError):
            validate_period(date(2026, 8, 1), END, today=END)
        with self.assertRaises(ValueError):
            validate_period(START, date(2026, 12, 2), today=date(2026, 12, 2))
    def test_valid_range(self):
        validate_period(START, END, today=END)

if __name__ == "__main__":
    unittest.main()
