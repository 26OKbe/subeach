import unittest

from ml.faq_ml.retrieval_data import train_vocab
from ml.faq_ml.retrieval_metrics import ranking_metrics


class RetrievalProtocolTest(unittest.TestCase):
    def test_vocabulary_excludes_validation_and_unrelated_documents(self):
        rows = [
            {"query": "训练", "positive_id": "a", "split": "train"},
            {"query": "验", "positive_id": "b", "split": "validation"},
        ]
        vocab = train_vocab(rows, {"a": "回答", "b": "证", "c": "其他"}, 100)
        self.assertTrue(set("训练回答") <= vocab.keys())
        self.assertFalse(set("验证其他") & vocab.keys())

    def test_rank_metrics_use_candidate_order_not_similarity_magnitude(self):
        rows = [
            {"positive_id": "a", "top_results": [{"document_id": "a"}]},
            {
                "positive_id": "b",
                "top_results": [{"document_id": "a"}, {"document_id": "b"}],
            },
            {"positive_id": "c", "top_results": [{"document_id": "a"}]},
        ]
        result = ranking_metrics(rows)
        self.assertAlmostEqual(result["recall@1"], 1 / 3)
        self.assertAlmostEqual(result["recall@5"], 2 / 3)
        self.assertAlmostEqual(result["mrr@10"], 0.5)


if __name__ == "__main__":
    unittest.main()
