"""Transparent character unigram/bigram BM25 reference on the identical FAQ corpus.

This reference is not byte-for-byte equivalent to Java Lucene's CJK analyzer.
"""

from __future__ import annotations

import argparse
import json
import math
import re
import time
from collections import Counter, defaultdict
from pathlib import Path

from .retrieval_data import load_dataset
from .retrieval_metrics import ranking_metrics


def terms(text: str) -> list[str]:
    chars = re.sub(r"\s+", "", text.casefold())
    return list(chars) + [chars[index : index + 2] for index in range(len(chars) - 1)]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--dataset", type=Path, default=Path("data/processed/webfaq-probe")
    )
    parser.add_argument(
        "--output", type=Path, default=Path("experiments/runs/bm25-char-webfaq-probe")
    )
    parser.add_argument("--run-id", default="bm25-char-webfaq-probe")
    args = parser.parse_args()
    queries, corpus, manifest = load_dataset(args.dataset)
    validation = [row for row in queries if row["split"] == "validation"]
    identifiers = sorted(corpus)
    counts = [Counter(terms(corpus[key])) for key in identifiers]
    lengths = [sum(count.values()) for count in counts]
    average = sum(lengths) / len(lengths)
    index: dict[str, list[tuple[int, int]]] = defaultdict(list)
    for document, count in enumerate(counts):
        for term, frequency in count.items():
            index[term].append((document, frequency))
    predictions = []
    start = time.perf_counter()
    for query in validation:
        scores: dict[int, float] = defaultdict(float)
        for term in set(terms(query["query"])):
            postings = index.get(term, [])
            idf = math.log(
                1 + (len(corpus) - len(postings) + 0.5) / (len(postings) + 0.5)
            )
            for document, count in postings:
                scores[document] += (
                    idf
                    * count
                    * 2.2
                    / (count + 1.2 * (0.25 + 0.75 * lengths[document] / average))
                )
        ranked = sorted(
            range(len(identifiers)),
            key=lambda number: (-scores[number], identifiers[number]),
        )[:10]
        predictions.append(
            {
                "query_id": query["id"],
                "positive_id": query["positive_id"],
                "top_results": [
                    {"document_id": identifiers[number], "score": scores[number]}
                    for number in ranked
                ],
            }
        )
    result = {
        "run_id": args.run_id,
        "status": "completed-probe",
        "scope": "Public general-FAQ validation probe; character unigram+bigram BM25 reference, not identical to Java Lucene",
        "training_mode": "no-neural-training",
        "validation_examples": len(validation),
        "corpus_documents": len(corpus),
        "selected_validation": ranking_metrics(predictions),
        "elapsed_seconds": time.perf_counter() - start,
        "test_evaluated": False,
        "data_sha256": manifest["processed_sha256"],
        "hyperparameters": {"k1": 1.2, "b": 0.75},
    }
    args.output.mkdir(parents=True, exist_ok=True)
    for name, value in [
        ("result", result),
        ("predictions", predictions),
        ("data-manifest", manifest),
    ]:
        (args.output / f"{name}.json").write_text(
            json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8"
        )
    print(json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    main()
