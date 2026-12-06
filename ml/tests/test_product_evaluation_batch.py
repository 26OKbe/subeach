"""Batch failure and provenance checks using synthetic files; no research data is read."""

import contextlib
import io
import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from ml.faq_ml.evaluate_product_plan import execute_plan
from ml.faq_ml.retrieval_data import digest


class ProductEvaluationBatchTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        previous = Path.cwd()
        self.addCleanup(os.chdir, previous)
        os.chdir(self.directory.name)
        rows = []
        for run_id in ["fixture-one", "fixture-two"]:
            output = Path("artifacts") / run_id
            output.mkdir(parents=True)
            config = Path(f"{run_id}.json")
            config.write_text(
                json.dumps({"run_id": run_id, "output_dir": output.as_posix()}),
                encoding="utf-8",
            )
            rows.append(
                {
                    "run_id": run_id,
                    "config": config.as_posix(),
                    "config_sha256": digest(config),
                }
            )
        self.plan = Path("plan.json")
        self.plan.write_text(
            json.dumps({"status": "final", "runs": rows}), encoding="utf-8"
        )
        self.record = Path("record.json")

    def test_failure_stops_next_run_and_preserves_record_log_and_partial_output(self):
        partial = Path("artifacts/fixture-one/sealed-test-predictions.json")

        def fail_process(command, **kwargs):
            partial.write_text("partial synthetic fixture", encoding="utf-8")
            kwargs["stdout"].write("synthetic worker error\n")
            return subprocess.CompletedProcess(command, returncode=9)

        with (
            mock.patch(
                "ml.faq_ml.evaluate_product_plan.validate_selected_run",
                return_value={"fixture_only": True},
            ),
            mock.patch(
                "ml.faq_ml.evaluate_product_plan.subprocess.run",
                side_effect=fail_process,
            ) as process,
            self.assertRaises(RuntimeError),
        ):
            execute_plan(self.plan, self.record)
        self.assertEqual(process.call_count, 1)
        record = json.loads(self.record.read_text(encoding="utf-8"))
        self.assertEqual(record["status"], "failed")
        self.assertEqual(record["runs"][0]["status"], "failed")
        self.assertEqual(record["runs"][1]["status"], "preflight-complete")
        self.assertTrue(partial.exists())
        self.assertIn(
            "synthetic worker error",
            Path("work/fixture-one-v3-heldout.log").read_text(encoding="utf-8"),
        )
        with self.assertRaises(FileExistsError):
            execute_plan(self.plan, self.record)

    def test_configuration_mismatch_prevents_any_subprocess(self):
        Path("fixture-two.json").write_text("{}", encoding="utf-8")
        with (
            mock.patch(
                "ml.faq_ml.evaluate_product_plan.validate_selected_run",
                return_value={"fixture_only": True},
            ),
            mock.patch("ml.faq_ml.evaluate_product_plan.subprocess.run") as process,
            self.assertRaisesRegex(ValueError, "Configuration changed"),
        ):
            execute_plan(self.plan, self.record)
        process.assert_not_called()
        self.assertFalse(Path("work").exists())
        record = json.loads(self.record.read_text(encoding="utf-8"))
        self.assertEqual(record["status"], "failed")
        self.assertNotIn("batch_started_at_utc", record)

    def test_completed_batch_records_exact_output_hashes_and_times(self):
        def complete_process(command, **kwargs):
            config_path = Path(command[command.index("--config") + 1])
            config = json.loads(config_path.read_text(encoding="utf-8"))
            output = Path(config["output_dir"])
            (output / "sealed-test-result.json").write_text(
                json.dumps({"run_id": config["run_id"], "test_evaluated": True}),
                encoding="utf-8",
            )
            (output / "sealed-test-predictions.json").write_text("[]", encoding="utf-8")
            return subprocess.CompletedProcess(command, returncode=0)

        with (
            mock.patch(
                "ml.faq_ml.evaluate_product_plan.validate_selected_run",
                return_value={"fixture_only": True},
            ),
            mock.patch(
                "ml.faq_ml.evaluate_product_plan.subprocess.run",
                side_effect=complete_process,
            ),
            contextlib.redirect_stdout(io.StringIO()),
        ):
            execute_plan(self.plan, self.record)
        record = json.loads(self.record.read_text(encoding="utf-8"))
        self.assertEqual(record["status"], "completed")
        self.assertEqual(record["plan_sha256"], digest(self.plan))
        for row in record["runs"]:
            self.assertEqual(row["status"], "completed")
            self.assertIn("process_started_at_utc", row)
            self.assertIn("process_finished_at_utc", row)
            self.assertGreaterEqual(row["elapsed_seconds"], 0)
            self.assertEqual(
                row["result_sha256"],
                digest(Path(row["output_dir"]) / "sealed-test-result.json"),
            )


if __name__ == "__main__":
    unittest.main()
