"""Aggregate completed development probes only; missing measurements stay null."""

from __future__ import annotations

import json
from pathlib import Path


def main() -> None:
    runs = []
    hashes = None
    dataset = None
    for path in sorted(Path("experiments/runs").glob("*/result.json")):
        result = json.loads(path.read_text(encoding="utf-8"))
        if result.get("status") != "completed-probe":
            continue
        current = result["data_sha256"]
        if hashes is not None and hashes != current:
            raise ValueError("Cannot compare runs with different data bytes")
        hashes = current
        metrics = result["selected_validation"]
        config_path = path.parent / "config.json"
        config = (
            json.loads(config_path.read_text(encoding="utf-8"))
            if config_path.exists()
            else {}
        )
        runs.append(
            {
                "modelId": result["run_id"],
                "label": "随机初始化 · 现代 Transformer（训练退化回退）"
                if result.get("selected_checkpoint_kind") == "random-initialization"
                else config.get("label", "字符 BM25 参考（不同于线上 Lucene 分词）"),
                "recallAt1": metrics["recall@1"],
                "recallAt5": metrics["recall@5"],
                "mrrAt10": metrics["mrr@10"],
                "ndcgAt10": metrics["ndcg@10"],
                "meanQueryLatencyMs": None,
                "device": result.get("hardware", {}).get("device", "cpu"),
                "parameters": result.get("parameters"),
                "trainingSeconds": sum(
                    epoch["training_seconds"] for epoch in result["history"]
                )
                if result.get("history")
                else None,
                "peakGpuAllocatedMiB": result.get("peak_gpu_allocated_mib"),
                "selectedEpoch": result.get(
                    "selected_epoch",
                    max(
                        (
                            epoch["epoch"]
                            for epoch in result.get("history", [])
                            if epoch["selected"]
                        ),
                        default=0,
                    ),
                ),
                "selectedCheckpointKind": result.get(
                    "selected_checkpoint_kind", "statistical-reference"
                ),
                "initialValidation": result.get("initial_validation"),
                "lastTrainedValidation": result["history"][-1]["validation"]
                if result.get("history")
                else None,
                "role": "diagnostic"
                if result.get("selected_checkpoint_kind")
                in {"random-initialization", "trained-last"}
                else "main",
                "testEvaluated": False,
            }
        )
        dataset = {
            "name": "WebFAQ 中文公开 FAQ 探针",
            "split": "development",
            "queryCount": result["validation_examples"],
            "corpusCount": result["corpus_documents"],
            "hash": current,
        }
    output = {
        "status": "probe-complete" if len(runs) >= 4 else "probe-partial",
        "stage": "general-faq-probe",
        "dataset": dataset,
        "runs": runs,
        "notice": "仅开发集探针，非电商最终测试；所有方法在相同3000条答案库排序，在线12条演示FAQ的索引内容不同。分数未经校准。未单独测量的延迟留空。",
    }
    target = Path("experiments/benchmarks/latest.json")
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(
        json.dumps(output, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(json.dumps({"status": output["status"], "runs": len(runs)}))


if __name__ == "__main__":
    main()
