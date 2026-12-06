"""Unreleased historical suite-gate prototype, superseded by lightweight per-run checks.

This module is intentionally not imported by the training/evaluation entrypoint.
Suite matrices and independent reviews are research evidence, not mandatory approvals.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any, Callable

REQUIRED_IMPLEMENTATIONS = {
    "product_ranking.py",
    "retrieval_models.py",
    "retrieval_data.py",
    "train_retrieval.py",
    "evaluation_gate.py",
    "training_state.py",
}
IdentityProvider = Callable[[dict[str, Any]], dict[str, Any]]


def file_sha256(path: Path) -> str:
    hasher = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            hasher.update(chunk)
    return hasher.hexdigest()


def read_object(path: Path) -> dict[str, Any]:
    value = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise ValueError(f"Expected a JSON object: {path}")
    return value


def indexed_runs(rows: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    result = {row["run_id"]: row for row in rows}
    if not result or len(result) != len(rows):
        raise ValueError("Evaluation matrix must contain distinct, nonempty run IDs")
    return result


def validate_final_plan(plan: dict[str, Any]) -> dict[str, dict[str, Any]]:
    if plan.get("status") != "final" or plan.get("pending_decisions", ["missing"]):
        raise ValueError(
            "Held-out evaluation requires a final plan without pending decisions"
        )
    if not isinstance(plan.get("suite_id"), str) or not plan["suite_id"]:
        raise ValueError(
            "A new suite_id is required; legacy per-run freezes cannot authorize evaluation"
        )
    return indexed_runs(plan["runs"])


def validate_evaluation_gate(
    requested_config: dict[str, Any],
    plan_path: Path | None,
    suite_path: Path | None,
    receipt_path: Path | None,
    identity_provider: IdentityProvider,
) -> dict[str, str]:
    """Read only development artifacts/metadata; never open held-out records here."""
    if plan_path is None or suite_path is None or receipt_path is None:
        raise ValueError(
            "Held-out evaluation requires --evaluation-plan, --suite and --review-receipt"
        )
    requested_output = Path(requested_config["output_dir"])
    if (requested_output / "sealed-test-result.json").exists() or (
        requested_output / "sealed-test-predictions.json"
    ).exists():
        raise ValueError("Held-out output already exists; it must not be overwritten")
    plan, suite, receipt = (
        read_object(path) for path in [plan_path, suite_path, receipt_path]
    )
    planned = validate_final_plan(plan)
    frozen = indexed_runs(suite["runs"])
    if set(planned) != set(frozen):
        raise ValueError(
            "Frozen suite differs from the complete preregistered run matrix"
        )
    if requested_config["run_id"] not in planned:
        raise ValueError("Requested run is not a member of the final evaluation matrix")
    plan_hash, suite_hash, receipt_hash = (
        file_sha256(path) for path in [plan_path, suite_path, receipt_path]
    )
    audit_hash = file_sha256(Path(plan["audit_script"]))
    if (
        suite.get("status") != "frozen"
        or suite.get("suite_id") != plan["suite_id"]
        or suite.get("plan_sha256") != plan_hash
        or suite.get("audit_script_sha256") != audit_hash
    ):
        raise ValueError("Suite identity, final plan, or audit implementation changed")
    expected_receipt = {
        "decision": "approved-for-heldout",
        "suite_id": plan["suite_id"],
        "plan_sha256": plan_hash,
        "suite_sha256": suite_hash,
        "audit_script_sha256": audit_hash,
        "reviewer": "experiment_review",
        "independent_review": True,
        "no_sealed_labels_read": True,
    }
    if any(receipt.get(key) != value for key, value in expected_receipt.items()):
        raise ValueError(
            "Independent review receipt does not approve this exact plan and suite"
        )
    reviewed_ids = receipt.get("audited_run_ids", [])
    if len(reviewed_ids) != len(planned) or set(reviewed_ids) != set(planned):
        raise ValueError(
            "Independent review did not cover every matrix member exactly once"
        )
    provenance = {
        "suite_id": plan["suite_id"],
        "plan_sha256": plan_hash,
        "suite_sha256": suite_hash,
        "review_receipt_sha256": receipt_hash,
    }
    checked_data = set()
    for run_id, item in planned.items():
        config_path = Path(item["config"])
        config = read_object(config_path)
        if (
            config["run_id"] != run_id
            or file_sha256(config_path) != item["config_sha256"]
            or frozen[run_id].get("config_sha256") != item["config_sha256"]
        ):
            raise ValueError(f"Configuration identity changed: {run_id}")
        if run_id == requested_config["run_id"] and config != requested_config:
            raise ValueError(
                "Requested configuration differs from its preregistered configuration"
            )
        identity = identity_provider(config)
        if identity != frozen[run_id]["identity"]:
            raise ValueError(f"A matrix member changed after freeze: {run_id}")
        if set(identity["implementation_sha256"]) != REQUIRED_IMPLEMENTATIONS:
            raise ValueError("Incomplete implementation identity in suite")
        output = Path(config["output_dir"])
        result = read_object(output / "result.json")
        if not result.get("status", "").startswith("completed") or result.get(
            "test_evaluated"
        ):
            raise ValueError(f"Missing completed development result: {run_id}")
        state_path = output / "run-state.json"
        if state_path.exists() and read_object(state_path).get("status") != "completed":
            raise ValueError(f"Training state is not completed: {run_id}")
        data = identity["data_identity"]
        data_key = json.dumps(data, sort_keys=True)
        if data_key not in checked_data:
            for name, expected in data["train_files_sha256"].items():
                # The held-out file must not be opened even for checksums before approval.
                if name == data["sealed_file"] or "sealed" in name:
                    raise ValueError(
                        "Training-file identity unexpectedly includes held-out records"
                    )
                if file_sha256(Path(data["dataset_directory"]) / name) != expected:
                    raise ValueError(f"Actual training/corpus bytes changed: {name}")
            checked_data.add(data_key)
        previous_test = output / "sealed-test-result.json"
        if (
            previous_test.exists()
            and read_object(previous_test).get("evaluation_provenance") != provenance
        ):
            raise ValueError(
                "Prior held-out result does not belong to this exact approved suite"
            )
    return provenance
