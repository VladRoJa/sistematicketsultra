from datetime import date
from unittest import TestCase
from unittest.mock import MagicMock, patch

from app.services import marketing_iventas_consumption_snapshot as history


def report(*, complete=True, today=False, as_of="2026-12-11T20:00:00Z"):
    return {"complete": complete, "data_as_of": as_of, "period": {"includesToday": today},
            "reported_consumption": {"total_usd": "116.00", "subtotal_usd": "100.00",
                                    "iva_usd": "16.00", "billable_quantity": 100, "free_quantity": 5}}


class HistoryTests(TestCase):
    def test_previous_period_matching(self):
        self.assertEqual(history.previous_month_period(date(2026,12,1),date(2026,12,11)),
                         (date(2026,11,1),date(2026,11,11)))
        self.assertEqual(history.previous_month_period(date(2026,11,1),date(2026,11,30)),
                         (date(2026,10,1),date(2026,10,31)))
        self.assertIsNone(history.previous_month_period(date(2026,12,2),date(2026,12,11)))
        self.assertIsNone(history.previous_month_period(date(2026,9,1),date(2026,9,30)))
        self.assertIsNone(history.previous_month_period(date(2027,3,1),date(2027,3,30)))

    def test_missing_previous_exact_capture_not_comparable(self):
        session = MagicMock()
        session.execute.return_value.mappings.return_value = []
        with patch.object(history,"read_latest_observation",return_value=None) as previous:
            result = history.read_dashboard_history(session,date(2026,12,1),date(2026,12,11),
                                                    report(today=True),today=date(2026,12,11))
        previous.assert_called_once_with(session,date(2026,11,1),date(2026,11,11))
        self.assertFalse(result["comparable"])
        self.assertIsNone(result["previous"])

    def test_exact_previous_mtd_comparable_partial_flag(self):
        session = MagicMock()
        session.execute.return_value.mappings.return_value = []
        with patch.object(history,"read_latest_observation",return_value=report()):
            result = history.read_dashboard_history(session,date(2026,12,1),date(2026,12,11),
                                                    report(today=True),today=date(2026,12,11))
        self.assertTrue(result["comparable"])
        self.assertFalse(result["selected"]["closed"])
        with patch.object(history,"read_latest_observation",return_value=report(complete=False)):
            result = history.read_dashboard_history(session,date(2026,12,1),date(2026,12,11),
                                                    report(today=True),today=date(2026,12,11))
        self.assertFalse(result["comparable"])

    def test_closed_month_requires_post_close_in_cdmx(self):
        start,end=date(2026,11,1),date(2026,11,30)
        self.assertTrue(history._summary(report(),start,end)["closed"])
        self.assertFalse(history._summary(report(as_of="2026-12-01T00:00:00Z"),start,end)["closed"])
        self.assertFalse(history._summary(report(today=True),start,end)["closed"])

    def test_history_exposes_only_aggregate_summary(self):
        session=MagicMock()
        session.execute.return_value.mappings.return_value=[
            {"period_from":date(2026,9,1),"period_to":date(2026,9,30),"raw_json":"fixture"}]
        with patch.object(history,"parse_observation",return_value=report()):
            result=history.read_dashboard_history(session,date(2026,9,1),date(2026,9,30),report(),
                                                  today=date(2026,12,11))
        self.assertEqual(len(result["monthly"]),1)
        self.assertEqual(result["monthly"][0]["total_usd"],"116.00")
        self.assertNotIn("raw_json",result["monthly"][0])
