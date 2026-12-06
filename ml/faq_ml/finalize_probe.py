"""Preserve honest initialization/last-trained diagnostics and model registry labels."""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import torch


def save(path: Path, value: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )


def main() -> None:
    torch.set_num_threads(4)
    root = Path("artifacts/scratch-modern-webfaq-probe-s42")
    target = Path("artifacts/scratch-modern-trained-last-s42")
    result = json.loads((root / "result.json").read_text(encoding="utf-8"))
    config = json.loads((root / "config.json").read_text(encoding="utf-8"))
    config.update(
        run_id=target.name,
        output_dir=target.as_posix(),
        label="从零训练 · 现代 Transformer 3轮后（退化探针）",
    )
    target.mkdir(parents=True, exist_ok=True)
    checkpoint = torch.load(
        root / "last-checkpoint.pt", map_location="cpu", weights_only=True
    )
    torch.save(checkpoint["model"], target / "best-model.pt")
    save(target / "config.json", config)
    for name in ["vocabulary.json", "input-audit.json", "data-manifest.json"]:
        shutil.copyfile(root / name, target / name)
    shutil.copyfile(root / "validation-epoch-3.json", target / "predictions.json")
    result.update(
        run_id=target.name,
        selected_validation=result["history"][-1]["validation"],
        selection="Last actually trained epoch; exported as failure diagnostic, not validation-selected best",
        selected_epoch=3,
        selected_checkpoint_kind="trained-last",
        origin_run_id=root.name,
    )
    save(target / "result.json", result)
    save(Path("experiments/runs") / target.name / "result.json", result)
    save(Path("experiments/runs") / target.name / "config.json", config)
    registry_path = Path("experiments/model-registry.json")
    registry = json.loads(registry_path.read_text(encoding="utf-8"))
    registry["items"] = [
        entry for entry in registry["items"] if entry["id"] != target.name
    ]
    registry["items"].append(
        {
            "id": target.name,
            "label": config["label"],
            "status": "offline-probe-ready",
            "modelVersion": target.name,
            "stage": "general-faq-probe",
            "calibrated": False,
            "artifact_dir": target.as_posix(),
            "config_path": (target / "config.json").as_posix(),
            "selected_epoch": 3,
            "selected_checkpoint_kind": "trained-last",
        }
    )
    for entry in registry["items"]:
        artifact = Path(entry["artifact_dir"])
        result_path = artifact / "result.json"
        report = json.loads(result_path.read_text(encoding="utf-8"))
        selected_epoch = report.get("selected_epoch", entry["selected_epoch"])
        kind = (
            "trained-last"
            if selected_epoch == 3 and entry["id"] == target.name
            else "trained"
            if selected_epoch
            else "pretrained-frozen"
            if report["training_mode"] == "frozen"
            else "random-initialization"
            if entry["id"].startswith("scratch")
            else "pretrained-initialization-retained"
        )
        report.update(
            selected_epoch=selected_epoch,
            selected_checkpoint_kind=kind,
            elapsed_seconds_scope="Current execution segment including evaluation and checkpoint IO; sum history.training_seconds for actual training",
            deterministic_algorithms="seeded + warn_only; CUDA attention can remain nondeterministic",
            index_schema="offline-answer-only-v1",
        )
        entry["selected_checkpoint_kind"] = kind
        entry["index_schema"] = "online-demo-question-alias-v1"
        if kind == "random-initialization":
            entry["label"] = "随机初始化 · 现代 Transformer（训练未改善，回退）"
        save(result_path, report)
        save(Path("experiments/runs") / entry["id"] / "result.json", report)
    save(registry_path, registry)
    print(
        json.dumps(
            {
                "models": len(registry["items"]),
                "exported_trained_diagnostic": target.name,
            }
        )
    )


if __name__ == "__main__":
    main()
