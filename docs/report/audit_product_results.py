"""Independent v3 ranking audit and post-evaluation query bootstrap.

Default is development-only. --heldout analyses already-produced outputs after
all declared evaluations exist; it never runs a model, selects a checkpoint, or
authorizes evaluation. Sealed content is not opened by the development path.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import statistics
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
GAINS = {"E": 1.0, "S": 0.1, "C": 0.01, "I": 0.0}
METRICS = (
    "ndcg@10",
    "ndcg_full",
    "exact_hit@1",
    "exact_recall@1",
    "exact_recall@5",
    "exact_mrr@10",
)


def read(path: Path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def digest(path: Path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def average(values):
    return statistics.mean(values) if values else None


def equal(left, right):
    return (
        left is right
        if left is None or right is None
        else math.isclose(left, right, rel_tol=0, abs_tol=1e-12)
    )


def recompute(predictions, queries):
    by_id = {row["query_id"]: row for row in predictions}
    if len(by_id) != len(predictions) or set(by_id) != set(queries):
        raise ValueError("Queries must each appear exactly once")
    values = {key: [] for key in METRICS}
    per_query = []
    for query_id in sorted(queries):
        labels = {
            item["document_id"]: item["label"]
            for item in queries[query_id]["candidates"]
        }
        pred = by_id[query_id]
        ranked = pred["top_results"]
        ids = [item["document_id"] for item in ranked]
        if (
            len(ids) != len(set(ids))
            or set(ids) != set(labels)
            or pred["relevance_labels"] != labels
        ):
            raise ValueError("Full candidate identities or labels differ")
        if any(not math.isfinite(item["score"]) for item in ranked):
            raise ValueError("Nonfinite ranking score")
        if ranked != sorted(
            ranked, key=lambda item: (-item["score"], item["document_id"])
        ):
            raise ValueError("Ranking differs from declared score/doc-ID tie ordering")
        gains = [GAINS[labels[key]] for key in ids]
        ideal = sorted(gains, reverse=True)

        def dcg(numbers):
            return sum(
                value / math.log2(index + 2) for index, value in enumerate(numbers)
            )

        for cutoff, metric in ((10, "ndcg@10"), (len(ids), "ndcg_full")):
            denominator = dcg(ideal[:cutoff])
            values[metric].append(
                dcg(gains[:cutoff]) / denominator if denominator else 0.0
            )
        per_query.append(values["ndcg@10"][-1])
        positives = {key for key, label in labels.items() if label == "E"}
        if positives:
            values["exact_hit@1"].append(float(ids[0] in positives))
            values["exact_recall@1"].append(
                len(set(ids[:1]) & positives) / len(positives)
            )
            values["exact_recall@5"].append(
                len(set(ids[:5]) & positives) / len(positives)
            )
            values["exact_mrr@10"].append(
                next(
                    (
                        1 / (index + 1)
                        for index, key in enumerate(ids[:10])
                        if key in positives
                    ),
                    0.0,
                )
            )
    eligible = len(values["exact_hit@1"])
    return {
        **{key: average(items) for key, items in values.items()},
        "query_count": len(queries),
        "eligible_exact_queries": eligible,
        "without_exact_queries": len(queries) - eligible,
    }, np.asarray(per_query)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--plan",
        type=Path,
        default=Path("experiments/stage2/esci-evaluation-plan-v3.json"),
    )
    parser.add_argument("--heldout", action="store_true")
    args = parser.parse_args()
    plan = read(ROOT / args.plan)
    identified, missing = [], []
    result_name = "sealed-test-result.json" if args.heldout else "result.json"
    prediction_name = (
        "sealed-test-predictions.json" if args.heldout else "predictions.json"
    )
    for specification in plan["runs"]:
        cfg_path = ROOT / specification["config"]
        cfg = read(cfg_path)
        if digest(cfg_path) != specification["config_sha256"]:
            raise ValueError("Declared config identity changed")
        directory = ROOT / cfg["output_dir"]
        if not all(
            (directory / name).exists() for name in (result_name, prediction_name)
        ):
            missing.append(specification["run_id"])
        else:
            identified.append((specification, cfg, directory))
    # Research analysis is for the finished matrix; this is not an evaluation gate.
    if args.heldout and missing:
        raise RuntimeError(
            "No sealed content opened: wait for saved heldout results of "
            + ", ".join(missing)
        )
    dataset_paths = {cfg["dataset"] for _, cfg, _ in identified}
    if len(dataset_paths) != 1:
        raise ValueError("Expected one completed dataset identity")
    dataset = ROOT / next(iter(dataset_paths))
    query_path = dataset / (
        "queries-test.sealed.jsonl" if args.heldout else "queries.jsonl"
    )
    expected_hash = (
        plan["sealed_sha256"] if args.heldout else plan["data_sha256"]["queries.jsonl"]
    )
    if digest(query_path) != expected_hash:
        raise ValueError("Query file differs from plan")
    with query_path.open(encoding="utf-8") as stream:
        queries = {
            row["id"]: row
            for line in stream
            if (row := json.loads(line))["split"]
            == ("test" if args.heldout else "validation")
        }
    audits, by_method, scores = [], {}, {}
    expected_seeds = {}
    for row in plan["runs"]:
        expected_seeds.setdefault(row["method"], []).append(row["seed"])
    for specification, cfg, directory in identified:
        result = read(directory / result_name)
        development = read(directory / "result.json")
        metrics, per_query = recompute(read(directory / prediction_name), queries)
        points = [
            (0, development.get("initial_validation", {}).get("ndcg@10", -1.0))
        ] + [
            (row["epoch"], row["validation"]["ndcg@10"])
            for row in development.get("history", [])
        ]
        expected_epoch = max(points, key=lambda item: item[1])[0]
        selected_epoch = development.get("selected_epoch", 0)
        saved = result["metrics" if args.heldout else "selected_validation"]
        checks = {
            "declared_run": result["run_id"]
            == specification["run_id"]
            == cfg["run_id"],
            "declared_seed": cfg["seed"] == specification["seed"],
            "same_data_identity": result["data_sha256"] == plan["data_sha256"],
            "expected_split": result["test_evaluated"] is args.heldout,
            "metrics_independently_match": all(
                equal(value, saved[key]) for key, value in metrics.items()
            ),
            "development_only_best_epoch": selected_epoch == expected_epoch,
            "all_declared_epochs_completed": len(development.get("history", []))
            == cfg["epochs"],
            "artifact_config_matches": read(directory / "config.json") == cfg,
        }
        if args.heldout:
            checks["heldout_identity"] = (
                result["heldout_sha256"] == plan["sealed_sha256"]
            )
            checks["not_official_test"] = result["official_test_used"] is False
        if cfg.get("tokenizer_source_sha256"):
            checks["shared_train_BPE"] = (
                digest(directory / "tokenizer.json")
                == plan["shared_scratch_tokenizer_sha256"]
            )
        if cfg["architecture"] == "scratch-llama" and selected_epoch == 0:
            checks["selected_initial_predictions_match"] = digest(
                directory / "predictions.json"
            ) == digest(directory / "initial-predictions.json")
            checks["selected_initial_checkpoint_match"] = digest(
                directory / "best-model.pt"
            ) == digest(directory / "best-model-epoch-0.pt")
        entry = {
            "run_id": specification["run_id"],
            "method": specification["method"],
            "seed": specification["seed"],
            "selected_epoch": selected_epoch,
            "metrics": metrics,
            "checks": checks,
            "passed": all(checks.values()),
            "result_sha256": digest(directory / result_name),
            "predictions_sha256": digest(directory / prediction_name),
        }
        audits.append(entry)
        by_method.setdefault(specification["method"], {})[specification["seed"]] = entry
        scores[specification["run_id"]] = per_query
    summaries = []
    for method, declared_seeds in expected_seeds.items():
        items = by_method.get(method, {})
        complete = set(items) == set(declared_seeds)
        summaries.append(
            {
                "method": method,
                "complete": complete,
                "observed_seeds": sorted(items),
                "expected_seeds": declared_seeds,
                "metrics": {
                    metric: {
                        "mean": average(
                            [item["metrics"][metric] for item in items.values()]
                        )
                        if complete
                        else None,
                        "sample_sd_ddof1": statistics.stdev(
                            [item["metrics"][metric] for item in items.values()]
                        )
                        if complete and len(items) > 1
                        else None,
                    }
                    for metric in METRICS
                },
            }
        )
    comparisons = []
    if args.heldout:
        samples = np.random.default_rng(20261207).integers(
            0, len(queries), size=(5000, len(queries))
        )
        hard = by_method["bge-en-finetune"]
        for seed, target in sorted(hard.items()):
            for baseline in (
                by_method["bge-en-random-neg"][seed],
                next(iter(by_method["bge-en-frozen"].values())),
            ):
                delta = scores[target["run_id"]] - scores[baseline["run_id"]]
                low, high = np.quantile(delta[samples].mean(axis=1), [0.025, 0.975])
                comparisons.append(
                    {
                        "seed": seed,
                        "target": target["run_id"],
                        "baseline": baseline["run_id"],
                        "metric": "ndcg@10",
                        "mean_difference": float(delta.mean()),
                        "paired_query_percentile_95_ci": [float(low), float(high)],
                        "interval_crosses_zero": bool(low <= 0 <= high),
                        "bootstrap_seed": 20261207,
                        "resamples": 5000,
                    }
                )
    seed_contrasts = []
    for baseline_method in ("bge-en-random-neg", "bge-en-frozen"):
        differences = []
        for seed, target in sorted(by_method.get("bge-en-finetune", {}).items()):
            baselines = by_method.get(baseline_method, {})
            baseline = (
                next(iter(baselines.values()), None)
                if baseline_method == "bge-en-frozen"
                else baselines.get(seed)
            )
            if baseline:
                differences.append(
                    {
                        "seed": seed,
                        "difference": target["metrics"]["ndcg@10"]
                        - baseline["metrics"]["ndcg@10"],
                    }
                )
        complete = len(differences) == len(expected_seeds["bge-en-finetune"])
        seed_contrasts.append(
            {
                "contrast": "bge-en-finetune minus " + baseline_method,
                "per_seed": differences,
                "complete": complete,
                "mean_difference": average([row["difference"] for row in differences])
                if complete
                else None,
                "sample_sd_ddof1": statistics.stdev(
                    [row["difference"] for row in differences]
                )
                if complete and len(differences) > 1
                else None,
            }
        )
    report = {
        "scope": "local-heldout-post-evaluation"
        if args.heldout
        else "development-only",
        "plan_sha256": digest(ROOT / args.plan),
        "runs": audits,
        "pending": missing,
        "method_summary": summaries,
        "paired_query_comparisons": comparisons,
        "paired_seed_summary": seed_contrasts,
        "bootstrap_method": "Per-seed paired query resampling with shared indices; percentile intervals, NumPy quantile linear interpolation",
        "numpy_version": np.__version__,
        "passed": all(row["passed"] for row in audits),
        "limitations": [
            "Query CIs are conditional on each trained model pair; they are not training-seed CIs.",
            "All seeds and the two prespecified contrasts are retained; no best-seed selection or test-driven adjustment.",
            "Per-seed intervals are descriptive, without multiple-comparison adjustment; full warm-product local official-train candidate lists, not the official ESCI test.",
        ],
    }
    destination = (
        ROOT
        / "work/review"
        / (
            "product-v3-heldout-audit.json"
            if args.heldout
            else "product-v3-development-audit.json"
        )
    )
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(
        json.dumps(
            {
                "runs": len(audits),
                "pending": len(missing),
                "passed": report["passed"],
                "scope": report["scope"],
                "output": destination.as_posix(),
            },
            ensure_ascii=False,
        )
    )
    if not report["passed"]:
        raise AssertionError("Independent ranking audit found a mismatch")


if __name__ == "__main__":
    main()
