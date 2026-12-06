"""CPU-only recovery and automatic evaluation integrity checks; no held-out data is opened."""

import json
import io
import contextlib
import os
import random
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import torch
from torch import nn

from ml.faq_ml.retrieval_data import digest
from ml.faq_ml.training_state import (
    atomic_checkpoint,
    begin_training,
    capture_rng,
    process_exists,
    restore_rng,
    update_state,
    validate_resume,
)
from ml.faq_ml.product_ranking import frozen_identity, validate_selected_run, run


class TrainingRecoveryTests(unittest.TestCase):
    def test_real_cpu_runner_interruption_resumes_same_epoch_trajectory(self):
        with (
            tempfile.TemporaryDirectory() as directory,
            contextlib.redirect_stdout(io.StringIO()),
        ):
            root = Path(directory)
            data = root / "dataset"
            data.mkdir()
            corpus = [{"id": f"p{i}", "text": f"item {i} charger"} for i in range(6)]
            rows = []
            for i in range(6):
                negative = (i + 1) % 4 if i < 4 else (5 if i == 4 else 4)
                rows.append(
                    {
                        "id": f"q{i}",
                        "query": f"find item {i}",
                        "source_group": f"group{i}",
                        "split": "train" if i < 4 else "validation",
                        "positive_ids": [f"p{i}"],
                        "candidates": [
                            {"document_id": f"p{i}", "label": "E"},
                            {"document_id": f"p{negative}", "label": "I"},
                        ],
                    }
                )
            for name, values in [("corpus.jsonl", corpus), ("queries.jsonl", rows)]:
                (data / name).write_text(
                    "".join(json.dumps(row) + "\n" for row in values), encoding="utf-8"
                )
            manifest = {
                "dataset_id": "synthetic-unit-fixture",
                "revision": "unit-only",
                "output_sha256": {
                    name: digest(data / name)
                    for name in ["corpus.jsonl", "queries.jsonl"]
                },
                "additional_sha256": {
                    "queries-test.sealed.jsonl": "not-created-or-read"
                },
            }
            (data / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
            common = {
                "dataset": str(data),
                "architecture": "scratch-llama",
                "training_mode": "random-initialization-full-training",
                "seed": 17,
                "device": "cpu",
                "cpu_threads": 1,
                "vocab_limit": 128,
                "hidden_size": 32,
                "intermediate_size": 64,
                "layers": 1,
                "attention_heads": 4,
                "kv_heads": 2,
                "max_length": 32,
                "batch_size": 2,
                "eval_batch_size": 4,
                "epochs": 2,
                "learning_rate": 0.001,
                "weight_decay": 0.01,
                "temperature": 0.05,
                "negative_sampling": "judged-lexical-hard",
            }
            uninterrupted = {
                **common,
                "run_id": "unit-full",
                "output_dir": str(root / "full"),
            }
            interrupted = {
                **common,
                "run_id": "unit-resume",
                "output_dir": str(root / "resume"),
            }
            begin_training(uninterrupted, None)
            run(uninterrupted)
            update_state(Path(uninterrupted["output_dir"]), "completed")
            begin_training(interrupted, None)

            def interrupt_after_commit(output, status, **details):
                if (
                    details.get("phase") == "epoch-committed"
                    and details["last_completed_epoch"] == 1
                ):
                    raise RuntimeError(
                        "simulated interruption after atomic epoch commit"
                    )
                update_state(output, status, **details)

            with mock.patch(
                "ml.faq_ml.product_ranking.update_state",
                side_effect=interrupt_after_commit,
            ):
                with self.assertRaisesRegex(RuntimeError, "simulated interruption"):
                    run(interrupted)
            recovered_output = Path(interrupted["output_dir"])
            update_state(
                recovered_output, "failed", error_summary="simulated interruption"
            )
            checkpoint_path = recovered_output / "last-checkpoint.pt"
            begin_training(interrupted, checkpoint_path)
            run(interrupted, resume=checkpoint_path)
            update_state(recovered_output, "completed")
            full = torch.load(
                Path(uninterrupted["output_dir"]) / "last-checkpoint.pt",
                map_location="cpu",
                weights_only=True,
            )
            recovered = torch.load(
                checkpoint_path, map_location="cpu", weights_only=True
            )
            self.assertEqual(recovered["epoch"], 2)
            self.assertEqual(
                [r["mean_train_loss"] for r in recovered["history"]],
                [r["mean_train_loss"] for r in full["history"]],
            )
            for name, value in recovered["model"].items():
                torch.testing.assert_close(value, full["model"][name], rtol=0, atol=0)
            self.assertEqual(
                json.loads((recovered_output / "result.json").read_text())[
                    "resumed_from_epoch"
                ],
                1,
            )
            self.assertFalse((data / "queries-test.sealed.jsonl").exists())

    def test_epoch_recovery_restores_dropout_optimizer_and_python_torch_rng(self):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory)
            torch.manual_seed(17)
            random.seed(17)

            def network():
                return nn.Sequential(nn.Linear(3, 7), nn.Dropout(0.4), nn.Linear(7, 2))

            def step(model, optimizer):
                optimizer.zero_grad()
                loss = ((model(torch.randn(4, 3)) - torch.randn(4, 2)) ** 2).mean() * (
                    1 + random.random()
                )
                loss.backward()
                optimizer.step()
                return loss.detach().clone()

            model = network()
            optimizer = torch.optim.AdamW(model.parameters(), lr=0.01)
            step(model, optimizer)
            config = {"epochs": 2, "seed": 17}
            atomic_checkpoint(output / "selected.pt", model.state_dict())
            payload = {
                "checkpoint_schema": 2,
                "config": config,
                "data_sha256": {"train": "data"},
                "input_encoder_files_sha256": {"tokenizer": "input"},
                "epoch": 1,
                "history": [{"epoch": 1}],
                "best_checkpoint_file": "selected.pt",
                "best_checkpoint_sha256": digest(output / "selected.pt"),
                "rng": capture_rng(include_cuda=False),
                "model": model.state_dict(),
                "optimizer": optimizer.state_dict(),
            }
            atomic_checkpoint(output / "last-checkpoint.pt", payload)
            expected_loss = step(model, optimizer)
            expected_state = {
                name: value.clone() for name, value in model.state_dict().items()
            }
            recovered = network()
            recovered_optimizer = torch.optim.AdamW(recovered.parameters(), lr=0.01)
            restored = torch.load(
                output / "last-checkpoint.pt", map_location="cpu", weights_only=True
            )
            validate_resume(
                restored, config, {"train": "data"}, {"tokenizer": "input"}, output
            )
            recovered.load_state_dict(restored["model"])
            recovered_optimizer.load_state_dict(restored["optimizer"])
            restore_rng(restored["rng"])
            actual_loss = step(recovered, recovered_optimizer)
            torch.testing.assert_close(actual_loss, expected_loss, rtol=0, atol=0)
            for name, value in recovered.state_dict().items():
                torch.testing.assert_close(value, expected_state[name], rtol=0, atol=0)
            with self.assertRaises(ValueError):
                validate_resume(
                    restored,
                    {**config, "seed": 99},
                    {"train": "data"},
                    {"tokenizer": "input"},
                    output,
                )
            with self.assertRaises(ValueError):
                validate_resume(
                    restored,
                    config,
                    {"train": "changed"},
                    {"tokenizer": "input"},
                    output,
                )
            with self.assertRaises(ValueError):
                validate_resume(
                    restored,
                    config,
                    {"train": "data"},
                    {"tokenizer": "changed"},
                    output,
                )

    def test_failed_checkpoint_write_keeps_last_committed_file(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "last.pt"
            atomic_checkpoint(path, {"epoch": 1})
            before = digest(path)
            with mock.patch(
                "ml.faq_ml.training_state.torch.save",
                side_effect=OSError("disk write interrupted"),
            ):
                with self.assertRaises(OSError):
                    atomic_checkpoint(path, {"epoch": 2})
            self.assertEqual(digest(path), before)

    def test_lifecycle_recovery_and_completed_output_protection(self):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory)
            config = {"run_id": "unit", "output_dir": directory}
            self.assertTrue(process_exists(os.getpid()))
            begin_training(config, None)
            with self.assertRaises(ValueError):
                begin_training(config, None)
            update_state(output, "running", phase="training")
            update_state(output, "failed", error_summary="simulated interruption")
            checkpoint = output / "last-checkpoint.pt"
            checkpoint.write_bytes(b"placeholder-for-path-validation")
            begin_training(config, checkpoint)
            update_state(output, "completed")
            with self.assertRaises(ValueError):
                begin_training(config, checkpoint)
            events = [
                json.loads(line)["status"]
                for line in (output / "run-events.jsonl").read_text().splitlines()
            ]
            self.assertEqual(
                events, ["started", "running", "failed", "started", "completed"]
            )

    def test_evaluation_records_source_changes_but_rejects_data_and_output_changes(
        self,
    ):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            data, output = root / "data", root / "run"
            data.mkdir()
            output.mkdir()
            (data / "corpus.jsonl").write_text("corpus", encoding="utf-8")
            (data / "queries.jsonl").write_text("development", encoding="utf-8")
            config = {
                "run_id": "unit",
                "output_dir": str(output),
                "dataset": str(data),
                "architecture": "bm25-word",
            }
            hashes = {
                name: digest(data / name) for name in ["corpus.jsonl", "queries.jsonl"]
            }
            manifest = {
                "dataset_id": "unit",
                "revision": "fixed",
                "output_sha256": hashes,
                "additional_sha256": {"queries-test.sealed.jsonl": "never-opened"},
            }
            result = {
                "status": "completed-development",
                "selected_epoch": 0,
                "data_sha256": hashes,
                "test_evaluated": False,
            }
            for path, value in [
                (data / "manifest.json", manifest),
                (output / "data-manifest.json", manifest),
                (output / "config.json", config),
                (output / "result.json", result),
            ]:
                path.write_text(json.dumps(value), encoding="utf-8")
            identity = frozen_identity(config)
            identity["implementation_sha256"] = {
                "older-evaluation-source": "historical"
            }
            (output / "evaluation-freeze.json").write_text(
                json.dumps(identity), encoding="utf-8"
            )
            provenance = validate_selected_run(config)
            self.assertTrue(provenance["implementation_changed_since_selection_record"])
            # There is no sealed file in this fixture; successful validation cannot have read it.
            (data / "queries.jsonl").write_text("tampered", encoding="utf-8")
            with self.assertRaises(ValueError):
                validate_selected_run(config)
            (data / "queries.jsonl").write_text("development", encoding="utf-8")
            (output / "sealed-test-result.json").write_text(
                "existing", encoding="utf-8"
            )
            with self.assertRaises(ValueError):
                validate_selected_run(config)


if __name__ == "__main__":
    unittest.main()
