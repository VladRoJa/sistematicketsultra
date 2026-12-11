import json
import unittest
from datetime import datetime, timezone
from app.services.marketing_iventas_inventory_snapshot import parse_inventory, observed_category
from app.services.marketing_iventas_consumption_query import summarize_dispatch_rows
from app.services.marketing_iventas_consumption_service import attach_cost_estimates


def fixture():
    return {"sucursal_id": 1, "status": "OK", "observed_at": "2026-12-11T20:00:00Z",
            "templates": [
                {"id": "a", "name": "same", "channelId": "x", "category": "UTILITY",
                 "status": "accepted", "createdAt": "2026-10-01T00:00:00Z"},
                {"id": "b", "name": "same", "channelId": "y", "category": "MARKETING",
                 "status": "accepted", "createdAt": "2026-10-01T00:00:00Z"},
                {"id": "c", "name": "other", "channelId": "x", "category": "UTILITY",
                 "status": "denied", "createdAt": "2026-10-01T00:00:00Z"}]}


class InventoryTests(unittest.TestCase):
    def test_exact_pair_not_name(self):
        inv = parse_inventory(json.dumps(fixture()))
        row = {"template_name": " SAME ", "provider_channel_id": "x",
               "submitted_at": datetime(2026, 11, 1, tzinfo=timezone.utc)}
        self.assertEqual(observed_category(row, inv), "UTILITY")
        row["provider_channel_id"] = "y"
        self.assertEqual(observed_category(row, inv), "MARKETING")
        row["provider_channel_id"] = "missing"
        self.assertIsNone(observed_category(row, inv))

    def test_creation_after_send_and_denied_excluded(self):
        inv = parse_inventory(json.dumps(fixture()))
        row = {"template_name": "same", "provider_channel_id": "x",
               "submitted_at": datetime(2026, 9, 1, tzinfo=timezone.utc)}
        self.assertIsNone(observed_category(row, inv))
        row.update(template_name="other", submitted_at=datetime(2026, 11, 1, tzinfo=timezone.utc))
        self.assertIsNone(observed_category(row, inv))

    def test_duplicate_pair_and_failed_branch_rejected(self):
        f = fixture()
        f["templates"].append(f["templates"][0])
        with self.assertRaises(ValueError):
            parse_inventory(json.dumps(f))
        f = fixture()
        f["status"] = "ERROR"
        with self.assertRaises(ValueError):
            parse_inventory(json.dumps(f))

    def test_two_scenarios_not_added(self):
        row = {"provider_campaign_id": "one", "recipient_count": 10,
               "fetched_at": datetime.now(timezone.utc), "raw_sent": 1,
               "raw_delivered": 3, "raw_viewed": 4, "raw_failed": 2,
               "requested_category": "MARKETING", "observed_category": "UTILITY"}
        totals = summarize_dispatch_rows([row])
        self.assertEqual(totals["category_disagreement_received"], 7)
        self.assertEqual(totals["observed_utility_received"], 7)
        provider = {"observed_mx_rates": {"marketing":{"low":"0.05","high":"0.05"},
            "marketingLite":{"low":"0.04","high":"0.04"},
            "utility":{"low":"0.01","high":"0.01"}}}
        out = attach_cost_estimates({"totals": totals, "dimensions": {}}, provider)["totals"]
        self.assertEqual(out["cost_scenario"]["estimated_received"], 7)
        self.assertEqual(out["observed_cost_scenario"]["estimated_received"], 7)
        self.assertEqual(out["observed_cost_scenario"]["low_usd"], "0.07")
        self.assertFalse(out["observed_cost_scenario"]["is_billed"])
