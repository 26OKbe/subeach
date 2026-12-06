"""Protocol checks: graded labels, eligible denominators, and false-negative masking."""

import math
import json
import tempfile
import unittest
from unittest import mock
from pathlib import Path

import torch

from ml.faq_ml.product_ranking import (
    graded_metrics,
    sampled_query_loss,
    frozen_identity,
    train_product_bpe,
)
from ml.faq_ml.retrieval_data import read_jsonl
from ml.faq_ml.retrieval_models import ScratchRetriever


class ProductRankingTests(unittest.TestCase):
    def test_train_bpe_special_tokens_truncation_and_neural_contract(self):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory)
            training = [
                {
                    "query": "wireless mouse",
                    "candidates": [{"document_id": "a"}, {"document_id": "b"}],
                }
            ]
            train_product_bpe(
                training,
                {
                    "a": "A wireless mouse for desktop computers",
                    "b": "Computer mouse with a USB receiver",
                },
                output,
                800,
            )
            config = {
                "tokenizer_type": "train-only-byte-bpe",
                "local_tokenizer": str(output / "tokenizer.json"),
                "max_length": 12,
                "hidden_size": 32,
                "intermediate_size": 64,
                "layers": 1,
                "attention_heads": 4,
                "kv_heads": 2,
            }
            model = ScratchRetriever({}, config).eval()
            texts = ["wireless mouse " * 20, "USB [PAD] receiver"]
            signatures = model.document_signatures(texts)
            self.assertEqual(
                [
                    model.tokenizer.token_to_id(token)
                    for token in ["[PAD]", "[UNK]", "[BOS]", "[EOS]"]
                ],
                [0, 1, 2, 3],
            )
            self.assertTrue(
                all(
                    row[0] == 2 and row[-1] == 3 and len(row) <= 12
                    for row in signatures
                )
            )
            self.assertEqual(
                model.backbone.get_input_embeddings().num_embeddings,
                model.tokenizer.get_vocab_size(),
            )
            with (
                torch.inference_mode(),
                mock.patch.object(
                    model.backbone, "forward", wraps=model.backbone.forward
                ) as forward,
            ):
                vectors = model(texts)
            self.assertEqual(
                forward.call_args.kwargs["attention_mask"].sum(dim=1).tolist(),
                [len(row) for row in signatures],
            )
            self.assertEqual(tuple(vectors.shape), (2, 32))
            torch.testing.assert_close(vectors.norm(dim=1), torch.ones(2))

    def test_linear_gains_and_queries_without_exact(self):
        def prediction(labels, order):
            return {
                "relevance_labels": labels,
                "top_results": [{"document_id": key} for key in order],
            }

        metrics = graded_metrics(
            [
                prediction(
                    {"e1": "E", "e2": "E", "s": "S", "i": "I"}, ["s", "e1", "i", "e2"]
                ),
                prediction({"c": "C", "i": "I"}, ["c", "i"]),
            ]
        )
        expected_first = (0.1 + 1 / math.log2(3) + 1 / math.log2(5)) / (
            1 + 1 / math.log2(3) + 0.1 / 2
        )
        self.assertAlmostEqual(metrics["ndcg@10"], (expected_first + 1) / 2)
        self.assertEqual(metrics["eligible_exact_queries"], 1)
        self.assertEqual(metrics["without_exact_queries"], 1)
        self.assertEqual(metrics["exact_recall@1"], 0)
        self.assertEqual(metrics["exact_recall@5"], 1)
        self.assertEqual(metrics["exact_mrr@10"], 0.5)

    def test_partial_or_duplicate_ranking_rejected(self):
        for ids in (["e"], ["e", "e"]):
            with self.assertRaises(ValueError):
                graded_metrics(
                    [
                        {
                            "relevance_labels": {"e": "E", "s": "S"},
                            "top_results": [{"document_id": key} for key in ids],
                        }
                    ]
                )

    def test_unjudged_and_other_query_scores_have_zero_gradient(self):
        # x is another query's positive/unknown for this query, and must not become a negative.
        scores = torch.tensor([[2.0, 1.0, 200.0]], requires_grad=True)
        loss = sampled_query_loss(scores, [(["e"], ["i"])], ["e", "i", "x"])
        self.assertAlmostEqual(float(loss.detach()), math.log1p(math.exp(-1)), places=6)
        loss.backward()
        self.assertEqual(float(scores.grad[0, 2]), 0.0)

    def test_json_unicode_line_separator_is_not_a_record_boundary(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "rows.jsonl"
            path.write_text('{"text":"商品\u2028说明"}\n', encoding="utf-8")
            self.assertEqual(read_jsonl(path), [{"text": "商品\u2028说明"}])

    def test_freeze_rejects_changed_training_identity_but_allows_ui_sample_update(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            dataset = root / "data"
            output = root / "run"
            dataset.mkdir()
            output.mkdir()
            config = {
                "output_dir": str(output),
                "dataset": str(dataset),
                "architecture": "bm25-word",
                "seed": 42,
            }
            manifest = {
                "dataset_id": "toy",
                "revision": "fixed",
                "output_sha256": {
                    "corpus.jsonl": "corpus",
                    "queries.jsonl": "development",
                },
                "additional_sha256": {
                    "queries-test.sealed.jsonl": "sealed",
                    "products.demo.jsonl": "old-ui",
                },
            }
            for path, value in [
                (output / "config.json", config),
                (output / "data-manifest.json", manifest),
                (output / "result.json", {"data_sha256": manifest["output_sha256"]}),
            ]:
                path.write_text(json.dumps(value), encoding="utf-8")
            manifest["additional_sha256"]["products.demo.jsonl"] = "new-ui"
            (dataset / "manifest.json").write_text(
                json.dumps(manifest), encoding="utf-8"
            )
            self.assertEqual(frozen_identity(config)["config"], config)
            with self.assertRaises(ValueError):
                frozen_identity({**config, "seed": 99})
            manifest["additional_sha256"]["queries-test.sealed.jsonl"] = "changed-test"
            (dataset / "manifest.json").write_text(
                json.dumps(manifest), encoding="utf-8"
            )
            with self.assertRaises(ValueError):
                frozen_identity(config)


if __name__ == "__main__":
    unittest.main()
