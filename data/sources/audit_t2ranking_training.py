"""Summarize downloaded T2 training files without exposing query text.

This is a format/coverage audit, not a train/evaluation split or a benchmark.
Development/test query and label files are never opened.
"""

from __future__ import annotations

import csv
import hashlib
import json
import statistics
import unicodedata
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
REVISION = "2a369a430a70979223f1b9a41b1919774d46b432"


def normalized(text: str) -> str:
    return " ".join(unicodedata.normalize("NFKC", text).casefold().split())


def summarize(values: list[int]) -> dict[str, float | int]:
    return {
        "min": min(values),
        "median": statistics.median(values),
        "mean": statistics.mean(values),
        "max": max(values),
        "count_equal_one": values.count(1),
    }


def main() -> None:
    raw = ROOT / "data/raw/t2ranking" / REVISION / "data"
    queries: dict[int, str] = {}
    normalized_groups: dict[str, list[int]] = defaultdict(list)
    raw_text_counts: Counter[str] = Counter()
    with (raw / "queries.train.tsv").open(encoding="utf-8", newline="") as handle:
        reader = csv.DictReader(handle, delimiter="\t", quoting=csv.QUOTE_NONE)
        if reader.fieldnames != ["qid", "text"]:
            raise ValueError("Unexpected query header")
        for row in reader:
            qid = int(row["qid"])
            if qid in queries or None in row or row["text"] is None:
                raise ValueError("Duplicate query ID or malformed TSV row")
            text = row["text"]
            queries[qid] = text
            raw_text_counts[text] += 1
            normalized_groups[normalized(text)].append(qid)
    grades: Counter[int] = Counter()
    counts: dict[int, Counter[int]] = defaultdict(Counter)
    pairs: dict[int, int] = {}
    pids: set[int] = set()
    duplicate_pairs = 0
    conflicting_pairs = 0
    dummy_values: Counter[str] = Counter()
    with (raw / "qrels.train.tsv").open(encoding="utf-8", newline="") as handle:
        reader = csv.DictReader(handle, delimiter="\t", quoting=csv.QUOTE_NONE)
        if reader.fieldnames != ["qid", "-", "pid", "rel"]:
            raise ValueError("Unexpected graded qrels header")
        for row in reader:
            qid, pid, grade = int(row["qid"]), int(row["pid"]), int(row["rel"])
            if None in row or qid not in queries or grade not in (0, 1, 2, 3):
                raise ValueError("Malformed graded qrels or unknown query/grade")
            if not 0 <= pid < 2**32 or qid < 0:
                raise ValueError("ID cannot be encoded losslessly")
            dummy_values[row["-"]] += 1
            grades[grade] += 1
            key = qid * 2**32 + pid
            if key in pairs:
                duplicate_pairs += 1
                conflicting_pairs += pairs[key] != grade
                continue
            pairs[key] = grade
            counts[qid][grade] += 1
            pids.add(pid)
    expected_retrieval = {key for key, grade in pairs.items() if grade >= 2}
    retrieval: set[int] = set()
    retrieval_rows = 0
    with (raw / "qrels.retrieval.train.tsv").open(
        encoding="utf-8", newline=""
    ) as handle:
        reader = csv.DictReader(handle, delimiter="\t", quoting=csv.QUOTE_NONE)
        if reader.fieldnames != ["qid", "pid"]:
            raise ValueError("Unexpected retrieval qrels header")
        for row in reader:
            qid, pid = int(row["qid"]), int(row["pid"])
            if None in row or qid not in queries or not 0 <= pid < 2**32:
                raise ValueError("Malformed retrieval qrels")
            retrieval_rows += 1
            retrieval.add(qid * 2**32 + pid)
    train_eligible = {
        qid for qid, count in counts.items() if count[2] + count[3] > 0 and count[0] > 0
    }
    eligible_groups = sum(
        any(qid in train_eligible for qid in qids)
        for qids in normalized_groups.values()
    )
    query_lengths = [len(text) for text in queries.values()]
    audit = {
        "status": "train-files-only-format-audit-not-a-frozen-split",
        "repository": "THUIR/T2Ranking",
        "revision": REVISION,
        "headers": {
            "queries.train.tsv": ["qid", "text"],
            "qrels.train.tsv": ["qid", "-", "pid", "rel"],
            "qrels.retrieval.train.tsv": ["qid", "pid"],
        },
        "query_rows": len(queries),
        "empty_queries": sum(not text.strip() for text in queries.values()),
        "query_codepoint_lengths": summarize(query_lengths),
        "exact_unique_query_texts": len(raw_text_counts),
        "exact_duplicate_text_groups": sum(
            count > 1 for count in raw_text_counts.values()
        ),
        "normalization": "Unicode NFKC + casefold + collapse whitespace; preserve punctuation/digits",
        "normalized_query_groups": len(normalized_groups),
        "normalized_duplicate_groups": sum(
            len(qids) > 1 for qids in normalized_groups.values()
        ),
        "normalized_duplicate_queries": sum(
            len(qids) for qids in normalized_groups.values() if len(qids) > 1
        ),
        "max_normalized_group_size": max(map(len, normalized_groups.values())),
        "graded_qrels_rows": sum(grades.values()),
        "graded_qrels_unique_pairs": len(pairs),
        "graded_qrels_duplicate_pairs": duplicate_pairs,
        "graded_qrels_conflicting_pairs": conflicting_pairs,
        "graded_qrels_dummy_column_values": dict(dummy_values),
        "grade_counts": dict(sorted(grades.items())),
        "queries_with_graded_qrels": len(counts),
        "queries_without_graded_qrels": len(queries) - len(counts),
        "unique_annotated_passages": len(pids),
        "judged_candidates_per_annotated_query": summarize(
            [sum(count.values()) for count in counts.values()]
        ),
        "queries_with_no_grade_2_or_3": sum(
            count[2] + count[3] == 0 for count in counts.values()
        ),
        "queries_with_no_grade_0": sum(count[0] == 0 for count in counts.values()),
        "queries_with_only_grade_0": sum(
            set(count) == {0} for count in counts.values()
        ),
        "queries_with_positive_and_grade_0": len(train_eligible),
        "normalized_groups_with_positive_and_grade_0": eligible_groups,
        "retrieval_qrels_rows": retrieval_rows,
        "retrieval_qrels_unique_pairs": len(retrieval),
        "retrieval_qrels_duplicate_pairs": retrieval_rows - len(retrieval),
        "retrieval_pairs_missing_from_grade_2_or_3": len(
            retrieval - expected_retrieval
        ),
        "grade_2_or_3_pairs_missing_from_retrieval": len(
            expected_retrieval - retrieval
        ),
        "official_dev_and_test_opened": False,
        "passages_opened": False,
        "near_duplicate_semantic_audit_completed": False,
        "split_created": False,
        "input_sha256": {
            name: hashlib.sha256((raw / name).read_bytes()).hexdigest()
            for name in (
                "queries.train.tsv",
                "qrels.train.tsv",
                "qrels.retrieval.train.tsv",
            )
        },
    }
    output = ROOT / "data/sources/t2ranking-training-format-audit.json"
    output.write_text(
        json.dumps(audit, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(json.dumps(audit, ensure_ascii=True))


if __name__ == "__main__":
    main()
