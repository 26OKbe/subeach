"""Keep saved test metrics separate from development selection and training cost."""

from contextlib import redirect_stdout
import hashlib
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest import mock

from ml.faq_ml import summarize_product_seeds as summary


def write(path: Path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value), encoding="utf-8")


def metrics(value):
    return {
        **{
            key: value
            for key in (
                "ndcg@10",
                "ndcg_full",
                "exact_hit@1",
                "exact_recall@1",
                "exact_recall@5",
                "exact_mrr@10",
            )
        },
        "eligible_exact_queries": 256,
        "without_exact_queries": 0,
    }


class ProductSeedSummaryTests(unittest.TestCase):
    def setUp(self):
        temporary_root = summary.ROOT / "work/tmp"
        temporary_root.mkdir(parents=True, exist_ok=True)
        self.directory = tempfile.TemporaryDirectory(dir=temporary_root)
        self.addCleanup(self.directory.cleanup)
        self.root = Path(self.directory.name)
        self.data = {"queries.jsonl": "query-digest", "corpus.jsonl": "corpus-digest"}
        self.plan = {
            "runs": [],
            "required_training_seeds": [42, 43, 44],
            "status": "final",
            "data_sha256": self.data,
            "sealed_sha256": "heldout-digest",
        }
        for seed in (42, 43, 44):
            run_id = f"scratch-s{seed}"
            config_path = self.root / f"configs/{run_id}.json"
            config = {
                "run_id": run_id,
                "seed": seed,
                "output_dir": f"artifacts/{run_id}",
                "label": f"Scratch · seed {seed}",
            }
            write(config_path, config)
            self.plan["runs"].append(
                {
                    "run_id": run_id,
                    "seed": seed,
                    "role": "main",
                    "method": "scratch-modern",
                    "config": config_path.relative_to(self.root).as_posix(),
                    "config_sha256": hashlib.sha256(
                        config_path.read_bytes()
                    ).hexdigest(),
                }
            )
            write(
                self.root / config["output_dir"] / "result.json",
                {
                    "run_id": run_id,
                    "status": "completed-development",
                    "data_sha256": self.data,
                    "selected_validation": metrics((seed - 41) / 10),
                    "selected_epoch": 0 if seed == 43 else 3,
                    "history": [
                        {"training_seconds": 20, "validation": metrics(0.1)}
                        for _ in range(3)
                    ],
                },
            )
            write(
                self.root / config["output_dir"] / "sealed-test-result.json",
                {
                    "run_id": run_id,
                    "status": "completed-local-heldout",
                    "test_evaluated": True,
                    "official_test_used": False,
                    "data_sha256": self.data,
                    "heldout_sha256": "heldout-digest",
                    "metrics": metrics((seed - 35) / 10),
                },
            )
        write(self.root / "plan.json", self.plan)

    def run_summary(self, *extra):
        with (
            mock.patch.object(summary, "ROOT", self.root),
            mock.patch("sys.argv", ["summarize", "--plan", "plan.json", *extra]),
            redirect_stdout(io.StringIO()),
        ):
            summary.main()
        name = "esci-us-multiseed-test" if "--heldout" in extra else "esci-us-multiseed"
        return json.loads(
            (self.root / f"experiments/benchmarks/collections/{name}.json").read_text(
                encoding="utf-8"
            )
        )

    def test_heldout_values_keep_development_choice_cost_and_source(self):
        development = self.root / "artifacts/scratch-s43/result.json"
        before = development.read_bytes()
        result = self.run_summary("--heldout")
        score = result["methodSummary"][0]["summary"]["ndcg@10"]
        self.assertAlmostEqual(score["mean"], 0.8)
        self.assertAlmostEqual(score["sample_sd_ddof1"], 0.1)
        selected = next(row for row in result["runs"] if row["seed"] == 43)
        self.assertEqual(selected["selectedEpoch"], 0)
        self.assertEqual(selected["trainingSeconds"], 60)
        self.assertTrue(selected["testEvaluated"])
        self.assertIn("验证回退初始化", selected["label"])
        self.assertEqual(selected["label"].count("seed"), 1)
        self.assertEqual(before, development.read_bytes())
        self.assertFalse(
            (self.root / "data").exists()
        )  # No raw dataset needed or opened.

    def test_development_remains_separate(self):
        result = self.run_summary()
        self.assertAlmostEqual(
            result["methodSummary"][0]["summary"]["ndcg@10"]["mean"], 0.2
        )
        self.assertFalse(any(row["testEvaluated"] for row in result["runs"]))
        self.assertFalse(
            (
                self.root
                / "experiments/benchmarks/collections/esci-us-multiseed-test.json"
            ).exists()
        )

    def test_missing_test_does_not_publish_false_three_seed_summary(self):
        (self.root / "artifacts/scratch-s44/sealed-test-result.json").unlink()
        result = self.run_summary("--heldout")
        self.assertEqual(len(result["runs"]), 2)
        self.assertEqual(len(result["pending"]), 1)
        self.assertIsNone(result["methodSummary"][0]["summary"]["ndcg@10"]["mean"])
        self.assertIsNone(
            result["methodSummary"][0]["summary"]["ndcg@10"]["sample_sd_ddof1"]
        )

    def test_wrong_heldout_identity_is_rejected(self):
        path = self.root / "artifacts/scratch-s44/sealed-test-result.json"
        invalid = json.loads(path.read_text(encoding="utf-8"))
        invalid["heldout_sha256"] = "another-dataset"
        write(path, invalid)
        with self.assertRaisesRegex(ValueError, "local-test identity"):
            self.run_summary("--heldout")


if __name__ == "__main__":
    unittest.main()
