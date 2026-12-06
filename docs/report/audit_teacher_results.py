"""Recompute completed train-only teacher probe statistics without running models."""

from __future__ import annotations

import hashlib
import json
import math
import random
import statistics
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def read(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def digest(path: Path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main():
    dataset = ROOT / "data/processed/esci-us-products-v1"
    with (dataset / "queries.jsonl").open(encoding="utf-8") as source:
        train = [
            row for line in source if (row := json.loads(line))["split"] == "train"
        ]
    reports, prediction_sets = [], []
    full_ei_pairs = sum(
        c["label"] in ("E", "I") for q in train for c in q["candidates"]
    )
    for directory in ("qwen3-esci-v1", "qwen3-esci-batch8"):
        path = ROOT / "experiments/teacher-probes" / directory
        cfg, result, sample = [
            read(path / name) for name in ("config.json", "result.json", "sample.json")
        ]
        selected = random.Random(cfg["sampling_seed"]).sample(
            sorted(train, key=lambda q: q["id"]), cfg["sample_train_queries"]
        )
        expected = [
            (q["id"], c["document_id"], c["label"])
            for q in selected
            for c in q["candidates"]
        ]
        with (path / "predictions.jsonl").open(encoding="utf-8") as source:
            predictions = [json.loads(line) for line in source]
        actual = [(p["query_id"], p["document_id"], p["label"]) for p in predictions]
        grouped = defaultdict(lambda: defaultdict(list))
        by_pair = {}
        for row in predictions:
            score = row["yes_minus_no_logit"]
            grouped[row["query_id"]][row["label"]].append(score)
            by_pair[(row["query_id"], row["document_id"])] = score
        pairwise = []
        for groups in grouped.values():
            if groups["E"] and groups["I"]:
                pairwise.append(
                    sum(
                        float(e > i) + 0.5 * float(e == i)
                        for e in groups["E"]
                        for i in groups["I"]
                    )
                    / (len(groups["E"]) * len(groups["I"]))
                )
        consistency = statistics.mean(pairwise)
        throughput = len(predictions) / result["scoring_seconds"]
        checks = {
            "complete_status": result["status"] == "completed-train-only-feasibility"
            and result["all_pairs_completed"]
            and not result["partial_results_if_budget_or_failure"],
            "reproduced_train_sample": sample["query_ids"]
            == [q["id"] for q in selected],
            "same_pairs_and_labels_in_order": actual == expected,
            "unique_pairs": len(by_pair) == len(predictions),
            "all_finite": all(math.isfinite(value) for value in by_pair.values()),
            "prediction_hash": digest(path / "predictions.jsonl")
            == result["predictions_sha256"],
            "pairwise_recomputed": math.isclose(
                consistency, result["mean_query_pairwise_E_over_I"], abs_tol=1e-12
            ),
            "eligible_queries_recomputed": len(pairwise)
            == result["pairwise_eligible_queries"],
            "throughput_arithmetic": math.isclose(
                throughput, result["scored_pairs_per_second"], abs_tol=1e-12
            ),
            "within_declared_wall_budget": result["gpu_slot_wall_seconds"]
            <= cfg["gpu_slot_wall_limit_seconds"],
            "declared_no_test_access": result["test_accessed"] is False,
        }
        reports.append(
            {
                "run_id": cfg["run_id"],
                "checks": checks,
                "passed": all(checks.values()),
                "batch_size": cfg["batch_size"],
                "judged_pairs": len(predictions),
                "eligible_queries": len(pairwise),
                "mean_query_pairwise_E_over_I": consistency,
                "pairs_per_second": throughput,
                "gpu_slot_wall_seconds": result["gpu_slot_wall_seconds"],
                "peak_gpu_allocated_mib": result["peak_gpu_allocated_mib"],
                "approximate_full_train_EI_scoring_minutes": full_ei_pairs
                / throughput
                / 60,
                "result_sha256": digest(path / "result.json"),
                "config_sha256": digest(path / "config.json"),
            }
        )
        prediction_sets.append(by_pair)
    shared = set(prediction_sets[0]) & set(prediction_sets[1])
    differences = [
        abs(prediction_sets[0][key] - prediction_sets[1][key]) for key in shared
    ]
    result = {
        "scope": "Independent arithmetic/source audit of train-only resource probes; not heldout benchmark or student distillation",
        "probes": reports,
        "passed": all(row["passed"] for row in reports),
        "train_EI_pairs": full_ei_pairs,
        "combined_gpu_slot_wall_seconds": sum(
            row["gpu_slot_wall_seconds"] for row in reports
        ),
        "batch_score_consistency": {
            "same_pair_set": set(prediction_sets[0]) == set(prediction_sets[1]),
            "mean_absolute_logit_difference": statistics.mean(differences),
            "max_absolute_logit_difference": max(differences),
            "note": "FP16 batching can change numeric scores; no claim of bitwise equivalence. Neither probe is selected as a confirmatory model.",
        },
        "resource_caveat": "Full-train duration is extrapolated, not measured. It excludes student training and assumes the same length, prompt, hardware and batch behavior. Pairwise E/I consistency is computed on sampled train queries, not accuracy or generalization.",
    }
    (ROOT / "work/review").mkdir(parents=True, exist_ok=True)
    (ROOT / "work/review/teacher-probe-output-audit.json").write_text(
        json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(json.dumps(result, ensure_ascii=False, indent=2))
    if not result["passed"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
