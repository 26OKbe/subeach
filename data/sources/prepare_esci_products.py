"""Prepare a query-disjoint English ESCI candidate-ranking subset and real catalog.

Modified derivative of Amazon ESCI data (Apache-2.0): see retained LICENSE/NOTICE.
Only official train records enter local train/dev/held-out splits. No translation,
synthetic products, generated queries, prices or inventory are introduced.
"""

from __future__ import annotations

import argparse
import hashlib
import html
import json
import random
import re
import shutil
import statistics
import unicodedata
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from urllib.request import Request, urlopen

import pyarrow.dataset as ds
import pyarrow.parquet as pq

ROOT = Path(__file__).resolve().parents[2]
REVISION = "7916cdf6ab75a462e77f20ab40428a10923998d5"
SOURCE = "https://github.com/amazon-science/esci-data"
RAW = ROOT / "data/raw/amazon-esci" / REVISION
FILES = {
    "shopping_queries_dataset_examples.parquet": (
        "4a735b693b4a424a6fc67f5be6e4c811495c488bbf66d02a602d308b2744263a",
        51286808,
    ),
    "shopping_queries_dataset_products.parquet": (
        "25124442d064d64b26f74082d6fa09438d679efc0c183cf28d19064a2b65a265",
        1108857465,
    ),
}
GAINS = {"E": 1.0, "S": 0.1, "C": 0.01, "I": 0.0}


def digest(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def clean(value: object) -> str:
    value = html.unescape(str(value or ""))
    value = re.sub(r"<[^>]+>", " ", value)
    return re.sub(r"\s+", " ", value).strip()


def normalized(value: str) -> str:
    # Preserve token boundaries so e.g. decimal sizes `1.5` and `15` do not merge.
    return " ".join(
        re.findall(r"[^\W_]+", unicodedata.normalize("NFKC", value).casefold())
    )


def write_jsonl(path: Path, rows: list[dict]) -> str:
    with path.open("w", encoding="utf-8", newline="\n") as stream:
        for row in rows:
            stream.write(json.dumps(row, ensure_ascii=False) + "\n")
    return digest(path)


def download(name: str, expected: tuple[str, int]) -> dict:
    RAW.mkdir(parents=True, exist_ok=True)
    destination = RAW / name
    url = f"https://media.githubusercontent.com/media/amazon-science/esci-data/{REVISION}/shopping_queries_dataset/{name}"
    if not destination.exists():
        partial = destination.with_suffix(".download")
        with (
            urlopen(
                Request(url, headers={"User-Agent": "FAQ-course-research/1.0"}),
                timeout=120,
            ) as response,
            partial.open("wb") as stream,
        ):
            shutil.copyfileobj(response, stream, length=4 * 1024 * 1024)
        partial.replace(destination)
    if destination.stat().st_size != expected[1] or digest(destination) != expected[0]:
        raise ValueError(f"Frozen source checksum mismatch: {name}")
    return {
        "url": url,
        "path": destination.relative_to(ROOT).as_posix(),
        "sha256": expected[0],
        "bytes": expected[1],
    }


def make_demo(
    products: dict[str, dict], identifiers: set[str], seed: int
) -> list[dict]:
    """Sample display products independently of evaluation, without ASIN-order bias."""
    selected = sorted(
        random.Random(seed).sample(sorted(identifiers), min(500, len(identifiers)))
    )
    demo = []
    for identifier in selected:
        product = products[identifier]
        demo.append(
            {
                **product,
                "retrievalText": product["text"],
                "sourceDataset": "Amazon ESCI",
                "datasetRevision": REVISION,
                "sourceUrl": f"{SOURCE}/tree/{REVISION}",
                "snapshotNote": "Historical dataset snapshot. Not live inventory, price or merchant policy.",
                "attributes": {
                    key: value
                    for key, value in {
                        "brand": product["brand"],
                        "color": product["color"],
                        "bulletPoints": product["bulletPoints"],
                    }.items()
                    if value
                },
                "productUrl": f"https://www.amazon.com/dp/{product['productId']}",
                "productUrlStatus": "derived-from-published-ASIN-not-live-verified",
            }
        )
    return demo


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--train", type=int, default=4096)
    parser.add_argument("--validation", type=int, default=256)
    parser.add_argument("--holdout", type=int, default=256)
    parser.add_argument("--seed", type=int, default=20261207)
    parser.add_argument(
        "--output", type=Path, default=ROOT / "data/processed/esci-us-products-v1"
    )
    args = parser.parse_args()
    if any(value <= 0 for value in (args.train, args.validation, args.holdout)):
        raise ValueError("Split counts must be positive")
    output = args.output.resolve()
    if output.exists() and (output / "manifest.json").exists():
        raise ValueError("Frozen dataset already exists; choose a new versioned output")
    sources = [download(name, value) for name, value in FILES.items()]
    for name in ("LICENSE", "NOTICE", "README.md"):
        path = RAW / name
        if not path.exists():
            with urlopen(
                f"https://raw.githubusercontent.com/amazon-science/esci-data/{REVISION}/{name}",
                timeout=60,
            ) as response:
                path.write_bytes(response.read())
    # Predicate selection precedes Python conversion. The unified raw file also contains
    # official test rows; their query text and labels are never used below.
    records = (
        ds.dataset(RAW / "shopping_queries_dataset_examples.parquet")
        .to_table(
            filter=(ds.field("split") == "train")
            & (ds.field("product_locale") == "us")
            & (ds.field("small_version") == 1),
            columns=["query_id", "query", "product_id", "esci_label"],
        )
        .to_pylist()
    )
    groups: dict[str, dict] = {}
    conflicts: set[str] = set()
    source_labels: Counter = Counter()
    for row in records:
        question = clean(row["query"])
        key = normalized(question)
        if not key:
            continue
        group = groups.setdefault(
            key, {"query": question, "query_ids": set(), "labels": {}}
        )
        group["query_ids"].add(int(row["query_id"]))
        product_id, label = "us:" + row["product_id"], row["esci_label"]
        source_labels[label] += 1
        if label not in GAINS or (
            product_id in group["labels"] and group["labels"][product_id] != label
        ):
            conflicts.add(key)
        group["labels"][product_id] = label
    rng = random.Random(args.seed)
    keys = sorted(groups)
    rng.shuffle(keys)
    eligible = [
        key
        for key in keys
        if key not in conflicts
        and len(groups[key]["labels"]) >= 2
        and any(label != "I" for label in groups[key]["labels"].values())
    ]
    # A deterministic reserve avoids reading the complete multi-million-product catalog
    # into RAM. Selection does not depend on model outputs or test performance.
    reserve_count = min(
        len(eligible), 2 * (args.train + args.validation + args.holdout)
    )
    reserve = eligible[:reserve_count]
    needed = {identifier for key in reserve for identifier in groups[key]["labels"]}
    products: dict[str, dict] = {}
    source_product_rows = pq.ParquetFile(
        RAW / "shopping_queries_dataset_products.parquet"
    ).metadata.num_rows
    print(
        json.dumps(
            {
                "stage": "select-products",
                "source_train_pairs": len(records),
                "query_groups": len(groups),
                "required_products": len(needed),
            }
        ),
        flush=True,
    )
    for batch in pq.ParquetFile(
        RAW / "shopping_queries_dataset_products.parquet"
    ).iter_batches(batch_size=8192):
        for row in batch.to_pylist():
            identifier = f"{row['product_locale']}:{row['product_id']}"
            if identifier not in needed:
                continue
            title = clean(row.get("product_title"))
            if not title:
                continue
            brand, color = (
                clean(row.get("product_brand")),
                clean(row.get("product_color")),
            )
            bullet = clean(row.get("product_bullet_point"))
            description = clean(row.get("product_description"))
            text = "\n".join(
                value
                for value in [
                    title,
                    f"Brand: {brand}" if brand else "",
                    f"Color: {color}" if color else "",
                    bullet,
                    description,
                ]
                if value
            )
            products[identifier] = {
                "id": identifier,
                "text": text,
                "title": title,
                "brand": brand,
                "color": color,
                "bulletPoints": bullet,
                "description": description,
                "locale": "us",
                "language": "en",
                "productId": row["product_id"],
            }
    usable: list[str] = []
    missing_products = 0
    input_conflicts = 0
    for key in reserve:
        labels = groups[key]["labels"]
        if not set(labels).issubset(products):
            missing_products += 1
            continue
        seen_text: dict[str, str] = {}
        inconsistent = False
        for identifier, label in labels.items():
            signature = normalized(products[identifier]["text"])
            if signature in seen_text and seen_text[signature] != label:
                inconsistent = True
            seen_text[signature] = label
        if inconsistent:
            input_conflicts += 1
        else:
            usable.append(key)
    validation_keys = usable[: args.validation]
    holdout_keys = usable[args.validation : args.validation + args.holdout]
    training_pool = usable[args.validation + args.holdout :]
    training_eligible = [
        key
        for key in training_pool
        if {"E", "I"}.issubset(groups[key]["labels"].values())
    ]
    train_keys = training_eligible[: args.train]
    if (
        len(train_keys) != args.train
        or len(validation_keys) != args.validation
        or len(holdout_keys) != args.holdout
    ):
        raise ValueError(
            "Insufficient queries after explicit filtering; adjust sample counts/version"
        )
    selections = {
        "train": train_keys,
        "validation": validation_keys,
        "test": holdout_keys,
    }
    rows: list[dict] = []
    holdout: list[dict] = []
    split_products: dict[str, set[str]] = {}
    labels_by_split = {}
    no_exact = {}
    candidate_statistics = {}
    merged_query_groups = {}
    for split, chosen in selections.items():
        split_products[split] = set()
        counts: Counter = Counter()
        no_exact[split] = 0
        sizes = [len(groups[key]["labels"]) for key in chosen]
        candidate_statistics[split] = {
            "min": min(sizes),
            "mean": statistics.mean(sizes),
            "median": statistics.median(sizes),
            "max": max(sizes),
            "over_40": sum(size > 40 for size in sizes),
        }
        merged_query_groups[split] = sum(
            len(groups[key]["query_ids"]) > 1 for key in chosen
        )
        for key in chosen:
            group = groups[key]
            identifier = f"esci-us-query:{min(group['query_ids'])}"
            positives = sorted(
                did for did, label in group["labels"].items() if label == "E"
            )
            if not positives:
                no_exact[split] += 1
            candidates = [
                {"document_id": did, "label": label, "gain": GAINS[label]}
                for did, label in sorted(group["labels"].items())
            ]
            row = {
                "id": identifier,
                "query": group["query"],
                "positive_id": positives[0] if positives else None,
                "positive_ids": positives,
                "split": split,
                "source_group": "normalized-query:"
                + hashlib.sha256(key.encode()).hexdigest(),
                "source_query_ids": sorted(group["query_ids"]),
                "label_status": "publisher-human-annotated-not-project-reviewed",
                "candidate_ids": [item["document_id"] for item in candidates],
                "candidates": candidates,
                "negative_ids": [
                    item["document_id"] for item in candidates if item["label"] == "I"
                ],
                "excluded_negative_ids": [
                    item["document_id"] for item in candidates if item["label"] != "I"
                ],
                "language": "en",
            }
            counts.update(group["labels"].values())
            split_products[split].update(group["labels"])
            (holdout if split == "test" else rows).append(row)
        labels_by_split[split] = dict(counts)
    # Held-out product metadata may be in the known catalog (warm-product task), but its
    # query/relevance labels are saved separately and are not part of the trainer input.
    all_ids = set.union(*split_products.values())
    documents = [products[identifier] for identifier in sorted(all_ids)]
    output.mkdir(parents=True, exist_ok=True)
    hashes = {
        "queries.jsonl": write_jsonl(output / "queries.jsonl", rows),
        "corpus.jsonl": write_jsonl(output / "corpus.jsonl", documents),
    }
    extra_hashes = {
        "queries-test.sealed.jsonl": write_jsonl(
            output / "queries-test.sealed.jsonl", holdout
        )
    }
    demo = make_demo(products, split_products["train"], args.seed)
    extra_hashes["products.demo.jsonl"] = write_jsonl(
        output / "products.demo.jsonl", demo
    )
    for name in ("LICENSE", "NOTICE"):
        shutil.copyfile(RAW / name, output / name)
        extra_hashes[name] = digest(output / name)
    manifest = {
        "dataset_kind": "real-product-english-candidate-ranking-development",
        "dataset_id": "amazon-science/esci-data",
        "revision": REVISION,
        "language": "en",
        "locale": "us",
        "license": "Apache-2.0",
        "license_url": f"{SOURCE}/blob/{REVISION}/LICENSE",
        "notice_url": f"{SOURCE}/blob/{REVISION}/NOTICE",
        "prepared_at": datetime.now(timezone.utc).isoformat(),
        "seed": args.seed,
        "sources": sources,
        "output_sha256": hashes,
        "additional_sha256": extra_hashes,
        "demo_selection": "Seeded uniform sample of up to 500 training-candidate products; independent of model scores and evaluation queries.",
        "counts": {
            "official_train_us_small_pairs": len(records),
            "source_product_rows": source_product_rows,
            "normalized_query_groups": len(groups),
            "query_label_conflict_groups": len(conflicts),
            "eligible_groups": len(eligible),
            "reserve_groups": len(reserve),
            "missing_product_groups": missing_products,
            "identical_input_conflict_groups": input_conflicts,
            "train_without_e_and_i_filtered_in_reserve": len(training_pool)
            - len(training_eligible),
            "train": len(train_keys),
            "validation": len(validation_keys),
            "sealed_test": len(holdout_keys),
            "candidate_corpus": len(documents),
            "demo_products": len(demo),
            "no_exact_queries": no_exact,
            "label_counts": labels_by_split,
            "candidates_per_query": candidate_statistics,
            "merged_source_query_groups": merged_query_groups,
        },
        "overlap": {
            "train_validation_query_groups": len(
                set(train_keys) & set(validation_keys)
            ),
            "train_test_query_groups": len(set(train_keys) & set(holdout_keys)),
            "validation_test_query_groups": len(
                set(validation_keys) & set(holdout_keys)
            ),
            "train_validation_products": len(
                split_products["train"] & split_products["validation"]
            ),
            "train_test_products": len(
                split_products["train"] & split_products["test"]
            ),
            "warm_product_note": "Shared catalog products are allowed; this is new-query/warm-product evaluation, not unseen-product generalization.",
        },
        "split_protocol": "Official US small_version=1 train only; normalized query groups disjoint. Local validation and sealed holdout chosen before filtering train to E+I queries. No official test labels used for training, mining or selection.",
        "task_protocol": "Rank each query's complete released labeled candidate list, NOT the union corpus. Official label gains E=1,S=0.1,C=0.01,I=0; report linear-gain nDCG@10. Exact Recall/MRR use E-positive subset and publish its denominator. No-E queries remain in graded metrics.",
        "training_negative_constraint": "Only a query's publisher-labeled I candidates are negatives. E positives all preserved; S/C and unknown cross-query docs are not negative examples. Product catalog metadata alone is not a QA label.",
        "transformations": [
            "US English original texts retained",
            "HTML tags removed, HTML entities unescaped, whitespace normalized",
            "Query grouping uses NFKC/casefold/alphanumeric tokens with token boundaries retained; original query text retained",
            "Same normalized query group merges source qids and unions their labeled candidates; resulting candidate lists can exceed the original query maximum",
            "Same normalized product input with conflicting labels causes entire query group exclusion",
            "No synthetic question generation, translation, prices, stock, images, reviews or personal user IDs added",
        ],
        "limitations": [
            "Development subset, not full official ESCI leaderboard benchmark",
            "Real product search relevance, not customer-service answer correctness",
            "English evaluation independent of Chinese FAQ",
            "Historical product metadata, no current price/inventory verification",
            "Product variants and semantic query near-duplicates are not fully eliminated",
            "Publisher manual annotations not independently human-reviewed by this project",
            "Official examples raw file includes train and test; processing predicate uses only train",
            "Local sealed holdout must remain unopened by training until model selection freezes",
        ],
    }
    (output / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    (ROOT / "data/sources" / f"{output.name}.manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(json.dumps(manifest["counts"], ensure_ascii=False), flush=True)
    print(json.dumps(manifest["overlap"]), flush=True)


if __name__ == "__main__":
    main()
