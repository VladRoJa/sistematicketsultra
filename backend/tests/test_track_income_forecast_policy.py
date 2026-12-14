"""Pure policy tests; runnable without Flask, PostgreSQL or pytest."""
import importlib.util
import sys
import unittest
from datetime import date
from decimal import Decimal as D
from pathlib import Path

path = Path(__file__).resolve().parents[1] / "app/warehouse/services/track_income_forecast_policy.py"
spec = importlib.util.spec_from_file_location("track_income_forecast_policy", path)
p = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = p
spec.loader.exec_module(p)


class IncomePolicyTests(unittest.TestCase):
    cutoff = date(2026, 12, 11)

    def obs(self, day, amount):
        return p.Observation(date(2026, 12, day), D(amount))

    def hist(self, day=11):
        return {date(2026, m, 1): p.History(date(2026,m,1), date(2026,m,day),
                  D("100"), D(str(close))) for m,close in [(9,400),(10,500),(11,450)]}

    def test_median(self):
        r = p.forecast_source(self.cutoff, self.obs(11,"200"), self.hist())
        self.assertEqual(r.amount,D("550"))
        self.assertEqual(r.remaining,D("350"))

    def test_missing_month_linear_not_older(self):
        h=self.hist()
        del h[date(2026,10,1)]
        r=p.forecast_source(self.cutoff,self.obs(11,"110"),h)
        self.assertEqual(r.amount,D("310"))
        self.assertEqual(r.reason,"insufficient_verified_history")

    def test_per_provider_date(self):
        r=p.forecast_source(self.cutoff,self.obs(10,"100"),self.hist(10),provider=True)
        self.assertEqual(r.amount,D("450"))

    def test_stale_provider_uses_own_cutoff_but_invalid_source_is_rejected(self):
        for day in (8, 1):
            r = p.forecast_source(self.cutoff, self.obs(day, "100"), self.hist(day), provider=True)
            self.assertEqual(r.amount, D("450"))
            self.assertEqual(r.business_date, date(2026,12,day))
            self.assertEqual(p.provider_max_lag_days(self.cutoff, {"wellhub": r}), 11-day)
        self.assertEqual(p.forecast_source(self.cutoff, self.obs(8, "80"), {}, provider=True).amount, D("310"))
        for invalid in (self.obs(12, "100"), p.Observation(date(2026,11,30),D("100")), None):
            self.assertIsNone(p.forecast_source(self.cutoff, invalid, {}, provider=True).amount)
        self.assertIsNone(p.forecast_legacy_components(self.cutoff, self.obs(11,"110"),
                         self.obs(8,"20"), D(".5"))["aggregators"].amount)

    def test_stale_group_is_projected_once_and_missing_source_still_partial(self):
        components = p.forecast_candidate(self.cutoff, {"ultra": self.obs(11,"110")}, {},
                    grouped_aggregators=self.obs(8,"80"), split_verified=False)
        self.assertEqual(p.summarize(components)["projected_close"], D("620.00"))
        self.assertEqual(p.provider_max_lag_days(self.cutoff, components), 3)
        self.assertEqual(set(components), {"ultra", "aggregators"})
        missing = p.forecast_candidate(self.cutoff, {"ultra": self.obs(11,"110")}, {},
                    grouped_aggregators=None, split_verified=False)
        self.assertIsNone(p.summarize(missing)["projected_close"])
        self.assertIsNone(p.provider_max_lag_days(self.cutoff, missing))

    def test_new_month_never_carries_previous_month_provider_report(self):
        cutoff = date(2027,1,1)
        components = p.forecast_candidate(cutoff, {"ultra": p.Observation(cutoff,D("10"))}, {},
                    grouped_aggregators=self.obs(31,"80"), split_verified=False)
        self.assertEqual(p.summarize(components)["status"], "partial")

    def test_provider_dates_remain_independent(self):
        obs = {"ultra":self.obs(11,"200"),"wellhub":self.obs(8,"100"),"totalpass":self.obs(10,"100")}
        hist = {"ultra":self.hist(11),"wellhub":self.hist(8),"totalpass":self.hist(10)}
        components = p.forecast_candidate(self.cutoff, obs, hist, grouped_aggregators=None, split_verified=True)
        self.assertEqual(p.summarize(components)["projected_close"], D("1450.00"))
        self.assertEqual(p.provider_max_lag_days(self.cutoff, components), 3)

    def test_zero_and_negative(self):
        h=self.hist()
        h[date(2026,9,1)]=p.History(date(2026,9,1),date(2026,9,11),D("100"),D("-50"))
        h[date(2026,10,1)]=p.History(date(2026,10,1),date(2026,10,11),D("100"),D("0"))
        self.assertEqual(p.forecast_source(self.cutoff,self.obs(11,"0"),h).amount,D("-100"))
        self.assertIsNone(p.forecast_source(self.cutoff,None,{}).amount)
        self.assertEqual(p.forecast_source(self.cutoff,None,{},provider=True,not_contracted=True).amount,D("0"))

    def test_complete_month(self):
        obs=p.Observation(date(2028,2,29),D("125"))
        self.assertEqual(p.forecast_source(date(2028,2,29),obs,{}).amount,D("125"))

    def test_different_month_lengths(self):
        cutoff=date(2026,5,30)
        obs=p.Observation(cutoff,D("100"))
        h={date(2026,2,1):p.History(date(2026,2,1),date(2026,2,28),D("40"),D("40")),
           date(2026,3,1):p.History(date(2026,3,1),date(2026,3,30),D("40"),D("50")),
           date(2026,4,1):p.History(date(2026,4,1),date(2026,4,30),D("60"),D("60"))}
        self.assertEqual(p.forecast_source(cutoff,obs,h).amount,D("100"))

    def test_legacy_curve_applies_to_base_only(self):
        r=p.forecast_legacy_components(self.cutoff,self.obs(11,"110"),self.obs(10,"20"),D(".5"))
        self.assertEqual(p.summarize(r)["projected_close"],D("282.00"))

    def test_grouped_once(self):
        r=p.forecast_candidate(self.cutoff,{"ultra":self.obs(11,"110")},{},
                               grouped_aggregators=self.obs(10,"20"),split_verified=False)
        self.assertEqual(set(r),{"ultra","aggregators"})
        self.assertEqual(p.summarize(r)["projected_close"],D("372.00"))

    def test_partial(self):
        r=p.forecast_candidate(self.cutoff,{"ultra":self.obs(11,"110"),"wellhub":self.obs(10,"20")},
                               {},grouped_aggregators=None,split_verified=True)
        s=p.summarize(r)
        self.assertEqual(s["status"],"partial")
        self.assertIsNone(s["projected_close"])
        self.assertEqual(s["covered_subtotal"],D("372.00"))

    def test_double_count_rejected(self):
        missing=p.forecast_source(self.cutoff,None,{})
        with self.assertRaises(ValueError):
            p.summarize({"ultra":missing,"aggregators":missing,"wellhub":missing})


if __name__ == "__main__":
    unittest.main()


def test_december_policy_selected_only_for_december_and_explicit_rollout():
    from app.warehouse.services.track_income_forecast_policy import (
        official_policy_for_date, DECEMBER_POLICY_VERSION, OFFICIAL_POLICY_VERSION,
    )
    from datetime import date
    for month in range(1,13):
        cut=date(2026,month,11)
        assert official_policy_for_date(cut)==OFFICIAL_POLICY_VERSION
        assert official_policy_for_date(cut,december_enabled=True)==(
            DECEMBER_POLICY_VERSION if month==12 else OFFICIAL_POLICY_VERSION)


def test_december_base_projection_and_fallback():
    from app.warehouse.services.track_income_forecast_policy import forecast_december_base, Observation
    from datetime import date
    from decimal import Decimal
    d=date(2026,12,11)
    obs=Observation(d,Decimal("100000"))
    assert forecast_december_base(d,obs,Decimal(".4")).amount==Decimal("250000")
    assert forecast_december_base(d,obs,None).method=="linear_mtd_pace"
    assert forecast_december_base(d,None,Decimal(".4")).amount is None
    end=date(2026,12,31)
    assert forecast_december_base(end,Observation(end,Decimal("12")),None).amount==Decimal("12")
