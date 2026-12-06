"""Report saved development or heldout runs without selecting the best seed.

Only result/config JSON files are read. This script never opens sealed data or
starts evaluation. A missing run is shown as pending, not an approval failure.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import statistics
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
METRICS = ("ndcg@10", "exact_hit@1", "exact_mrr@10")


def read(path: Path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def estimate(values: list[float], expected: int):
    complete = len(values) == expected
    return {
        "observed": len(values),
        "expected": expected,
        "complete": complete,
        "mean": statistics.mean(values) if complete and values else None,
        "sample_sd_ddof1": statistics.stdev(values)
        if complete and len(values) > 1
        else None,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--plan",
        type=Path,
        default=Path("experiments/stage2/esci-evaluation-plan-v3.json"),
    )
    parser.add_argument(
        "--output",
        type=Path,
    )
    parser.add_argument(
        "--heldout",
        action="store_true",
        help="Read saved test result JSON only; never start evaluation",
    )
    args = parser.parse_args()
    collection_id = "esci-us-multiseed-test" if args.heldout else "esci-us-multiseed"
    output_path = args.output or Path(
        f"experiments/benchmarks/collections/{collection_id}.json"
    )
    plan = read(ROOT / args.plan)
    expected, observed, pending = {}, {}, []
    published_runs, seen_ids = [], set()
    for row in plan["runs"]:
        method = row.get("method", row["role"])
        if row["run_id"] in seen_ids or row["seed"] in expected.get(method, []):
            raise ValueError("Duplicate run identity or method/seed in the plan")
        seen_ids.add(row["run_id"])
        expected.setdefault(method, []).append(row["seed"])
        cfg_path = ROOT / row["config"]
        if not cfg_path.exists():
            pending.append(
                {"run_id": row["run_id"], "reason": "configuration not yet created"}
            )
            continue
        cfg = read(cfg_path)
        if hashlib.sha256(cfg_path.read_bytes()).hexdigest() != row["config_sha256"]:
            raise ValueError("Configuration differs from the declared plan")
        development_path = ROOT / cfg["output_dir"] / "result.json"
        result_path = (
            ROOT
            / cfg["output_dir"]
            / ("sealed-test-result.json" if args.heldout else "result.json")
        )
        if not result_path.exists() or not development_path.exists():
            pending.append(
                {
                    "run_id": row["run_id"],
                    "reason": "completed local heldout result not yet present"
                    if args.heldout
                    else "completed development result not yet present",
                }
            )
            continue
        result = read(development_path)
        if result["run_id"] != row["run_id"] or cfg["seed"] != row["seed"]:
            raise ValueError("Run identity does not match the declared matrix")
        if result["data_sha256"] != plan["data_sha256"]:
            raise ValueError("Mixed development dataset identities")
        if result.get("status") not in ("completed-development", "completed"):
            raise ValueError("A result file does not represent completed development")
        evaluation = read(result_path) if args.heldout else result
        if args.heldout and (
            evaluation["run_id"] != row["run_id"]
            or evaluation.get("status") != "completed-local-heldout"
            or evaluation.get("test_evaluated") is not True
            or evaluation.get("official_test_used") is not False
            or evaluation.get("data_sha256") != plan["data_sha256"]
            or evaluation.get("heldout_sha256") != plan["sealed_sha256"]
        ):
            raise ValueError(
                "Saved heldout result differs from declared local-test identity"
            )
        metrics = evaluation["metrics" if args.heldout else "selected_validation"]
        history = result.get("history", [])
        selected_epoch = result.get("selected_epoch", 0)
        published_runs.append(
            {
                "modelId": row["run_id"],
                "label": (
                    cfg.get("label", row["run_id"])
                    + (
                        f" · seed{row['seed']}"
                        if len(plan["required_training_seeds"]) > 1
                        and method not in {"bm25-word", "bge-en-frozen"}
                        and not re.search(
                            rf"\bseed\s*{row['seed']}\b",
                            cfg.get("label", ""),
                            re.IGNORECASE,
                        )
                        else ""
                    )
                    + (
                        " · 验证回退初始化"
                        if "scratch" in method and selected_epoch == 0
                        else ""
                    )
                ),
                "seed": row["seed"],
                "method": method,
                "recallAt1": metrics["exact_recall@1"],
                "recallAt5": metrics["exact_recall@5"],
                "mrrAt10": metrics["exact_mrr@10"],
                "ndcgAt10": metrics["ndcg@10"],
                "exactHitAt1": metrics["exact_hit@1"],
                "ndcgFull": metrics["ndcg_full"],
                "eligibleExactQueries": metrics["eligible_exact_queries"],
                "withoutExactQueries": metrics["without_exact_queries"],
                "parameters": result.get("parameters"),
                "meanQueryLatencyMs": None,
                "device": result.get("hardware", {}).get("device", "cpu"),
                "trainingSeconds": sum(
                    item.get("training_seconds", 0) for item in history
                )
                or None,
                "peakGpuAllocatedMiB": result.get("peak_gpu_allocated_mib"),
                "selectedEpoch": selected_epoch,
                "selectedCheckpointKind": "trained"
                if selected_epoch
                else "statistical-reference"
                if "bm25" in method
                else "pretrained-frozen"
                if "frozen" in method
                else "random-initialization"
                if "scratch" in method
                else "pretrained-initialization",
                "initialValidation": result.get("initial_validation"),
                "lastTrainedValidation": history[-1]["validation"] if history else None,
                "role": "ablation" if "random-neg" in method else "main",
                "testEvaluated": args.heldout,
                "resultSha256": hashlib.sha256(result_path.read_bytes()).hexdigest(),
                "developmentResultSha256": hashlib.sha256(
                    development_path.read_bytes()
                ).hexdigest(),
            }
        )
        observed.setdefault(method, {})[row["seed"]] = {
            "run_id": row["run_id"],
            "metrics": {key: metrics[key] for key in METRICS},
            "result": result_path.relative_to(ROOT).as_posix(),
        }
    methods = []
    for method, seeds in expected.items():
        available = observed.get(method, {})
        methods.append(
            {
                "method": method,
                "declared_seeds": seeds,
                "per_seed": [
                    {"seed": seed, **row} for seed, row in sorted(available.items())
                ],
                "summary": {
                    metric: estimate(
                        [item["metrics"][metric] for item in available.values()],
                        len(seeds),
                    )
                    for metric in METRICS
                },
            }
        )
    comparisons = []
    hard = observed.get("bge-en-finetune", {})
    for baseline in ("bge-en-random-neg", "bge-en-frozen"):
        differences = []
        other = observed.get(baseline, {})
        frozen = (
            next(iter(other.values()), None) if baseline == "bge-en-frozen" else None
        )
        for seed, item in sorted(hard.items()):
            matched = frozen if baseline == "bge-en-frozen" else other.get(seed)
            if matched is not None:
                differences.append(
                    {
                        "seed": seed,
                        "hard_run_id": item["run_id"],
                        "baseline_run_id": matched["run_id"],
                        "difference": item["metrics"]["ndcg@10"]
                        - matched["metrics"]["ndcg@10"],
                    }
                )
        comparisons.append(
            {
                "contrast": "bge-en-finetune minus " + baseline,
                "per_seed": differences,
                "summary": estimate(
                    [row["difference"] for row in differences],
                    len(expected.get("bge-en-finetune", [])),
                ),
                "pairing": "same training seed"
                if baseline == "bge-en-random-neg"
                else "shared deterministic frozen checkpoint; seed variation comes from FT only",
            }
        )
    report = {
        "id": collection_id,
        "status": ("evaluation-incomplete" if pending else "local-heldout-complete")
        if args.heldout
        else ("training" if pending else "development-complete"),
        "stage": "product-search-local-heldout"
        if args.heldout
        else "product-search-development",
        "updatedAt": datetime.now(timezone.utc).isoformat(),
        "dataset": {
            "name": "Amazon ESCI US 三种子本地保留测试"
            if args.heldout
            else "Amazon ESCI US 三种子对照",
            "split": "local-heldout" if args.heldout else "development",
            "queryCount": 256,
            "corpusCount": 93886,
            "trainCount": 4096,
            "hash": plan["data_sha256"],
            **({"heldoutHash": plan["sealed_sha256"]} if args.heldout else {}),
        },
        "runs": published_runs,
        "candidateProtocol": "per-query-judged",
        "officialTestUsed": False,
        "metricDefinitions": {
            "primary": "ndcgAt10",
            "ndcgGain": "E=1,S=.1,C=.01,I=0; linear DCG",
            "exactHitAt1": "top1 label E among queries with E; distinct from Exact Recall@1",
        },
        "notice": "按query完整已标注候选重排；11路固定计划，未完成时只列已完成run，不将单seed冒充三seed均值/SD；不是客服回答正确率。",
        "planSha256": hashlib.sha256((ROOT / args.plan).read_bytes()).hexdigest(),
        "scope": "Saved local-heldout metrics of development-selected checkpoints; official-train query split, not official test; no evaluation triggered by this aggregator"
        if args.heldout
        else "Development-selected checkpoints; no test evaluation or test data read by this aggregator",
        "plan_status": plan["status"],
        "methodSummary": methods,
        "pairedComparisons": comparisons,
        "pending": pending,
        "statistics_note": "Three-seed mean and sample SD are reported only once all declared runs of the method are present; no best-seed selection. SD is not a 95% interval. Query bootstrap, if later computed, is conditional on trained models and not a seed CI.",
    }
    target = ROOT / output_path
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = target.with_suffix(".json.tmp")
    temporary.write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    temporary.replace(target)
    print(
        json.dumps(
            {
                "methods": len(methods),
                "observed_runs": sum(len(values) for values in observed.values()),
                "pending_runs": len(pending),
                "output": target.as_posix(),
            },
            ensure_ascii=False,
        )
    )


if __name__ == "__main__":
    main()
