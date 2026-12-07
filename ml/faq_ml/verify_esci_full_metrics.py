"""Recompute nDCG@10 and first-Exact hits from source labels and complete saved rankings."""

import argparse
import gzip
import json
import math
import sqlite3
from collections import defaultdict
from collections.abc import Iterable
from contextlib import closing
from itertools import groupby
from pathlib import Path

from .build_esci_test_browser import MARKETS, attach_predictions

GAINS = {"E": 1.0, "S": 0.1, "C": 0.01, "I": 0.0}
DISCOUNTS = [1 / math.log2(i + 2) for i in range(10)]
COLD = Path(
    "experiments/generalization-esci-us-cold-v1/first-run/bge-en-finetune-esci-us-s42.jsonl.gz"
)


def grade(labels: Iterable[str]) -> float:
    return sum(GAINS[label] * weight for label, weight in zip(labels, DISCOUNTS))


def summarize(database: Path, experiment: Path, output: Path) -> None:
    with gzip.open(COLD, "rt", encoding="utf-8") as stream:
        prior = {qid for line in stream for qid in json.loads(line)["source_query_ids"]}
    audit = json.loads(
        (experiment / "audit/population.json").read_text(encoding="utf-8")
    )
    split_rows = audit["prior_experiment_intersections_with_us_test"]
    historical = set(prior)
    for split in split_rows["splits"].values():
        historical.update(split["test_query_ids_matching_a_local_normalized_query"])
    results = {}
    with closing(
        sqlite3.connect(database.resolve().as_uri() + "?mode=ro", uri=True)
    ) as db:
        attach_predictions(db, experiment)
        for market in MARKETS:
            buckets = defaultdict(list)
            rows = db.execute(
                """SELECT query_id, esci_label, small_version, n.rank, b.rank
                FROM judgments JOIN neural n USING(example_id) JOIN bm25 b USING(example_id)
                WHERE market=? ORDER BY query_id""",
                (market,),
            )
            for qid, group in groupby(rows, key=lambda row: row[0]):
                pair_rows = list(group)
                subsets = {"full": pair_rows, "task1": [r for r in pair_rows if r[2]]}
                if len({r[1] for r in pair_rows}) > 1:
                    subsets["mixed_grades"] = pair_rows
                if market == "us" and qid not in historical:
                    subsets["excluding_prior_queries"] = pair_rows
                for subset, items in subsets.items():
                    if not items:
                        continue
                    ideal_labels = sorted(
                        (r[1] for r in items), key=GAINS.get, reverse=True
                    )
                    ideal = grade(ideal_labels)
                    for method, idx in (("neural", 3), ("bm25", 4)):
                        ranked = [r[1] for r in sorted(items, key=lambda r: r[idx])]
                        buckets[subset, method].append(
                            (
                                grade(ranked) / ideal if ideal else None,
                                ranked[0] == "E" if "E" in ideal_labels else None,
                                len(items),
                            )
                        )
            locale = {}
            for (subset, method), entries in buckets.items():
                grades = [r[0] for r in entries if r[0] is not None]
                hits = [r[1] for r in entries if r[1] is not None]
                locale.setdefault(subset, {})[method] = {
                    "queries": len(entries),
                    "judgments": sum(r[2] for r in entries),
                    "positive_ideal": len(grades),
                    "ndcg_at_10": math.fsum(grades) / len(grades),
                    "exact_eligible": len(hits),
                    "first_exact_count": sum(hits),
                    "first_exact_rate": sum(hits) / len(hits),
                }
            results[market] = locale
    with output.open("x", encoding="utf-8") as f:
        json.dump(results, f, indent=2, ensure_ascii=False)
        f.write("\n")


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--database", type=Path, required=True)
    cli.add_argument(
        "--experiment", type=Path, default=Path("experiments/esci-us-official-full-v1")
    )
    cli.add_argument("--output", type=Path, required=True)
    args = cli.parse_args()
    summarize(args.database, args.experiment, args.output)
