"""Independent ESCI structural audit; never computes sealed-test model scores."""

from __future__ import annotations

import hashlib
import html
import json
import re
import statistics
import unicodedata
from collections import Counter
from pathlib import Path

import pyarrow.dataset as ds

ROOT = Path(__file__).resolve().parents[2]
GAINS = {"E": 1.0, "S": 0.1, "C": 0.01, "I": 0.0}


def read_rows(path: Path) -> list[dict]:
    with path.open(encoding="utf-8-sig") as handle:
        return [json.loads(line) for line in handle if line.strip()]


def digest(path: Path) -> str:
    value = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            value.update(chunk)
    return value.hexdigest()


def normalized(text: str) -> str:
    return " ".join(
        re.findall(r"[^\W_]+", unicodedata.normalize("NFKC", text).casefold())
    )


def cleaned(text: str) -> str:
    return " ".join(re.sub(r"<[^>]+>", " ", html.unescape(text)).split())


def main() -> None:
    directory = ROOT / "data/processed/esci-us-products-v1"
    manifest = json.loads((directory / "manifest.json").read_text(encoding="utf-8-sig"))
    rows = read_rows(directory / "queries.jsonl")
    documents = read_rows(directory / "corpus.jsonl")
    corpus = {row["id"]: row for row in documents}
    hashes = {**manifest["output_sha256"], **manifest["additional_sha256"]}
    checks = {
        "all_published_output_hashes_match": all(
            digest(directory / name) == value for name, value in hashes.items()
        ),
        "raw_hashes_match": all(
            digest(ROOT / source["path"]) == source["sha256"]
            for source in manifest["sources"]
        ),
        "unique_query_ids": len({row["id"] for row in rows}) == len(rows),
        "unique_document_ids": len(corpus) == len(documents),
        "no_test_rows_in_trainer_file": all(
            row["split"] in {"train", "validation"} for row in rows
        ),
        "all_products_us": all(
            row["id"] == "us:" + row["productId"] and row["locale"] == "us"
            for row in documents
        ),
        "all_products_title_and_text_nonempty": all(
            row["title"].strip() and row["text"].strip() for row in documents
        ),
        "decimal_size_not_collapsed": normalized("1.5 inch") != normalized("15 inch"),
    }
    invalid, source_mismatches = [], []
    split_stats = {}
    groups = {}
    split_products = {}
    split_queries = {}
    for split in ("train", "validation"):
        subset = [row for row in rows if row["split"] == split]
        candidate_counts = []
        labels_counter = Counter()
        split_products[split] = set()
        split_queries[split] = {normalized(row["query"]) for row in subset}
        groups[split] = {row["source_group"] for row in subset}
        for row in subset:
            candidates = row["candidates"]
            labels = {entry["document_id"]: entry["label"] for entry in candidates}
            exacts = {key for key, value in labels.items() if value == "E"}
            negatives = {key for key, value in labels.items() if value == "I"}
            valid = (
                len(labels) == len(candidates)
                and set(labels) <= corpus.keys()
                and set(row["candidate_ids"]) == set(labels)
                and set(labels.values()) <= GAINS.keys()
                and any(value != "I" for value in labels.values())
                and set(row["positive_ids"]) == exacts
                and set(row["negative_ids"]) == negatives
                and set(row["excluded_negative_ids"]) == set(labels) - negatives
                and all(entry["gain"] == GAINS[entry["label"]] for entry in candidates)
                and (
                    row["positive_id"] in exacts
                    if exacts
                    else row["positive_id"] is None
                )
                and (split != "train" or (exacts and negatives))
            )
            if not valid:
                invalid.append(row["id"])
            candidate_counts.append(len(labels))
            labels_counter.update(labels.values())
            split_products[split].update(labels)
        split_stats[split] = {
            "queries": len(subset),
            "products": len(split_products[split]),
            "candidate_count": {
                "min": min(candidate_counts),
                "mean": statistics.mean(candidate_counts),
                "median": statistics.median(candidate_counts),
                "max": max(candidate_counts),
                "over_40": sum(count > 40 for count in candidate_counts),
            },
            "label_counts": dict(labels_counter),
            "no_exact_queries": sum(not row["positive_ids"] for row in subset),
            "multi_exact_queries": sum(len(row["positive_ids"]) > 1 for row in subset),
            "merged_source_query_groups": sum(
                len(row["source_query_ids"]) > 1 for row in subset
            ),
        }

    # Parse only structural split identifiers from the local sealed file. Query text,
    # relevance labels, and scores are not retained, inspected, or passed to training.
    sealed_ids, sealed_groups = set(), set()
    with (directory / "queries-test.sealed.jsonl").open(encoding="utf-8") as handle:
        for line in handle:
            identifier = re.search(r'"id":\s*"([^"]+)"', line)
            group = re.search(r'"source_group":\s*"([^"]+)"', line)
            if identifier is None or group is None:
                raise ValueError("Sealed structural identifier missing")
            sealed_ids.add(identifier.group(1))
            sealed_groups.add(group.group(1))

    # Reconstruct selected train/dev labels directly from the publisher's official
    # train-only predicate, independent of the processed source_group strings.
    source_path = ROOT / manifest["sources"][0]["path"]
    source = (
        ds.dataset(source_path)
        .to_table(
            filter=(ds.field("split") == "train")
            & (ds.field("product_locale") == "us")
            & (ds.field("small_version") == 1),
            columns=["query_id", "query", "product_id", "esci_label"],
        )
        .to_pylist()
    )
    needed_queries = set.union(*split_queries.values())
    raw_groups = {}
    for item in source:
        key = normalized(cleaned(item["query"]))
        if key not in needed_queries:
            continue
        group = raw_groups.setdefault(key, {"ids": set(), "labels": {}})
        group["ids"].add(int(item["query_id"]))
        group["labels"]["us:" + item["product_id"]] = item["esci_label"]
    for row in rows:
        group = raw_groups.get(normalized(row["query"]))
        if (
            not group
            or group["ids"] != set(row["source_query_ids"])
            or group["labels"]
            != {entry["document_id"]: entry["label"] for entry in row["candidates"]}
        ):
            source_mismatches.append(row["id"])

    title_sets = {
        split: {normalized(corpus[key]["title"]) for key in keys}
        for split, keys in split_products.items()
    }
    counts = Counter(normalized(row["title"]) for row in documents)
    result = {
        "dataset": "esci-us-products-v1",
        "revision": manifest["revision"],
        "audit_script": "work/review/audit_esci.py",
        "checks": checks,
        "invalid_train_validation_queries": invalid,
        "publisher_train_label_mismatches": source_mismatches,
        "official_test_labels_used": False,
        "sealed_test_model_evaluation": False,
        "sealed_structural_ids_only": {
            "query_ids": len(sealed_ids),
            "source_groups": len(sealed_groups),
        },
        "corpus_documents": len(corpus),
        "split_stats": split_stats,
        "overlap": {
            "train_validation_normalized_queries": len(
                split_queries["train"] & split_queries["validation"]
            ),
            "train_validation_source_groups": len(
                groups["train"] & groups["validation"]
            ),
            "train_sealed_source_groups": len(groups["train"] & sealed_groups),
            "validation_sealed_source_groups": len(
                groups["validation"] & sealed_groups
            ),
            "train_validation_products": len(
                split_products["train"] & split_products["validation"]
            ),
            "train_validation_normalized_titles": len(
                title_sets["train"] & title_sets["validation"]
            ),
        },
        "catalog_normalized_title_duplicate_groups": sum(
            value > 1 for value in counts.values()
        ),
        "catalog_normalized_title_duplicate_documents": sum(
            value for value in counts.values() if value > 1
        ),
        "missing_brand": sum(not row["brand"] for row in documents),
        "missing_color": sum(not row["color"] for row in documents),
        "missing_description": sum(not row["description"] for row in documents),
        "output_sha256": {
            name: digest(directory / name) for name in manifest["output_sha256"]
        },
    }
    (ROOT / "work/review/esci-data-audit.json").write_text(
        json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
