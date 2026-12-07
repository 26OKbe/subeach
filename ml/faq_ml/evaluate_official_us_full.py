"""Evaluate the deployed English encoder on all official test pairs in one ESCI marketplace."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import time
from collections import Counter, defaultdict
from pathlib import Path

import numpy as np
import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.dataset as ds
import pyarrow.parquet as pq
import torch

from data.sources.prepare_esci_products import clean
from .evaluate_cold_products import frozen_model, read
from .product_ranking import GAINS, graded_metrics
from .retrieval_data import digest

MODEL = "bge-en-finetune-esci-us-s42"
SOURCE = Path("data/processed/esci-us-products-v1/manifest.json")
ARTIFACT = Path("artifacts") / MODEL
JUDGED_COLUMNS = ["example_id", "query_id", "product_id", "esci_label", "small_version"]
EXPORTED_INPUTS = {
    "config.json": "8517f3e60e7939562aedbeef9045eb4f69c08cd356e615f3f62d776c5c6d0c16",
    "special_tokens_map.json": "5aa43c2f985a25296d5a5ce621c2f77376ca8091a47993c492fd5460b895b140",
    "tokenizer_config.json": "a5c2e5a7b1a29a0702cd28c08a399b5ecc110c263009d17f7e3b415f25905fd8",
    "tokenizer.json": "1df3266d8f29dd3afdf73a9ee31322104ff93f8575a6bae998be07284b792e89",
    "vocab.txt": "07eced375cec144d27c900241f3e339478dec958f92fddbc551f295c992038a3",
}


def atomic_json(path: Path, data: dict) -> None:
    part = path.with_suffix(".tmp")
    part.write_text(
        json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    os.replace(part, path)


def document_text(row: dict) -> str:
    brand, color = clean(row["product_brand"]), clean(row["product_color"])
    return "\n".join(
        s
        for s in (
            clean(row["product_title"]),
            f"Brand: {brand}" if brand else "",
            f"Color: {color}" if color else "",
            clean(row["product_bullet_point"]),
            clean(row["product_description"]),
        )
        if s
    )


@torch.inference_mode()
def embed(model, texts: list[str], kind: str, batch_size: int) -> np.ndarray:
    with torch.autocast("cuda", dtype=torch.float16):
        batches = [
            model(texts[start : start + batch_size], kind).cpu().numpy()
            for start in range(0, len(texts), batch_size)
        ]
    vectors = np.concatenate(batches)
    if not np.isfinite(vectors).all():
        raise ValueError("Nonfinite embeddings")
    return vectors


def document_vectors(
    model, path: Path, targets: list[str], cache: Path, batch: int, locale: str
) -> np.ndarray:
    positions = {key: i for i, key in enumerate(targets)}
    seen = np.zeros(len(targets), dtype=bool)
    vectors = np.empty((len(targets), model.embedding_dim), dtype=np.float32)
    started = time.monotonic()
    # Source row order is fixed by the verified Parquet hash. One shard is checkpointed at a time.
    for number, rows in enumerate(pq.ParquetFile(path).iter_batches(batch_size=8192)):
        shard = cache / f"docs-{number:04d}.npz"
        if shard.exists():
            with np.load(shard, allow_pickle=False) as artifact:
                indices, encoded = artifact["indices"], artifact["vectors"]
        else:
            local = rows.filter(pc.equal(rows["product_locale"], locale))
            indices, offsets = [], []
            for offset, key in enumerate(local["product_id"].to_pylist()):
                if key in positions:
                    indices.append(positions[key])
                    offsets.append(offset)
            indices = np.array(indices, dtype=np.int32)
            if indices.size:
                texts = [
                    document_text(row)
                    for row in local.take(pa.array(offsets)).to_pylist()
                ]
                encoded = embed(model, texts, "document", batch)
            else:
                encoded = np.empty((0, model.embedding_dim), dtype=np.float32)
            part = shard.with_suffix(".tmp")
            with part.open("wb") as f:
                np.savez(f, indices=indices, vectors=encoded)
            os.replace(part, shard)
        if len(set(indices.tolist())) != len(indices) or seen[indices].any():
            raise ValueError(f"Duplicate {locale} product metadata")
        seen[indices] = True
        vectors[indices] = encoded
        if number % 5 == 0 and indices.size:
            print(
                f"docs {seen.sum()}/{len(targets)} after {time.monotonic() - started:.0f}s",
                flush=True,
            )
    if not seen.all():
        raise ValueError(f"Missing metadata for {(~seen).sum()} judged products")
    return vectors


def metrics_for(groups: dict[int, list[dict]], small_only: bool) -> dict:
    metric_sum, denominators = Counter(), Counter()
    group_count = hit_count = singleton = homogeneous = pairs = 0
    for rows in groups.values():
        items = [r for r in rows if r["small_version"] == 1] if small_only else rows
        if not items:
            continue
        group_count += 1
        pairs += len(items)
        singleton += len(items) == 1
        labels = {r["product_id"]: r["esci_label"] for r in items}
        homogeneous += len(set(labels.values())) == 1
        if not any(GAINS[label] for label in labels.values()):
            continue
        hit_count += int(items[0]["esci_label"] == "E")
        row = {
            "relevance_labels": labels,
            "top_results": [{"document_id": r["product_id"]} for r in items],
        }
        per_group = graded_metrics([row])
        for name in (
            "ndcg@10",
            "ndcg_full",
            "exact_hit@1",
            "exact_recall@1",
            "exact_recall@5",
            "exact_mrr@10",
        ):
            if per_group[name] is not None:
                metric_sum[name] += per_group[name]
                denominators[name] += 1
    return {
        "queries": group_count,
        "judgments": pairs,
        "single_candidate_groups": singleton,
        "single_gain_groups": homogeneous,
        "eligible_ndcg_queries": denominators["ndcg@10"],
        "zero_idcg_queries": group_count - denominators["ndcg@10"],
        "eligible_exact_queries": denominators["exact_hit@1"],
        "exact_top1_groups": hit_count,
        "ndcg@10_all_zero_filled": metric_sum["ndcg@10"] / group_count,
        "exact_hit@1_all_queries": hit_count / group_count,
        **{k: value / denominators[k] for k, value in metric_sum.items()},
    }


def run(cache: Path, output: Path, batch: int, locale: str) -> None:
    started = time.monotonic()
    output.mkdir(parents=True, exist_ok=True)
    if (output / "result.json").exists():
        raise FileExistsError("Choose a fresh output for reproduction.")
    source, freeze = read(SOURCE), read(ARTIFACT / "evaluation-freeze.json")
    for entry in source["sources"]:
        if digest(Path(entry["path"])) != entry["sha256"]:
            raise ValueError("Source file differs from the pinned Amazon release")
    for key, sha in EXPORTED_INPUTS.items():
        if digest(ARTIFACT / "backbone" / key) != sha:
            raise ValueError(f"Tokenizer or backbone config mismatch: {key}")
    if read(ARTIFACT / "config.json") != freeze["config"]:
        raise ValueError("Encoder config differs from the frozen run")
    examples, products = [Path(entry["path"]) for entry in source["sources"]]
    official = ds.dataset(examples).to_table(
        columns=JUDGED_COLUMNS + ["query"],
        filter=(ds.field("product_locale") == locale) & (ds.field("split") == "test"),
    )
    targets = sorted(official["product_id"].unique().to_pylist())
    queries = (
        official.select(["query_id", "query"])
        .group_by(["query_id", "query"])
        .aggregate([])
    )
    queries = sorted((r["query_id"], clean(r["query"])) for r in queries.to_pylist())
    if len(queries) != len(official["query_id"].unique()):
        raise ValueError("A query ID is associated with distinct raw query strings")
    if len(official.group_by(["query_id", "product_id"]).aggregate([])) != len(
        official
    ):
        raise ValueError("Duplicate judgment")
    if len(official["example_id"].unique()) != len(official):
        raise ValueError("Duplicate example ID")
    torch.set_num_threads(4)
    model = frozen_model(MODEL, freeze["checkpoint_sha256"]).cuda()
    provenance = {
        "locale": locale,
        "model": MODEL,
        "checkpoint_sha256": freeze["checkpoint_sha256"],
        "model_config_sha256": digest(ARTIFACT / "config.json"),
        "exported_encoder_input_sha256": EXPORTED_INPUTS,
        "dataset_revision": source["revision"],
        "source_sha256": {s["path"]: s["sha256"] for s in source["sources"]},
        "device": torch.cuda.get_device_name(),
        "torch": str(torch.__version__),
        "batch_size": batch,
        "inference": "CUDA FP16 autocast, float32 normalized CLS and float32 dot, descending score / ascending ASIN",
        "script_sha256": digest(Path(__file__)),
        "model_implementation_sha256": digest(
            Path(__file__).with_name("retrieval_models.py")
        ),
        "cleaning_implementation_sha256": digest(
            Path("data/sources/prepare_esci_products.py")
        ),
    }
    cache = (
        cache
        / hashlib.sha256(json.dumps(provenance, sort_keys=True).encode()).hexdigest()[
            :20
        ]
    )
    cache.mkdir(parents=True, exist_ok=True)
    atomic_json(cache / "identity.json", provenance)
    print(
        f"Prepared {len(queries)} {locale} queries and {len(targets)} unique ASINs",
        flush=True,
    )
    docs = document_vectors(model, products, targets, cache, batch, locale)
    query_vecs = embed(model, [text for _, text in queries], "query", batch)
    query_indices = {key: i for i, (key, _) in enumerate(queries)}
    positions = {key: i for i, key in enumerate(targets)}
    groups = defaultdict(list)
    for record_batch in official.select(JUDGED_COLUMNS).to_batches(max_chunksize=8192):
        for row in record_batch.to_pylist():
            groups[row["query_id"]].append(row)
    for key, rows in groups.items():
        indices = [positions[r["product_id"]] for r in rows]
        scores = np.einsum("ij,j->i", docs[indices], query_vecs[query_indices[key]])
        for r, score in zip(rows, scores, strict=True):
            r["score"] = float(score)
        rows.sort(key=lambda r: (-r["score"], r["product_id"]))
        for rank, row in enumerate(rows, 1):
            row["rank"] = rank
    path = output / "predictions.parquet"
    part = path.with_suffix(".tmp")
    schema = pa.schema(
        [
            ("example_id", pa.int64()),
            ("query_id", pa.int64()),
            ("product_id", pa.string()),
            ("esci_label", pa.string()),
            ("score", pa.float32()),
            ("rank", pa.int32()),
            ("small_version", pa.int64()),
        ]
    )
    with pq.ParquetWriter(part, schema, compression="zstd") as writer:
        batch_rows = []
        for key in sorted(groups):
            batch_rows.extend(groups[key])
            if len(batch_rows) >= 8192:
                writer.write_table(pa.Table.from_pylist(batch_rows, schema=schema))
                batch_rows = []
        if batch_rows:
            writer.write_table(pa.Table.from_pylist(batch_rows, schema=schema))
    os.replace(part, path)
    result = {
        **provenance,
        "test_source": f"official {locale}, split=test, all versions, ranked within judged candidate sets",
        "products": len(targets),
        "all": metrics_for(groups, False),
        "small_version": metrics_for(groups, True),
        "predictions_sha256": digest(path),
        "runtime_seconds": time.monotonic() - started,
    }
    atomic_json(output / "result.json", result)
    print(json.dumps(result["all"]), flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--cache", default=Path("work/esci-us-official-full/neural"), type=Path
    )
    parser.add_argument("--output", type=Path)
    parser.add_argument("--locale", choices=("us", "es", "jp"), default="us")
    parser.add_argument("--batch-size", default=64, type=int)
    args = parser.parse_args()
    root = Path("experiments/esci-us-official-full-v1")
    destination = root if args.locale == "us" else root / f"transfer-{args.locale}"
    run(args.cache, args.output or destination / "neural", args.batch_size, args.locale)
