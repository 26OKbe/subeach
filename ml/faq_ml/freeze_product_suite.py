"""Freeze all five preregistered product runs without opening held-out query records."""

from pathlib import Path

from .product_ranking import freeze, frozen_identity
from .retrieval_data import digest
from .summarize_stage2 import read, write_json


def main():
    plan_path = Path("experiments/stage2/esci-evaluation-plan-v2.json")
    plan = read(plan_path)
    configurations = []
    for item in plan["runs"]:
        path = Path(item["config"])
        if digest(path) != item["config_sha256"]:
            raise ValueError(
                f"Configuration changed after pre-test plan: {item['run_id']}"
            )
        config = read(path)
        identity = frozen_identity(config)
        configurations.append((config, identity))
    entries = []
    for config, identity in configurations:
        output = Path(config["output_dir"])
        destination = output / "evaluation-freeze.json"
        if destination.exists():
            if read(destination) != identity:
                raise ValueError("Existing evaluation freeze differs")
        else:
            freeze(config)
        result = read(output / "result.json")
        entries.append(
            {
                "run_id": config["run_id"],
                "freeze_path": destination.as_posix(),
                "freeze_sha256": digest(destination),
                "checkpoint_sha256": identity["checkpoint_sha256"],
                "selected_epoch": result["selected_epoch"],
                "parameters": result["parameters"],
            }
        )
    write_json(
        Path("experiments/stage2/esci-freeze-manifest.json"),
        {
            "status": "all-five-frozen-awaiting-independent-audit",
            "pre_test_plan": plan_path.as_posix(),
            "pre_test_plan_sha256": digest(plan_path),
            "heldout_labels_opened_by_this_command": False,
            "runs": entries,
        },
    )
    print(
        "All five configurations/checkpoints frozen; independent audit precedes held-out evaluation"
    )


if __name__ == "__main__":
    main()
