"""Evaluate frozen ESCI encoders on new US queries with entirely unseen product candidate lists."""

from __future__ import annotations

import argparse
import gzip
import hashlib
import json
from collections import Counter
from pathlib import Path

import numpy as np
import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.dataset as ds
import pyarrow.parquet as pq
import torch

from data.sources.prepare_esci_products import clean, normalized
from .product_ranking import GAINS, bm25, evaluate, graded_metrics
from .retrieval_data import digest
from .retrieval_models import BgeRetriever, ScratchRetriever

PROTOCOL = Path("experiments/generalization-esci-us-cold-v1")
PREVIOUS = Path("data/processed/esci-us-products-v1")


def read(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8-sig"))


def store(path: Path, obj: object) -> None:
    path.write_text(
        json.dumps(obj, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )


def text_signature(text: str) -> bytes:
    return hashlib.sha256(normalized(text).encode()).digest()


def product_corpus(path: Path, target: set[str]) -> dict[str, str]:
    selected = pa.array([item.removeprefix("us:") for item in target])
    corpus = {}
    for batch in pq.ParquetFile(path).iter_batches(batch_size=4096):
        mask = pc.and_(
            pc.equal(batch["product_locale"], "us"),
            pc.is_in(batch["product_id"], value_set=selected),
        )
        for item in batch.filter(mask).to_pylist():
            title = clean(item["product_title"])
            if not title:
                continue
            brand, color = clean(item["product_brand"]), clean(item["product_color"])
            corpus["us:" + item["product_id"]] = "\n".join(
                field
                for field in [
                    title,
                    "Brand: " + brand if brand else "",
                    "Color: " + color if color else "",
                    clean(item["product_bullet_point"]),
                    clean(item["product_description"]),
                ]
                if field
            )
    return corpus


def cold_sample(manifest: dict, limit: int) -> tuple[list[dict], dict[str, str], dict]:
    examples_path, products_path = [Path(x["path"]) for x in manifest["sources"]]
    for src in manifest["sources"]:
        if digest(Path(src["path"])) != src["sha256"]:
            raise ValueError("ESCI input disagrees with pinned source hash")
    previous = PREVIOUS / "corpus.jsonl"
    if digest(previous) != manifest["output_sha256"]["corpus.jsonl"]:
        raise ValueError("Prior comparison corpus changed")
    known_ids, known_text = set(), set()
    with previous.open(encoding="utf-8") as f:
        for line in f:
            product = json.loads(line)
            known_ids.add(product["id"])
            known_text.add(text_signature(product["text"]))
    examples = ds.dataset(examples_path)
    us = ds.field("product_locale") == "us"
    train = examples.to_table(
        columns=["query"], filter=us & (ds.field("split") == "train")
    )
    previous_queries = {
        normalized(clean(q)) for q in pc.unique(train["query"]).to_pylist()
    }
    records = examples.to_table(
        columns=["query_id", "query", "product_id", "esci_label"],
        filter=us & (ds.field("split") == "test") & (ds.field("small_version") == 1),
    )
    groups, conflicts = {}, set()
    for row in records.to_pylist():
        q = clean(row["query"])
        key = normalized(q)
        if not key or key in previous_queries:
            continue
        group = groups.setdefault(key, {"query": q, "ids": set(), "labels": {}})
        group["ids"].add(row["query_id"])
        asin, label = "us:" + row["product_id"], row["esci_label"]
        if label not in GAINS or group["labels"].get(asin, label) != label:
            conflicts.add(key)
        group["labels"][asin] = label
    eligible = [
        key
        for key, g in groups.items()
        if key not in conflicts
        and len(set(g["labels"].values())) >= 2
        and known_ids.isdisjoint(g["labels"])
    ]
    eligible.sort(
        key=lambda k: (hashlib.sha256(("subeach-cold-v1|" + k).encode()).digest(), k)
    )
    raw_text = product_corpus(
        products_path, {i for k in eligible for i in groups[k]["labels"]}
    )
    signatures = {k: text_signature(v) for k, v in raw_text.items()}
    usable = []
    for key in eligible:
        labels = groups[key]["labels"]
        if any(k not in signatures or signatures[k] in known_text for k in labels):
            continue
        signature_labels = {}
        for k, label in labels.items():
            signature_labels.setdefault(signatures[k], set()).add(label)
        if any(len(labels) > 1 for labels in signature_labels.values()):
            continue
        usable.append(key)
    rows, corpus = [], {}
    for key in usable[:limit]:
        group = groups[key]
        labels = group["labels"]
        rows.append(
            {
                "id": "esci-us-query:" + str(min(group["ids"])),
                "query": group["query"],
                "source_query_ids": sorted(group["ids"]),
                "positive_ids": sorted(k for k, v in labels.items() if v == "E"),
                "candidates": [
                    {"document_id": k, "label": labels[k]} for k in sorted(labels)
                ],
            }
        )
        corpus.update({k: raw_text[k] for k in labels})
    assert known_ids.isdisjoint(corpus)
    assert all(signatures[k] not in known_text for k in corpus)
    assert all(normalized(r["query"]) not in previous_queries for r in rows)
    return (
        rows,
        corpus,
        {
            "official_test_small_us_pairs": len(records),
            "excluded_corpus_products": len(known_ids),
            "excluded_us_train_query_strings": len(previous_queries),
            "eligible_before_document_text_check": len(eligible),
            "eligible_complete_groups": len(usable),
            "queries": len(rows),
            "distinct_products": len(corpus),
            "candidate_pairs": sum(len(r["candidates"]) for r in rows),
            "label_counts": dict(
                Counter(c["label"] for r in rows for c in r["candidates"])
            ),
            "overlapping_query_strings": 0,
            "overlapping_product_ids": 0,
            "overlapping_normalized_document_texts": 0,
        },
    )


def frozen_model(method: str, sha: str) -> torch.nn.Module:
    folder = Path("artifacts") / method
    config = read(folder / "config.json")
    path = folder / "best-model.pt"
    if digest(path) != sha:
        raise ValueError(f"Checkpoint differs from preset: {method}")
    if config["architecture"] == "scratch-llama":
        model = ScratchRetriever(
            {}, {**config, "local_tokenizer": str(folder / "tokenizer.json")}
        )
    else:
        model = BgeRetriever({**config, "local_backbone": str(folder / "backbone")})
    model.load_state_dict(torch.load(path, map_location="cpu", weights_only=True))
    return model.eval()


def run(output: Path, device: str) -> None:
    protocol = read(PROTOCOL / "protocol.json")
    weights = read(PROTOCOL / "sizes-and-weights.json")
    if (output / "result.json").exists():
        raise ValueError("Choose a fresh output for reproduction")
    output.mkdir(parents=True, exist_ok=True)
    manifest = read(PREVIOUS / "manifest.json")
    rows, corpus, population = cold_sample(manifest, 256)
    print(json.dumps(population), flush=True)
    scores, metrics = {}, {}
    torch.set_num_threads(4)
    for method in protocol["methods"]:
        if method == "bm25-word":
            result, preds = bm25(rows, corpus)
        else:
            model = frozen_model(method, weights[method]["sha256"]).to(device)
            result, preds = evaluate(model, rows, corpus, 32)
            del model
        metrics[method] = result
        scores[method] = np.array([graded_metrics([p])["ndcg@10"] for p in preds])
        with gzip.open(output / (method + ".jsonl.gz"), "wt", encoding="utf-8") as f:
            for p, row in zip(preds, rows, strict=True):
                f.write(
                    json.dumps(
                        {**p, "source_query_ids": row["source_query_ids"]},
                        separators=(",", ":"),
                    )
                    + "\n"
                )
        print(method, result, flush=True)
    delta = {}
    rng = np.random.default_rng(11037)
    indices = rng.integers(len(rows), size=(5000, len(rows)))
    bm, _, frozen, hard, random = protocol["methods"]
    for a, b in ((hard, frozen), (hard, bm), (random, hard)):
        diff = scores[a] - scores[b]
        delta[a + " minus " + b] = {
            "mean": float(diff.mean()),
            "percentile95": np.quantile(
                diff[indices].mean(axis=1), [0.025, 0.975]
            ).tolist(),
        }
    store(
        output / "result.json",
        {
            "protocol_sha256": digest(PROTOCOL / "protocol.json"),
            "weights_manifest_sha256": digest(PROTOCOL / "sizes-and-weights.json"),
            "dataset_revision": protocol["source_revision"],
            "official_test_used": True,
            "device": device,
            "hardware": torch.cuda.get_device_name()
            if device.startswith("cuda")
            else "CPU",
            "torch": str(torch.__version__),
            "population": population,
            "metrics": metrics,
            "paired_query_bootstrap_ndcg10": delta,
        },
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument(
        "--device", default="cuda" if torch.cuda.is_available() else "cpu"
    )
    options = parser.parse_args()
    run(options.output, options.device)
