"""BM25 reranking of every officially judged test pair in one Amazon locale, including large-only rows."""

from __future__ import annotations

import argparse
import json
import math
import platform
import time
from collections import Counter, defaultdict
from pathlib import Path

import numpy as np
import pyarrow as pa
import pyarrow.dataset as ds
import pyarrow.parquet as pq

from data.sources.prepare_esci_products import FILES, RAW, REVISION, clean, digest
from .product_ranking import GAINS, graded_metrics, words


EXPERIMENT = Path("experiments/esci-us-official-full-v1")


def product_text(row: dict) -> str:
    title, brand, color, bullets, description = (
        clean(row["product_" + name])
        for name in ("title", "brand", "color", "bullet_point", "description")
    )
    return "\n".join(
        field
        for field in (
            title,
            "Brand: " + brand if brand else "",
            "Color: " + color if color else "",
            bullets,
            description,
        )
        if field
    )


def frequencies(
    products: Path,
    locale: str,
    candidate_terms: dict[str, set[str]],
    vocabulary: set[str],
) -> tuple[dict[str, tuple[int, dict[str, int]]], Counter]:
    """Keep only DFs needed by some query and TFs used by this product's queries."""
    frequencies_by_asin = {}
    document_frequencies = Counter()
    dataset = ds.dataset(products)
    columns = [
        "product_id",
        "product_title",
        "product_brand",
        "product_color",
        "product_bullet_point",
        "product_description",
    ]
    for batch in dataset.to_batches(
        columns=columns,
        filter=ds.field("product_locale") == locale,
        batch_size=4096,
        batch_readahead=1,
        fragment_readahead=1,
        use_threads=False,
    ):
        needed = [
            i
            for i, asin in enumerate(batch["product_id"].to_pylist())
            if asin in candidate_terms
        ]
        for row in batch.take(pa.array(needed, type=pa.int32())).to_pylist():
            asin = row["product_id"]
            if asin in frequencies_by_asin:
                raise ValueError(f"Duplicate catalog row for {asin}")
            tokens = words(product_text(row))
            counts = Counter(tokens)
            document_frequencies.update(vocabulary.intersection(counts))
            frequencies_by_asin[asin] = (
                len(tokens),
                {
                    term: counts[term]
                    for term in candidate_terms[asin]
                    if term in counts
                },
            )
    if candidate_terms.keys() != frequencies_by_asin.keys():
        raise ValueError("Products missing from the source catalog")
    return frequencies_by_asin, document_frequencies


def summarized(group_values: list[dict]) -> dict:
    ndcg_values = [v["ndcg@10"] for v in group_values if v["ndcg@10"] is not None]
    exact_values = [
        v["exact_hit@1"] for v in group_values if v["exact_hit@1"] is not None
    ]
    metrics = {}
    for name in [
        "ndcg@10",
        "ndcg_full",
        "exact_hit@1",
        "exact_recall@1",
        "exact_recall@5",
        "exact_mrr@10",
    ]:
        values = [v[name] for v in group_values if v[name] is not None]
        metrics[name] = math.fsum(values) / len(values) if values else None
    return {
        **metrics,
        "query_count": len(group_values),
        "eligible_ndcg_queries": len(ndcg_values),
        "zero_idcg_queries": len(group_values) - len(ndcg_values),
        "eligible_exact_queries": len(exact_values),
        "without_exact_queries": len(group_values) - len(exact_values),
        "exact_hits_at_1": int(sum(exact_values)),
        "exact_hit@1_zero_for_no_exact": sum(exact_values) / len(group_values),
        "ndcg@10_zero_for_zero_idcg": math.fsum(ndcg_values) / len(group_values),
    }


def group_metrics(asins: list[str], grades: list[str]) -> dict:
    labels = dict(zip(asins, grades, strict=True))
    if len(labels) != len(asins):
        raise ValueError("Duplicate product within a query")
    if not any(GAINS[label] for label in labels.values()):
        return dict.fromkeys(
            [
                "ndcg@10",
                "ndcg_full",
                "exact_hit@1",
                "exact_recall@1",
                "exact_recall@5",
                "exact_mrr@10",
            ]
        )
    return graded_metrics(
        [
            {
                "relevance_labels": labels,
                "top_results": [{"document_id": asin} for asin in asins],
            }
        ]
    )


def run(output: Path, locale: str) -> None:
    if output.exists() and any(output.iterdir()):
        raise FileExistsError(f"Use a new output directory: {output}")
    output.mkdir(parents=True, exist_ok=True)
    started = time.perf_counter()
    for filename, (sha, _) in FILES.items():
        if digest(RAW / filename) != sha:
            raise ValueError(f"Source checksum mismatch: {filename}")

    examples = ds.dataset(RAW / "shopping_queries_dataset_examples.parquet")
    pairs = examples.to_table(
        filter=(ds.field("product_locale") == locale) & (ds.field("split") == "test"),
        columns=[
            "example_id",
            "query_id",
            "query",
            "product_id",
            "esci_label",
            "small_version",
        ],
    )
    if any(col.null_count for col in pairs.columns) or len(
        pairs["example_id"].unique()
    ) != len(pairs):
        raise ValueError("Incomplete fields or duplicate example IDs")
    queries = (
        pairs.select(["query_id", "query"])
        .group_by(["query_id", "query"])
        .aggregate([])
    )
    if len(queries["query_id"].unique()) != len(queries):
        raise ValueError("Inconsistent query text")
    terms = {
        row["query_id"]: sorted(set(words(clean(row["query"]))))
        for row in queries.to_pylist()
    }
    pairs = pairs.drop(["query"])
    qids = pairs["query_id"].to_numpy()
    asins = pairs["product_id"].to_pylist()
    candidate_terms = defaultdict(set)
    for qid, asin in zip(qids, asins, strict=True):
        candidate_terms[asin].update(terms[qid])
    print(
        f"Reading {len(candidate_terms)} products for {len(pairs)} examples", flush=True
    )
    vocab = {term for query in terms.values() for term in query}
    documents, df = frequencies(
        RAW / "shopping_queries_dataset_products.parquet",
        locale,
        candidate_terms,
        vocab,
    )
    del candidate_terms
    n = len(documents)
    average = sum(length for length, _ in documents.values()) / n
    idf = {
        term: math.log(1 + (n - freq + 0.5) / (freq + 0.5)) for term, freq in df.items()
    }
    scores = []
    for qid, asin in zip(qids, asins, strict=True):
        length, counts = documents[asin]
        normalization = 1.2 * (0.25 + 0.75 * length / average)
        scores.append(
            sum(
                idf[term] * counts[term] * 2.2 / (counts[term] + normalization)
                for term in terms[qid]
                if term in counts
            )
        )
    del documents
    pairs = pairs.append_column("score", pa.array(scores, type=pa.float64())).sort_by(
        [
            ("query_id", "ascending"),
            ("score", "descending"),
            ("product_id", "ascending"),
        ]
    )
    qids = pairs["query_id"].to_numpy()
    boundaries = np.r_[0, np.flatnonzero(qids[1:] != qids[:-1]) + 1, len(qids)]
    ranks = np.zeros(len(qids), dtype=np.int32)
    asins = pairs["product_id"].to_pylist()
    grades = pairs["esci_label"].to_pylist()
    groups, heterogeneous = [], []
    no_matching_token = 0
    sorted_scores = pairs["score"].to_numpy()
    for start, end in zip(boundaries[:-1], boundaries[1:], strict=True):
        ranks[start:end] = np.arange(1, end - start + 1)
        no_matching_token += int(sorted_scores[start] == 0.0)
        group_grades = grades[start:end]
        values = group_metrics(asins[start:end], group_grades)
        groups.append(values)
        if len(set(group_grades)) > 1:
            heterogeneous.append(values)
    pairs = pairs.append_column("rank", pa.array(ranks))
    result = summarized(groups)
    result["queries_with_multiple_label_grades"] = summarized(heterogeneous)
    result["queries_empty_after_tokenization"] = sum(
        not toks for toks in terms.values()
    )
    result["queries_with_all_candidate_scores_zero"] = no_matching_token
    result["pair_count"] = len(pairs)
    result["distinct_products"] = n
    result["small_version_pair_count"] = int(pairs["small_version"].to_numpy().sum())

    predictions = output / "predictions.parquet"
    pq.write_table(pairs, predictions, compression="zstd")
    if pq.ParquetFile(predictions).metadata.num_rows != len(pairs):
        raise ValueError("Written pair count differs from official split")
    result_path = output / "metrics.json"
    result_path.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    manifest = {
        "method": "bm25-word",
        "revision": REVISION,
        "locale": locale,
        "scope": f"All official {locale.upper()} test judgments grouped by official query_id. No small_version filter.",
        "ranking": "Within official judged candidates. Tie break by ascending ASIN.",
        "text": "Cleaned title, optional Brand/Color lines, bullet points and description in project order.",
        "parameters": {
            "k1": 1.2,
            "b": 0.75,
            "tokenizer": "casefold then [a-z0-9]+",
            "unique_query_terms": True,
        },
        "idf_corpus": "All distinct products judged for at least one query in this evaluation. Only unlabelled product text enters document frequencies and mean length.",
        "idf_documents": n,
        "mean_document_length": average,
        "gains": GAINS,
        "denominators": "Primary nDCG uses all positive-IDCG groups. Exact metrics use all groups with at least one E. All-query zero-filled alternatives and counts also provided.",
        "source_files_sha256": {name: sha for name, (sha, _) in FILES.items()},
        "code_sha256": {
            path.name: digest(path)
            for path in (
                Path(__file__),
                Path(__file__).with_name("product_ranking.py"),
                Path("data/sources/prepare_esci_products.py"),
            )
        },
        "output_sha256": {
            predictions.name: digest(predictions),
            result_path.name: digest(result_path),
        },
        "python": platform.python_version(),
        "pyarrow": pa.__version__,
        "seconds": time.perf_counter() - started,
    }
    (output / "manifest.json").write_text(
        json.dumps(manifest, indent=2) + "\n", encoding="utf-8"
    )
    print(json.dumps(result, indent=2), flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--locale", choices=("us", "es", "jp"), default="us")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    directory = (
        EXPERIMENT if args.locale == "us" else EXPERIMENT / f"transfer-{args.locale}"
    )
    run(args.output or directory / "bm25", args.locale)
