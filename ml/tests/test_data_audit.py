import unittest
from ml.faq_ml.data_audit import audit

def row(identifier="q1", query="如何申请退款", group="g1", split="train"):
    return {"id":identifier,"query":query,"faq_id":"refund-apply","intent":"refund_apply",
            "seed_group":group,"split":split,"source":"test-fixture","source_type":"synthetic",
            "review_status":"human-reviewed"}

class DataAuditTest(unittest.TestCase):
    def test_same_source_must_not_cross_splits(self):
        result = audit([row(), row("q2", "想退钱怎么办", split="test")])
        self.assertFalse(result["valid"])
        self.assertTrue(any("source group crosses" in value for value in result["errors"]))

    def test_punctuation_cannot_hide_duplicate(self):
        result = audit([row(), row("q2", "如何申请退款？", "g2", "test")])
        self.assertFalse(result["valid"])

    def test_test_data_needs_review(self):
        item = row(split="test")
        item["review_status"] = "generated"
        self.assertFalse(audit([item])["valid"])

    def test_separate_reviewed_groups_are_valid(self):
        self.assertTrue(audit([row(), row("q2", "快递什么时候送来", "g2", "test")])["valid"])

if __name__ == "__main__":
    unittest.main()
