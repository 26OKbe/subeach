"""Historical inactive prototype of a strict suite/receipt audit.

The research supervision subsequently chose lightweight per-run identity checks.
This prototype is retained as history, is not a production dependency, and is
not required to authorize training or holdout evaluation. Do not integrate it
as an approval gate without a new explicit research decision.

This module does not import model/training code, parse sealed queries, or evaluate
models. An approval is an immutable artifact bound to one complete plan/suite.
"""

from __future__ import annotations

import argparse
import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
REQUIRED_IMPLEMENTATIONS = {
    "product_ranking.py",
    "retrieval_models.py",
    "retrieval_data.py",
    "train_retrieval.py",
    "evaluation_gate.py",
}


def read_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8-sig"))


def digest(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def project_path(value: str | Path) -> Path:
    path = Path(value)
    resolved = (ROOT / path).resolve() if not path.is_absolute() else path.resolve()
    if not resolved.is_relative_to(ROOT):
        raise ValueError("Evaluation identity paths must stay inside the project")
    return resolved


def audit_suite(plan_path: Path, suite_path: Path) -> dict[str, Any]:
    plan_path, suite_path = project_path(plan_path), project_path(suite_path)
    plan, suite = read_json(plan_path), read_json(suite_path)
    failures: list[str] = []
    run_checks: list[dict[str, Any]] = []

    def check(condition: bool, reason: str) -> None:
        if not condition:
            failures.append(reason)

    check(plan.get("status") == "final", "Plan is not final")
    check(plan.get("pending_decisions") == [], "Unresolved matrix decisions remain")
    check(suite.get("status") == "frozen", "Suite is not frozen")
    check(plan.get("schema_version") == 1, "Unsupported plan schema")
    check(suite.get("schema_version") == 1, "Unsupported suite schema")
    check(plan.get("suite_id") == suite.get("suite_id"), "Suite ID mismatch")
    check(suite.get("plan_sha256") == digest(plan_path), "Plan hash mismatch")
    check(
        project_path(plan["audit_script"]) == Path(__file__).resolve(),
        "Plan does not designate this independent audit implementation",
    )
    script_hash = digest(Path(__file__))
    check(suite.get("audit_script_sha256") == script_hash, "Audit script hash mismatch")
    for key, path in (("suite_manifest", suite_path),):
        if key in plan:
            check(project_path(plan[key]) == path, f"Plan {key} path mismatch")

    planned = {row["run_id"]: row for row in plan["runs"]}
    frozen = {row["run_id"]: row for row in suite["runs"]}
    check(len(planned) == len(plan["runs"]), "Duplicate planned run ID")
    check(len(frozen) == len(suite["runs"]), "Duplicate frozen run ID")
    check(bool(planned), "Empty matrix")
    check(set(planned) == set(frozen), "Frozen run set differs from final matrix")
    if failures:
        return {
            "status": "blocked",
            "failures": failures,
            "runs": [],
            "no_sealed_labels_read": True,
        }

    file_cache: dict[Path, str] = {}

    def cached_digest(path: Path) -> str:
        if path not in file_cache:
            file_cache[path] = digest(path)
        return file_cache[path]

    for identifier, entry in planned.items():
        before = len(failures)
        try:
            config_path = project_path(entry["config"])
            config = read_json(config_path)
            item = frozen[identifier]
            identity = item["identity"]
            output = project_path(config["output_dir"])
            dataset = project_path(config["dataset"])
            original_manifest = read_json(output / "data-manifest.json")
            manifest = read_json(dataset / "manifest.json")
            result = read_json(output / "result.json")
            data_identity = identity["data_identity"]
            prefix = identifier + ": "
            check(config["run_id"] == identifier, prefix + "Config run ID mismatch")
            check(config["seed"] == entry["seed"], prefix + "Seed mismatch")
            config_hash = cached_digest(config_path)
            check(
                config_hash == entry["config_sha256"] == item["config_sha256"],
                prefix + "Configuration file changed",
            )
            check(
                config == identity["config"] == read_json(output / "config.json"),
                prefix + "Saved/config/identity mismatch",
            )
            check(
                cached_digest(output / "result.json") == identity["result_sha256"],
                prefix + "Development result changed",
            )
            check(result["test_evaluated"] is False, prefix + "Training used test")
            check(
                str(result.get("status", "")).startswith("completed"),
                prefix + "Training/development run is not completed",
            )
            check(
                cached_digest(output / "data-manifest.json")
                == identity["manifest_sha256"],
                prefix + "Original manifest changed",
            )
            check(
                original_manifest["dataset_id"] == manifest["dataset_id"]
                and original_manifest["revision"] == manifest["revision"],
                prefix + "Source identity changed",
            )
            expected_train_files = manifest["output_sha256"]
            check(
                expected_train_files
                == original_manifest["output_sha256"]
                == result["data_sha256"]
                == data_identity["train_files_sha256"],
                prefix + "Train/dev/corpus identities differ",
            )
            if "data_sha256" in plan:
                check(
                    expected_train_files == plan["data_sha256"],
                    prefix + "Data differs from final plan",
                )
            check(
                project_path(data_identity["dataset_directory"]) == dataset,
                prefix + "Dataset directory mismatch",
            )
            check(
                data_identity["dataset_id"] == manifest["dataset_id"]
                and data_identity["revision"] == manifest["revision"],
                prefix + "Dataset source identity mismatch",
            )
            sealed_name = data_identity["sealed_file"]
            check(
                sealed_name == "queries-test.sealed.jsonl",
                prefix + "Unexpected sealed file",
            )
            sealed_hash = manifest["additional_sha256"][sealed_name]
            check(
                sealed_hash
                == original_manifest["additional_sha256"][sealed_name]
                == data_identity["sealed_sha256"],
                prefix + "Sealed metadata identity changed",
            )
            if "sealed_sha256" in plan:
                check(
                    sealed_hash == plan["sealed_sha256"],
                    prefix + "Sealed metadata differs from final plan",
                )
            for filename, expected_hash in expected_train_files.items():
                check(
                    filename in {"queries.jsonl", "corpus.jsonl"},
                    prefix + "Unexpected training input file",
                )
                if filename not in {"queries.jsonl", "corpus.jsonl"}:
                    continue
                check(
                    cached_digest(dataset / filename) == expected_hash,
                    prefix + "Data bytes changed: " + filename,
                )
            checkpoint = identity["checkpoint_sha256"]
            check(
                checkpoint is None
                if config["architecture"] == "bm25-word"
                else cached_digest(output / "best-model.pt") == checkpoint,
                prefix + "Selected checkpoint changed",
            )
            if config["architecture"] == "bm25-word":
                expected_inputs: set[Path] = set()
            elif config["architecture"] == "scratch-llama":
                expected_inputs = {
                    output
                    / (
                        "tokenizer.json"
                        if config.get("tokenizer_type") == "train-only-byte-bpe"
                        else "vocabulary.json"
                    )
                }
            elif config["architecture"] == "bge":
                encoder_path = project_path(config["local_backbone"])
                expected_inputs = {
                    encoder_path / name
                    for name in (
                        "tokenizer.json",
                        "tokenizer_config.json",
                        "special_tokens_map.json",
                        "vocab.txt",
                        "config.json",
                    )
                }
            else:
                raise ValueError("Unreviewed architecture input contract")
            frozen_inputs = {
                project_path(path): value
                for path, value in identity["input_encoder_files_sha256"].items()
            }
            check(
                set(frozen_inputs) == expected_inputs, prefix + "Encoder coverage gap"
            )
            for path, expected_hash in frozen_inputs.items():
                check(
                    cached_digest(path) == expected_hash,
                    prefix + "Encoder file changed: " + path.name,
                )
            if config.get("tokenizer_type") == "train-only-byte-bpe":
                shared = plan.get("shared_scratch_tokenizer_sha256")
                if shared:
                    check(
                        cached_digest(output / "tokenizer.json") == shared,
                        prefix + "Scratch tokenizer varies across planned seeds",
                    )
            implementations = identity["implementation_sha256"]
            check(
                REQUIRED_IMPLEMENTATIONS <= set(implementations),
                prefix + "Required implementation identity missing",
            )
            for name, expected_hash in implementations.items():
                check(
                    cached_digest(ROOT / "ml/faq_ml" / name) == expected_hash,
                    prefix + "Implementation changed: " + name,
                )
            check(
                not (output / "sealed-test-result.json").exists()
                and not (output / "sealed-test-predictions.json").exists(),
                prefix + "Cannot issue initial approval after test output exists",
            )
        except (KeyError, OSError, ValueError) as error:
            failures.append(f"{identifier}: {type(error).__name__}: {error}")
        run_checks.append({"run_id": identifier, "passed": len(failures) == before})
    return {
        "status": "passed" if not failures else "blocked",
        "suite_id": plan["suite_id"],
        "plan_sha256": digest(plan_path),
        "suite_sha256": digest(suite_path),
        "audit_script_sha256": script_hash,
        "audited_run_ids": sorted(planned),
        "runs": run_checks,
        "failures": failures,
        "no_sealed_labels_read": True,
        "sealed_file_opened": False,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--plan", type=Path, required=True)
    parser.add_argument("--suite", type=Path, required=True)
    parser.add_argument("--receipt", type=Path)
    parser.add_argument("--approve", action="store_true")
    args = parser.parse_args()
    report = audit_suite(args.plan, args.suite)
    if report["status"] != "passed":
        print(json.dumps(report, ensure_ascii=False, indent=2))
        raise SystemExit(1)
    if args.approve:
        if args.receipt is None:
            raise ValueError("Approval requires an explicit receipt destination")
        plan = read_json(project_path(args.plan))
        receipt_path = project_path(args.receipt)
        if (
            "review_receipt" in plan
            and project_path(plan["review_receipt"]) != receipt_path
        ):
            raise ValueError("Receipt path differs from final plan")
        receipt = {
            **report,
            "schema_version": 1,
            "decision": "approved-for-heldout",
            "reviewer": "experiment_review",
            "independent_review": True,
            "created_at": datetime.now(timezone.utc).isoformat(),
        }
        receipt_path.parent.mkdir(parents=True, exist_ok=True)
        with receipt_path.open("x", encoding="utf-8") as stream:
            json.dump(receipt, stream, ensure_ascii=False, indent=2)
            stream.write("\n")
        report["receipt"] = receipt_path.relative_to(ROOT).as_posix()
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
