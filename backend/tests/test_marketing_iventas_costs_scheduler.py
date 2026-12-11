import unittest
from datetime import date, datetime, timedelta
from unittest.mock import Mock, patch
from zoneinfo import ZoneInfo

from app.services import marketing_iventas_costs_scheduler_service as job

NOW = datetime(2026, 12, 11, 10, 0, tzinfo=ZoneInfo("America/Mexico_City"))

def report(asof, complete=True, opened=False):
    return {"data_as_of": asof.isoformat(), "complete": complete, "period": {"includesToday": opened}}


class SchedulerTests(unittest.TestCase):
    def setUp(self):
        job._NEXT_CYCLE_AT = None
        job._RETRY_BY_PERIOD.clear()
        self.session = Mock()
        self.fetch = Mock(return_value="{}")

    def tearDown(self):
        job._NEXT_CYCLE_AT = None
        job._RETRY_BY_PERIOD.clear()

    def test_periods_current_then_closed(self):
        self.assertEqual(job.candidate_periods(NOW.date()), [
            (date(2026,12,1), date(2026,12,11)),
            (date(2026,9,1), date(2026,9,30)),
            (date(2026,10,1), date(2026,10,31)),
            (date(2026,11,1), date(2026,11,30)),
        ])

    def test_closed_month_requires_post_close_capture(self):
        end = date(2026,11,30)
        self.assertTrue(job.needs_capture(report(datetime(2026,11,30,10,tzinfo=job.CDMX), opened=True),end,NOW))
        self.assertFalse(job.needs_capture(report(NOW),end,NOW))

    def test_partial_cooldown(self):
        self.assertFalse(job.needs_capture(report(NOW-timedelta(hours=1),False),NOW.date(),NOW))
        self.assertTrue(job.needs_capture(report(NOW-timedelta(hours=7),False),NOW.date(),NOW))

    def test_flag_off_never_reads(self):
        with patch.dict("os.environ", {"IVENTAS_COSTS_AUTO_CAPTURE_ENABLED":"false"}):
            self.assertIsNone(job.run_iventas_costs_capture_if_due(now=NOW,session=self.session,fetch=self.fetch))
        self.session.execute.assert_not_called()
        self.fetch.assert_not_called()

    def test_one_fetch_and_no_open_read_transaction(self):
        def assert_rolled_back(*args,**kwargs):
            self.session.rollback.assert_called_once()
            return "{}"
        self.fetch.side_effect = assert_rolled_back
        with patch.dict("os.environ",{"IVENTAS_COSTS_AUTO_CAPTURE_ENABLED":"true","IVENTAS_COSTS_API_KEY":"synthetic"}), patch.object(job,"read_latest_observation",return_value=None), patch.object(job,"store_observation",return_value={"created":True,"complete":True}):
            job.run_iventas_costs_capture_if_due(now=NOW,session=self.session,fetch=self.fetch)
            job.run_iventas_costs_capture_if_due(now=NOW+timedelta(minutes=1),session=self.session,fetch=self.fetch)
        self.fetch.assert_called_once_with("synthetic",date(2026,12,1),date(2026,12,11),timeout=90)
        self.session.commit.assert_called_once()
        self.session.remove.assert_called_once()

    def test_failed_period_does_not_starve_backfill(self):
        self.fetch.side_effect = [RuntimeError("synthetic"),"{}"]
        with patch.dict("os.environ",{"IVENTAS_COSTS_AUTO_CAPTURE_ENABLED":"true","IVENTAS_COSTS_API_KEY":"synthetic"}), patch.object(job,"read_latest_observation",return_value=None), patch.object(job,"store_observation",return_value={"created":True,"complete":True}):
            job.run_iventas_costs_capture_if_due(now=NOW,session=self.session,fetch=self.fetch)
            job.run_iventas_costs_capture_if_due(now=NOW+timedelta(minutes=16),session=self.session,fetch=self.fetch)
        self.assertEqual(self.fetch.call_args.args[1:3],(date(2026,9,1),date(2026,9,30)))

    def test_current_already_captured_then_backfill(self):
        with patch.dict("os.environ",{"IVENTAS_COSTS_AUTO_CAPTURE_ENABLED":"true","IVENTAS_COSTS_API_KEY":"synthetic"}), patch.object(job,"read_latest_observation",side_effect=[report(NOW),None]), patch.object(job,"store_observation",return_value={"created":True,"complete":True}):
            job.run_iventas_costs_capture_if_due(now=NOW,session=self.session,fetch=self.fetch)
        self.assertEqual(self.fetch.call_args.args[1:3],(date(2026,9,1),date(2026,9,30)))
