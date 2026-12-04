"""Focal, synthetic tests for MR-01; do not certify production evidence."""
from datetime import date
from fractions import Fraction
import unittest

from app.warehouse.services.track_retention_survival import (
    VerifiedEpisode, anniversary, tenure, calculate_survival,
    conditional_quitting_risk,
)

D = date.fromisoformat


class TestTrackRetentionSurvival(unittest.TestCase):
    def test_calendar_anniversaries(self):
        self.assertEqual(anniversary(D("2024-01-31"), 1), D("2024-02-29"))
        self.assertEqual(anniversary(D("2024-01-31"), 2), D("2024-03-31"))
        self.assertEqual(tenure(D("2024-01-31"), D("2024-02-29")), 1)
        self.assertEqual(tenure(D("2024-01-31"), D("2024-03-15")),
                         Fraction(1) + Fraction(15,31))

    def test_exit_before_tied_censor_and_no_extrapolation(self):
        start = D("2026-01-01")
        cutoff = D("2026-04-01")
        rows = [
            VerifiedEpisode("a","a",start,cutoff,D("2026-02-01")),
            VerifiedEpisode("b","b",start,D("2026-01-31")),
            VerifiedEpisode("c","c",start,cutoff,D("2026-03-01")),
            VerifiedEpisode("d","d",start,cutoff),
        ]
        r = calculate_survival(rows, cutoff=cutoff, milestones=(0,1,2,3,4))
        self.assertEqual([p.survival for p in r.points],
                         [1,Fraction(3,4),Fraction(3,8),Fraction(3,8),None])
        self.assertEqual(r.points[1].at_risk,4)
        self.assertEqual(r.points[1].censored_through,1)
        self.assertEqual(r.median_months,2)
        self.assertEqual(conditional_quitting_risk(r.points[1],r.points[2]),Fraction(1,2))
        self.assertIsNone(conditional_quitting_risk(r.points[3],r.points[4]))

    def test_no_members_at_horizon_after_censor(self):
        r = calculate_survival([VerifiedEpisode("a","a",D("2026-01-01"),D("2026-01-31"))],
                               cutoff=D("2026-02-01"), milestones=(0,1))
        self.assertIsNone(r.points[1].survival)
        self.assertIsNone(r.median_months)

    def test_all_exited(self):
        r = calculate_survival([VerifiedEpisode("a","a",D("2026-01-01"),
                                               D("2026-02-01"),D("2026-02-01"))],
                               cutoff=D("2026-02-01"), milestones=(1,12))
        self.assertEqual([p.survival for p in r.points],[0,0])
        self.assertEqual(r.median_months,1)
        self.assertIsNone(conditional_quitting_risk(*r.points))

    def test_empty(self):
        r = calculate_survival([],cutoff=D("2026-02-01"))
        self.assertTrue(all(p.survival is None for p in r.points))
        self.assertIsNone(r.median_months)

    def test_duplicate_and_overlap_rejected(self):
        a = VerifiedEpisode("a","m",D("2026-01-01"),D("2026-02-01"))
        b = VerifiedEpisode("b","m",D("2026-02-01"),D("2026-03-01"))
        for rows in ([a,a],[a,b]):
            with self.assertRaises(ValueError):
                calculate_survival(rows, cutoff=D("2026-03-01"))

    def test_reactivation_is_new_episode(self):
        rows = [
            VerifiedEpisode("a","m",D("2026-01-01"),D("2026-02-01"),D("2026-02-01")),
            VerifiedEpisode("b","m",D("2026-02-10"),D("2026-03-10")),
        ]
        r = calculate_survival(rows, cutoff=D("2026-03-10"), milestones=(1,))
        self.assertEqual((r.episode_count,r.member_count),(2,1))
        self.assertEqual(r.points[0].survival,Fraction(1,2))

    def test_reject_future_and_unverified_exit(self):
        for e in (
            VerifiedEpisode("a","a",D("2026-01-01"),D("2026-03-01")),
            VerifiedEpisode("a","a",D("2026-01-01"),D("2026-01-15"),D("2026-02-01")),
        ):
            with self.assertRaises(ValueError):
                calculate_survival([e],cutoff=D("2026-02-01"))


if __name__ == "__main__":
    unittest.main()
