"""Publish independent benchmark collections from measured results, never old probe mixtures."""

from __future__ import annotations

import argparse
import json
import shutil
from pathlib import Path


def write_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def summarize(kind, heldout=False):
    product = kind == "esci"
    directory = Path(
        "data/processed/esci-us-products-v1"
        if product
        else "data/processed/webfaq-expanded-v1"
    )
    manifest = read(directory / "manifest.json")
    hashes = manifest["output_sha256"]
    if heldout:
        hashes = {
            "corpus.jsonl": hashes["corpus.jsonl"],
            "queries-test.sealed.jsonl": manifest["additional_sha256"][
                "queries-test.sealed.jsonl"
            ],
        }
    specifications = (
        [
            ("bm25-word-esci-us-s42", "BM25 英文词项", "artifacts"),
            ("bge-en-frozen-esci-us-s42", "BGE-small-en 冻结", "artifacts"),
            ("bge-en-finetune-esci-us-s42", "BGE-small-en 判定难负例微调", "artifacts"),
            ("scratch-modern-esci-us-s42", "随机初始化现代 Transformer", "artifacts"),
            (
                "bge-en-random-neg-esci-us-s42",
                "BGE-small-en 随机已判负例（消融）",
                "artifacts",
            ),
        ]
        if product
        else [
            (
                "bm25-char-webfaq-expanded",
                "字符 BM25（扩量 FAQ）",
                "experiments/stage2",
            ),
            ("bge-frozen-webfaq-expanded-s42", "BGE 中文预训练冻结", "artifacts"),
            ("bge-finetune-webfaq-expanded-s42", "BGE 中文全参适配", "artifacts"),
            (
                "scratch-modern-webfaq-expanded-s42",
                "从零训练现代 Transformer",
                "artifacts",
            ),
        ]
    )
    runs = []
    for run_id, label, root in specifications:
        artifact = Path(root) / run_id
        path = artifact / ("sealed-test-result.json" if heldout else "result.json")
        if not path.exists():
            continue
        result = read(path)
        development = read(artifact / "result.json")
        if product:
            archive = Path("experiments/stage2/runs") / run_id
            archive.mkdir(parents=True, exist_ok=True)
            for name in [
                "config.json",
                "result.json",
                "data-manifest.json",
                "training-audit.json",
                "history.json",
                "predictions.json",
                "sealed-test-result.json",
                "sealed-test-predictions.json",
                "evaluation-freeze.json",
                "tokenizer.json",
                "tokenizer-training.json",
                "training-implementation-sha.json",
            ]:
                if (artifact / name).exists():
                    shutil.copy2(artifact / name, archive / name)
        if development["data_sha256"] != manifest["output_sha256"]:
            raise ValueError("Refusing mixed dataset benchmark")
        metrics = result["metrics" if heldout else "selected_validation"]
        history = development.get("history", [])
        selected_epoch = development.get(
            "selected_epoch",
            max((r["epoch"] for r in history if r.get("selected")), default=0),
        )
        item = {
            "modelId": run_id,
            "label": label,
            "recallAt1": metrics["exact_recall@1" if product else "recall@1"],
            "recallAt5": metrics["exact_recall@5" if product else "recall@5"],
            "mrrAt10": metrics["exact_mrr@10" if product else "mrr@10"],
            "ndcgAt10": metrics["ndcg@10"],
            "parameters": development.get("parameters"),
            "meanQueryLatencyMs": None,
            "device": development.get("hardware", {}).get(
                "device",
                "cpu" if "bm25" in run_id else "NVIDIA GeForce RTX 4060 Laptop GPU",
            ),
            "trainingSeconds": sum(row["training_seconds"] for row in history) or None,
            "peakGpuAllocatedMiB": development.get("peak_gpu_allocated_mib"),
            "selectedEpoch": selected_epoch,
            "selectedCheckpointKind": "trained"
            if selected_epoch
            else (
                "statistical-reference"
                if "bm25" in run_id
                else "pretrained-frozen"
                if "frozen" in run_id
                else "pretrained-initialization"
                if "bge" in run_id
                else "random-initialization"
            ),
            "initialValidation": development.get("initial_validation"),
            "lastTrainedValidation": history[-1]["validation"] if history else None,
            "role": "ablation" if "random-neg" in run_id else "main",
            "testEvaluated": heldout,
        }
        if product:
            item.update(
                {
                    "exactHitAt1": metrics["exact_hit@1"],
                    "ndcgFull": metrics["ndcg_full"],
                    "eligibleExactQueries": metrics["eligible_exact_queries"],
                    "withoutExactQueries": metrics["without_exact_queries"],
                }
            )
        runs.append(item)
    identifier = (
        ("esci-us-stage1" + ("-test" if heldout else ""))
        if product
        else "webfaq-stage2"
    )
    collection = {
        "id": identifier,
        "status": ("heldout-complete" if heldout else "development-complete")
        if len(runs) == len(specifications)
        else "training",
        "stage": "product-search-local-heldout"
        if heldout
        else (
            "product-search-development" if product else "webfaq-expanded-development"
        ),
        "dataset": {
            "name": "Amazon ESCI US 真实商品"
            if product
            else "WebFAQ 中文扩量独立开发集",
            "split": "local-heldout" if heldout else "development",
            "queryCount": 256 if product else 512,
            "corpusCount": 93886 if product else 12000,
            "trainCount": 4096 if product else 8192,
            "hash": hashes,
        },
        "runs": runs,
        "notice": (
            "官方 train 内固定 query 分组划分；已知商品新查询，逐查询已判候选排序；nDCG 使用线性 E1/S.1/C.01/I0，Exact Recall 与 Hit 不同，不是 FAQ 回答正确率或官方 test 成绩。"
            if product
            else "8192 train /512 validation /12000候选；完整排除旧 probe 重复组件，独立难度不可直接与旧128题分数相减；无正式test。"
        ),
    }
    if product:
        collection.update(
            {
                "candidateProtocol": "per-query-judged",
                "metricDefinitions": {
                    "ndcgGain": "E=1,S=.1,C=.01,I=0; linear DCG",
                    "primary": "ndcgAt10",
                    "recallAt1": "mean |top1 intersect E|/|E| over queries with E",
                    "mrrAt10": "first Exact rank reciprocal, truncated at10; only queries with E",
                    "exactHitAt1": "fraction top1 label E among queries with E",
                },
                "meanCandidates": sum(
                    manifest["counts"]["label_counts"][
                        "test" if heldout else "validation"
                    ].values()
                )
                / 256,
                "officialTestUsed": False,
            }
        )
    write_json(
        Path("experiments/benchmarks/collections") / f"{identifier}.json", collection
    )
    print(
        json.dumps(
            {
                "collection": identifier,
                "status": collection["status"],
                "runs": len(runs),
            }
        )
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--kind", choices=["webfaq", "esci"], required=True)
    parser.add_argument("--heldout", action="store_true")
    args = parser.parse_args()
    if args.heldout and args.kind != "esci":
        parser.error("Only ESCI has a sealed local heldout")
    summarize(args.kind, args.heldout)
