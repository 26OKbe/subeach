"""Copy reviewable small experiment artifacts, retaining weights and raw data outside Git."""

from __future__ import annotations

import argparse
import json
import shutil
from pathlib import Path

from .retrieval_data import digest
from .training_state import atomic_json


def archive_plan(plan_path: Path, destination: Path) -> None:
    plan = json.loads(plan_path.read_text(encoding="utf-8"))
    archived = []
    for row in plan["runs"]:
        config_path = Path(row["config"])
        if digest(config_path) != row["config_sha256"]:
            raise ValueError(
                f"Configuration differs from recorded plan: {row['run_id']}"
            )
        config = json.loads(config_path.read_text(encoding="utf-8"))
        source = Path(config["output_dir"])
        if config["run_id"] != row["run_id"] or not (source / "result.json").exists():
            raise ValueError(f"Missing completed experiment: {row['run_id']}")
        target = destination / row["run_id"]
        target.mkdir(parents=True, exist_ok=True)
        candidates = [
            source / name
            for name in [
                "config.json",
                "result.json",
                "data-manifest.json",
                "training-audit.json",
                "history.json",
                "predictions.json",
                "initial-validation.json",
                "initial-predictions.json",
                "sealed-test-result.json",
                "sealed-test-predictions.json",
                "evaluation-freeze.json",
                "tokenizer.json",
                "tokenizer-training.json",
                "training-implementation-sha.json",
                "run-state.json",
                "run-events.jsonl",
            ]
        ]
        candidates.extend(sorted(source.glob("validation-epoch-*.json")))
        candidates.extend(sorted((source / "training-source").glob("*.py")))
        files = {}
        for path in candidates:
            if not path.is_file():
                continue
            relative = path.relative_to(source)
            output = target / relative
            sha = digest(path)
            if output.exists() and digest(output) != sha:
                raise ValueError(f"Existing archive differs; preserve it: {output}")
            if not output.exists():
                output.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(path, output)
            target_sha = digest(output)
            if target_sha != sha:
                raise ValueError(f"Archive copy checksum mismatch: {output}")
            files[relative.as_posix()] = {
                "source_sha256": sha,
                "target_sha256": target_sha,
            }
        archived.append(
            {
                "run_id": row["run_id"],
                "source_directory": source.as_posix(),
                "target_directory": target.as_posix(),
                "files": files,
            }
        )
    atomic_json(
        destination / "esci-v3-archive-manifest.json",
        {
            "plan": plan_path.as_posix(),
            "plan_sha256": digest(plan_path),
            "scope": "Small completed-run records and predictions; no model weights, optimizer state, raw product corpus or held-out source questions",
            "runs": archived,
        },
    )
    print(json.dumps({"archived_runs": len(archived), "directory": str(destination)}))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--plan",
        type=Path,
        default=Path("experiments/stage2/esci-evaluation-plan-v3.json"),
    )
    parser.add_argument(
        "--destination", type=Path, default=Path("experiments/stage2/runs")
    )
    args = parser.parse_args()
    archive_plan(args.plan, args.destination)


if __name__ == "__main__":
    main()
