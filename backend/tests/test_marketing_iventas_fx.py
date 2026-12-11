import json
from datetime import date, datetime, timezone
from decimal import Decimal
from unittest import TestCase
from unittest.mock import MagicMock, patch

from app.services import marketing_iventas_fx_service as fx
from app.services import marketing_iventas_fx_scheduler_service as scheduler

START = date(2026, 12, 1)
END = date(2026, 12, 6)
AT = datetime(2026,12,7,20,tzinfo=timezone.utc)


def raw():
    return json.dumps({"bmx":{"series":[{"idSerie":"SF43718","datos":[
        {"fecha":"30/11/2026","dato":"17.0000"},
        {"fecha":"01/12/2026","dato":"18.0000"},
        {"fecha":"02/12/2026","dato":"19.0000"},
        {"fecha":"03/12/2026","dato":"18.0000"},
        {"fecha":"04/12/2026","dato":"17.0000"}
    ]}]}})


class FixTests(TestCase):
    def session(self):
        session=MagicMock()
        session.execute.return_value.mappings.return_value.first.return_value={
            "through_date":END,"observed_at":AT,"raw_json":raw()}
        return session

    def test_mean_and_no_future_quote(self):
        result=fx.read_period_fix(self.session(),START,date(2026,12,2))
        self.assertEqual(result["rate"],"18.50000000")
        self.assertEqual(result["quote_count"],2)
        self.assertEqual(result["method"],"FIX_PERIOD_MEAN")
        self.assertEqual(result["last_quote"],"2026-12-02")

    def test_non_business_period_uses_prior_only(self):
        result=fx.read_period_fix(self.session(),date(2026,12,5),END)
        self.assertEqual(result["rate"],"17.00000000")
        self.assertEqual(result["method"],"FIX_LAST_AVAILABLE")
        self.assertEqual(result["last_quote"],"2026-12-04")

    def test_no_coverage_returns_null(self):
        session=self.session()
        session.execute.return_value.mappings.return_value.first.return_value=None
        self.assertIsNone(fx.read_period_fix(session,START,END))

    def test_invalid_series_and_duplicate_rejected(self):
        bad=json.loads(raw())
        bad["bmx"]["series"][0]["idSerie"]="other"
        with self.assertRaises(ValueError):
            fx.parse_fix(json.dumps(bad),START,END)
        bad=json.loads(raw())
        bad["bmx"]["series"][0]["datos"].append(bad["bmx"]["series"][0]["datos"][0])
        with self.assertRaises(ValueError):
            fx.parse_fix(json.dumps(bad),START,END)

    def test_request_fixed_url_and_no_redirect(self):
        with patch.object(fx.requests,"get") as get:
            get.return_value.status_code=200
            get.return_value.text=raw()
            self.assertEqual(fx.fetch_fix("synthetic",START,END),raw())
            self.assertEqual(get.call_args.args[0],fx.URL+"/2026-11-24/2026-12-06")
            self.assertFalse(get.call_args.kwargs["allow_redirects"])
            get.return_value.status_code=302
            with self.assertRaises(RuntimeError):
                fx.fetch_fix("synthetic",START,END)

    def test_store_rejects_before_publish(self):
        with self.assertRaises(ValueError):
            fx.store_fix(self.session(),raw(),START,END,observed_at=datetime(2026,12,6,16,tzinfo=timezone.utc))

    def test_attach_rates_independently_and_cache(self):
        result={"history":{"monthly":[{"from":"2026-12-01","to":"2026-12-06"}],
                           "previous":{"from":"2026-11-01","to":"2026-11-06"},"selected":None}}
        with patch.object(fx,"read_period_fix",side_effect=[{"rate":"18"},{"rate":"17"}]) as read:
            fx.attach_dashboard_fix(self.session(),result,START,END)
        self.assertEqual(read.call_count,2)
        self.assertEqual(result["fx"]["rate"],"18")
        self.assertEqual(result["history"]["monthly"][0]["fx"]["rate"],"18")
        self.assertEqual(result["history"]["previous"]["fx"]["rate"],"17")

    def test_scheduler_off_and_before_publication(self):
        with patch.object(scheduler,"fx_capture_enabled",return_value=False):
            self.assertIsNone(scheduler.run_iventas_fx_capture_if_due(now=AT,session=self.session()))
        with patch.object(scheduler,"fx_capture_enabled",return_value=True):
            self.assertIsNone(scheduler.run_iventas_fx_capture_if_due(
                now=datetime(2026,12,7,17,tzinfo=timezone.utc),session=self.session()))

    def test_scheduler_capture_and_commit(self):
        session=self.session()
        with patch.object(scheduler,"fx_capture_enabled",return_value=True), \
             patch.dict(scheduler.os.environ,{"BANXICO_API_TOKEN":"synthetic"}), \
             patch.object(scheduler,"_NEXT_CYCLE_AT",None), \
             patch.object(scheduler,"has_fix_capture",return_value=False), \
             patch.object(scheduler,"store_fix",return_value=True):
            fetch=MagicMock(return_value=raw())
            self.assertTrue(scheduler.run_iventas_fx_capture_if_due(now=AT,session=session,fetch=fetch))
            fetch.assert_called_once()
            session.rollback.assert_called_once()
            session.commit.assert_called_once()
