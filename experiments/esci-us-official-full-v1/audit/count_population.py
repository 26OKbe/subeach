"""Audit the pinned official ESCI tables and intersections with prior local experiments."""

import gzip
import json
import sys
from collections import Counter, defaultdict
from pathlib import Path

import pyarrow.compute as pc
import pyarrow.parquet as pq

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))
from data.sources.prepare_esci_products import (  # noqa: E402
    FILES,
    RAW,
    REVISION,
    clean,
    digest,
    normalized,
)

PREVIOUS = ROOT / "data/processed/esci-us-products-v1"
COLD = ROOT / "experiments/generalization-esci-us-cold-v1/first-run/bm25-word.jsonl.gz"


def json_lines(path):
    opener = gzip.open if path.suffix == ".gz" else open
    with opener(path, "rt", encoding="utf8") as stream:
        for line in stream:
            yield json.loads(line)


def unique(table, column):
    return set(pc.unique(table[column]).to_pylist())


def where(table, column, value):
    return table.filter(pc.equal(table[column], value))


def query_key(query):
    return normalized(clean(query))


def overlap(official, source_records):
    qids, queries, pids = set(), set(), set()
    for row in source_records:
        qids.update(row["source_query_ids"])
        queries.add(query_key(row["query"]))
        pids.update(pid.removeprefix("us:") for pid in row["candidate_ids"])
    return {
        "local_candidates": len(pids),
        "intersection_candidate_products": len(official["products"] & pids),
        "local_official_query_ids": len(qids),
        "intersection_official_query_ids": len(official["query_ids"] & qids),
        "local_normalized_queries": len(queries),
        "intersection_normalized_queries": len(official["queries"] & queries),
        "test_query_ids_matching_a_local_normalized_query": sorted(
            qid for qid, keys in official["keys_by_id"].items() if keys & queries
        ),
    }


def count_scope(table):
    return dict(
        rows=len(table),
        query_ids=pc.count_distinct(table["query_id"]).as_py(),
        products=pc.count_distinct(table["product_id"]).as_py(),
    )


def audit():
    examples, products = [RAW / name for name in FILES]
    for path in [examples, products]:
        if digest(path) != FILES[path.name][0]:
            raise ValueError(f"Source file changed: {path}")
    data = pq.read_table(
        examples,
        columns=[
            "example_id",
            "product_locale",
            "split",
            "small_version",
            "large_version",
            "query",
            "query_id",
            "product_id",
            "esci_label",
        ],
    )
    catalog = pq.read_table(products, columns=["product_locale", "product_id"])
    result = {
        "source_revision": REVISION,
        "source_sha256": {
            path.name: FILES[path.name][0] for path in [examples, products]
        },
        "example_table_rows": len(data),
        "metadata_rows": len(catalog),
        "global_distinct_asins_without_marketplace": pc.count_distinct(
            catalog["product_id"]
        ).as_py(),
        "locales": {},
    }
    for locale in sorted(unique(data, "product_locale")):
        local = where(data, "product_locale", locale)
        catalog_ids = unique(where(catalog, "product_locale", locale), "product_id")
        counts = {
            "metadata_distinct_products": len(catalog_ids),
            "judged_products_absent_from_metadata": len(
                unique(local, "product_id") - catalog_ids
            ),
        }
        for split in ["all", "train", "test"]:
            split_rows = local if split == "all" else where(local, "split", split)
            counts[split] = {
                "full": count_scope(split_rows),
                "small_version_1": count_scope(where(split_rows, "small_version", 1)),
                "large_version_1": count_scope(where(split_rows, "large_version", 1)),
                "outside_small": count_scope(where(split_rows, "small_version", 0)),
            }
        result["locales"][locale] = counts

    us = where(data, "product_locale", "us")
    test, train = [where(us, "split", split) for split in ["test", "train"]]
    qid_keys = defaultdict(set)
    labels_by_id = defaultdict(Counter)
    judged = defaultdict(set)
    for batch in test.select(
        ["query_id", "query", "product_id", "esci_label"]
    ).to_batches():
        ids, strings, pids, labels = [column.to_pylist() for column in batch.columns]
        for qid, query, pid, label in zip(ids, strings, pids, labels):
            qid_keys[qid].add(query)
            labels_by_id[qid][label] += 1
            judged[(qid, pid)].add(label)
    exact_strings = {k: {query_key(q) for q in v} for k, v in qid_keys.items()}
    official = {
        "products": unique(test, "product_id"),
        "query_ids": set(qid_keys),
        "queries": set().union(*exact_strings.values()),
        "keys_by_id": exact_strings,
    }
    official_train_queries = {query_key(q) for q in unique(train, "query")}
    metadata = unique(where(catalog, "product_locale", "us"), "product_id")
    zero_ideal = sum(
        not (label_set.keys() - {"I"}) for label_set in labels_by_id.values()
    )
    result["us_test"] = {
        "distinct_judged_query_product_pairs": len(judged),
        "duplicate_pair_rows_beyond_first": len(test) - len(judged),
        "pairs_with_conflicting_labels": sum(
            len(labels) > 1 for labels in judged.values()
        ),
        "label_counts": dict(sorted(sum(labels_by_id.values(), Counter()).items())),
        "distinct_normalized_queries": len(official["queries"]),
        "official_query_ids_with_multiple_literal_strings": sum(
            len(s) > 1 for s in qid_keys.values()
        ),
        "queries_with_exact": sum("E" in c for c in labels_by_id.values()),
        "queries_without_exact": sum("E" not in c for c in labels_by_id.values()),
        "queries_with_zero_ideal_gain": zero_ideal,
        "queries_with_one_candidate": sum(
            sum(c.values()) == 1 for c in labels_by_id.values()
        ),
        "queries_with_one_gain_level": sum(len(c) == 1 for c in labels_by_id.values()),
        "homogeneous_queries_by_label": dict(
            Counter(next(iter(c)) for c in labels_by_id.values() if len(c) == 1)
        ),
        "distinct_example_ids": pc.count_distinct(test["example_id"]).as_py(),
        "test_asins_absent_from_metadata": len(official["products"] - metadata),
        "us_metadata_asins_without_test_judgment": len(metadata - official["products"]),
        "intersection_official_train_test_query_ids": len(
            unique(train, "query_id") & official["query_ids"]
        ),
        "intersection_official_train_test_normalized_queries": len(
            official_train_queries & official["queries"]
        ),
        "intersection_official_train_test_products": len(
            unique(train, "product_id") & official["products"]
        ),
    }
    saved_manifest = json.loads(
        (ROOT / "artifacts/bge-en-finetune-esci-us-s42/data-manifest.json").read_text(
            encoding="utf8"
        )
    )
    sources = [
        PREVIOUS / name
        for name in ["queries.jsonl", "corpus.jsonl", "queries-test.sealed.jsonl"]
    ]
    for path in sources:
        reference = {
            **saved_manifest["additional_sha256"],
            **saved_manifest["output_sha256"],
        }
        if digest(path) != reference[path.name]:
            raise ValueError(f"Local source differs from model run: {path.name}")
    local = defaultdict(list)
    for src in [sources[0], sources[2]]:
        for row in json_lines(src):
            local[row["split"]].append(row)
    local_corpus = {r["productId"] for r in json_lines(sources[1])}
    old_cold = list(json_lines(COLD))
    cold_ids = {qid for r in old_cold for qid in r["source_query_ids"]}
    cold_pairs = {
        (qid, pid.removeprefix("us:"), label)
        for r in old_cold
        for qid in r["source_query_ids"]
        for pid, label in r["relevance_labels"].items()
    }
    result["prior_experiment_intersections_with_us_test"] = {
        "saved_run_id": "bge-en-finetune-esci-us-s42",
        "training_data_source_sha256": {path.name: digest(path) for path in sources},
        "splits": {
            split: overlap(official, records)
            for split, records in sorted(local.items())
        },
        "previous_full_corpus_products": len(local_corpus),
        "previous_full_corpus_asins_in_us_test": len(
            local_corpus & official["products"]
        ),
        "cold_source_sha256": digest(COLD),
        "previous_cold_query_ids": len(cold_ids),
        "previous_cold_query_ids_present": len(cold_ids & official["query_ids"]),
        "previous_cold_pairs": len(cold_pairs),
        "previous_cold_pairs_present_with_same_label": sum(
            label in judged.get((qid, pid), set()) for qid, pid, label in cold_pairs
        ),
        "test_rows_for_previous_cold_query_ids": sum(
            sum(labels_by_id[q].values()) for q in cold_ids
        ),
    }
    return result


if __name__ == "__main__":
    output = Path(__file__).with_name("population.json")
    output.write_text(json.dumps(audit(), indent=2) + "\n", encoding="utf8")
