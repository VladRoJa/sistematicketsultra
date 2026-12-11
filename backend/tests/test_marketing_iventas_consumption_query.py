import unittest
from datetime import datetime, timezone
from app.services.marketing_iventas_consumption_query import summarize_dispatch_rows

def row(id="lot1", stats=True):
    return {"provider_campaign_id": id, "recipient_count": 10,
            "fetched_at": datetime.now(timezone.utc) if stats else None,
            "raw_sent": 1, "raw_delivered": 3, "raw_viewed": 4, "raw_failed": 2}

class CohortTests(unittest.TestCase):
    def test_received_not_sent_pending(self):
        r = summarize_dispatch_rows([row()])
        self.assertEqual(r["received"], 7)
        self.assertEqual(r["sent_pending"], 1)
        self.assertTrue(r["complete"])
    def test_unknown_not_zero(self):
        r = summarize_dispatch_rows([row(), row("lot2", False)])
        self.assertEqual(r["received"], 7)
        self.assertEqual(r["recipients_without_stats"], 10)
        self.assertFalse(r["complete"])
    def test_duplicate_rejected(self):
        with self.assertRaises(ValueError):
            summarize_dispatch_rows([row(), row()])
    def test_conflict_excluded(self):
        r = row()
        r["raw_viewed"] = 99
        s = summarize_dispatch_rows([r])
        self.assertEqual(s["received"], 0)
        self.assertEqual(s["without_status"], 10)
        self.assertEqual(s["count_conflict_lots"], 1)
        self.assertFalse(s["complete"])

    def test_requested_category_conserves_received_and_unknown(self):
        a,b,c=row("a"),row("b"),row("c")
        a["requested_category"]="UTILITY"
        b["requested_category"]="MARKETING"
        c["requested_category"]="PENDING"
        r=summarize_dispatch_rows([a,b,c])
        self.assertEqual(r["requested_utility_received"],7)
        self.assertEqual(r["requested_marketing_received"],7)
        self.assertEqual(r["category_pending_received"],7)
        self.assertEqual(r["received"],21)
