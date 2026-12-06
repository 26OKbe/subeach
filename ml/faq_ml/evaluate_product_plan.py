"""Execute the fixed product research matrix once, recording timing and preserving failures.

This is a batch convenience command. Per-run automatic integrity checks remain the
evaluation protection; neither this command nor the single-run CLI requires approval receipts.
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .product_ranking import validate_selected_run
from .retrieval_data import digest
from .training_state import atomic_json


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def execute_plan(plan_path: Path, output_path: Path) -> None:
    if output_path.exists():
        raise FileExistsError(
            "Execution record already exists; retain it rather than repeating this batch"
        )
    plan = json.loads(plan_path.read_text(encoding="utf-8"))
    if plan.get("status") != "final" or plan.get("pending_decisions"):
        raise ValueError("This batch command expects the already fixed research plan")
    runs = plan["runs"]
    ids = [row["run_id"] for row in runs]
    if (
        not runs
        or len(ids) != len(set(ids))
        or any(not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,120}", run_id) for run_id in ids)
    ):
        raise ValueError("Research plan contains missing, duplicate or invalid run IDs")
    record: dict[str, Any] = {
        "status": "preflight",
        "plan": plan_path.as_posix(),
        "plan_sha256": digest(plan_path),
        "suite_id": plan.get("suite_id"),
        "dispatcher_sha256": digest(Path(__file__)),
        "created_at_utc": utc_now(),
        "official_test_used": False,
        "timing_definition": "Actual subprocess launch/exit times, not a claim of exact file-open timestamp or online query latency",
        "policy": "Keep every declared run and every outcome; stop on any mismatch or failure; never delete partial held-out outputs or auto-retry",
        "runs": [],
    }
    atomic_json(output_path, record)
    try:
        # Preflight only development artifacts and checksums; no held-out question file is opened.
        for row in runs:
            config_path = Path(row["config"])
            if digest(config_path) != row["config_sha256"]:
                raise ValueError(
                    f"Configuration changed from fixed plan: {row['run_id']}"
                )
            config = json.loads(config_path.read_text(encoding="utf-8"))
            if config["run_id"] != row["run_id"]:
                raise ValueError("Run/config identity differs")
            provenance = validate_selected_run(config)
            record["runs"].append(
                {
                    "run_id": row["run_id"],
                    "config": config_path.as_posix(),
                    "config_sha256": row["config_sha256"],
                    "output_dir": config["output_dir"],
                    "status": "preflight-complete",
                    "selection_provenance": provenance,
                }
            )
        record["status"] = "running"
        record["batch_started_at_utc"] = utc_now()
        atomic_json(output_path, record)
        for row in record["runs"]:
            output = Path(row["output_dir"])
            log = Path("work") / f"{row['run_id']}-v3-heldout.log"
            log.parent.mkdir(parents=True, exist_ok=True)
            if log.exists():
                raise FileExistsError(
                    f"Existing evaluation log retained; refusing overwrite: {log}"
                )
            row.update(
                status="running", process_started_at_utc=utc_now(), log=log.as_posix()
            )
            atomic_json(output_path, record)
            started = time.perf_counter()
            with log.open("x", encoding="utf-8") as stream:
                process = subprocess.run(
                    [
                        sys.executable,
                        "-m",
                        "ml.faq_ml.product_ranking",
                        "--config",
                        row["config"],
                        "--evaluate-sealed",
                    ],
                    stdout=stream,
                    stderr=subprocess.STDOUT,
                    check=False,
                )
            row.update(
                process_finished_at_utc=utc_now(),
                elapsed_seconds=time.perf_counter() - started,
                return_code=process.returncode,
            )
            if process.returncode:
                row["status"] = "failed"
                raise RuntimeError(
                    f"Held-out evaluation failed; outputs/log retained: {row['run_id']}"
                )
            result_path = output / "sealed-test-result.json"
            predictions_path = output / "sealed-test-predictions.json"
            result = json.loads(result_path.read_text(encoding="utf-8"))
            if not result.get("test_evaluated") or result["run_id"] != row["run_id"]:
                raise ValueError(
                    "Evaluation process did not produce the expected held-out result"
                )
            row.update(
                status="completed",
                result_sha256=digest(result_path),
                predictions_sha256=digest(predictions_path),
            )
            atomic_json(output_path, record)
            print(
                json.dumps({"event": "heldout-completed", "run_id": row["run_id"]}),
                flush=True,
            )
        record["status"] = "completed"
        record["completed_at_utc"] = utc_now()
        atomic_json(output_path, record)
    except BaseException as error:
        record.update(
            status="failed",
            stopped_at_utc=utc_now(),
            error_type=type(error).__name__,
            error_summary=str(error)[:1000],
        )
        atomic_json(output_path, record)
        raise


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--plan",
        type=Path,
        default=Path("experiments/stage2/esci-evaluation-plan-v3.json"),
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=Path("experiments/stage2/esci-v3-test-execution.json"),
    )
    args = parser.parse_args()
    execute_plan(args.plan, args.output)


if __name__ == "__main__":
    main()
