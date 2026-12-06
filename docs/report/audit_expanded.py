"""Independent, read-only expanded WebFAQ integrity and isolation audit."""

from __future__ import annotations

import hashlib
import json
import unicodedata
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def read_rows(path: Path) -> list[dict]:
    with path.open(encoding="utf-8-sig") as handle:
        return [json.loads(line) for line in handle if line.strip()]


def normalize(value: str) -> str:
    return "".join(
        ch for ch in unicodedata.normalize("NFKC", value).lower() if ch.isalnum()
    )


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def audit() -> dict:
    directory = ROOT / "data/processed/webfaq-expanded-v1"
    old_directory = ROOT / "data/processed/webfaq-probe"
    manifest = json.loads((directory / "manifest.json").read_text(encoding="utf-8-sig"))
    rows = read_rows(directory / "queries.jsonl")
    documents = read_rows(directory / "corpus.jsonl")
    corpus = {row["id"]: row["text"] for row in documents}
    old_rows = read_rows(old_directory / "queries.jsonl")
    old_docs = read_rows(old_directory / "corpus.jsonl")
    splits = {
        name: [row for row in rows if row["split"] == name]
        for name in ("train", "validation", "test")
    }
    checks = {
        "output_hash_match": all(
            sha256(directory / name) == expected
            for name, expected in manifest["output_sha256"].items()
        ),
        "document_id_unique": len(corpus) == len(documents),
        "query_id_unique": len({row["id"] for row in rows}) == len(rows),
        "all_positive_ids_present": all(row["positive_id"] in corpus for row in rows),
    }
    cross = {}
    for label, getter in {
        "query_id": lambda row: row["id"],
        "positive_id": lambda row: row["positive_id"],
        "source_group": lambda row: row["source_group"],
        "normalized_query": lambda row: normalize(row["query"]),
        "normalized_positive": lambda row: normalize(corpus[row["positive_id"]]),
    }.items():
        left = {getter(row) for row in splits["train"]}
        right = {getter(row) for row in splits["validation"]}
        cross[label] = len(left & right)
    old_overlap = {
        "candidate_document_id": len(set(corpus) & {row["id"] for row in old_docs}),
        "normalized_candidate_text": len(
            {normalize(value) for value in corpus.values()}
            & {normalize(row["text"]) for row in old_docs}
        ),
        "normalized_query": len(
            {normalize(row["query"]) for row in rows}
            & {normalize(row["query"]) for row in old_rows}
        ),
    }

    # Reconstruct duplicate components from publisher train files independently;
    # do not trust the new source_group strings or read official test labels.
    raw = ROOT / "data/raw/webfaq-retrieval" / manifest["revision"]
    raw_corpus = {
        str(row["_id"]): row["text"] for row in read_rows(raw / "zho/corpus.jsonl")
    }
    raw_queries = {
        str(row["_id"]): row["text"]
        for row in read_rows(raw / "zho/queries-train.jsonl")
    }
    qrels = read_rows(raw / "zho/qrels-train.jsonl")
    parent = {}

    def find(key: str) -> str:
        parent.setdefault(key, key)
        while parent[key] != key:
            parent[key] = parent[parent[key]]
            key = parent[key]
        return key

    def union(left: str, right: str) -> None:
        left, right = find(left), find(right)
        if left != right:
            parent[max(left, right)] = min(left, right)

    first_questions, first_answers = {}, {}
    raw_positive_pairs = set()
    for row in qrels:
        if float(row["score"]) <= 0:
            continue
        qid, did = str(row["query-id"]), str(row["corpus-id"])
        raw_positive_pairs.add((qid, did))
        union(did, first_questions.setdefault(normalize(raw_queries[qid]), did))
        union(did, first_answers.setdefault(normalize(raw_corpus[did]), did))
    new_components = {find(did) for did in corpus}
    old_components = {find(row["id"]) for row in old_docs}
    old_overlap["independently_rebuilt_duplicate_component"] = len(
        new_components & old_components
    )
    checks["all_pairs_from_publisher_train"] = all(
        (row["id"], row["positive_id"]) in raw_positive_pairs for row in rows
    )
    checks["one_new_document_per_component"] = len(new_components) == len(corpus)
    checks["raw_hash_match"] = all(
        sha256(raw / name) == expected
        for name, expected in manifest["raw_sha256"].items()
    )

    config = json.loads(
        (ROOT / "configs/scratch-modern-webfaq-expanded-s42.json").read_text(
            encoding="utf-8-sig"
        )
    )
    counts = Counter()
    for row in splits["train"]:
        counts.update(row["query"])
    for did in sorted({row["positive_id"] for row in splits["train"]}):
        counts.update(corpus[did])
    vocabulary = {ch for ch, _ in counts.most_common(config["vocab_limit"] - 4)}
    budget = config["max_length"] - 2
    input_stats = {}
    for name, subset in splits.items():
        query_texts = [row["query"] for row in subset]
        positive_texts = [corpus[row["positive_id"]] for row in subset]
        input_stats[name] = {}
        for kind, texts in (("query", query_texts), ("positive", positive_texts)):
            total = sum(map(len, texts))
            unknown = sum(ch not in vocabulary for value in texts for ch in value)
            input_stats[name][kind] = {
                "count": len(texts),
                "truncated": sum(len(text) > budget for text in texts),
                "unknown_characters": unknown,
                "characters": total,
                "unknown_fraction": unknown / total if total else None,
            }
    signatures = Counter(
        tuple(ch if ch in vocabulary else "<unk>" for ch in value[:budget])
        for value in corpus.values()
    )

    # A lexical screen, not a semantic leakage proof. Never print query contents.
    def bigrams(text: str) -> set[str]:
        value = normalize(text)
        return {value[i : i + 2] for i in range(len(value) - 1)}

    train_grams = [bigrams(row["query"]) for row in splits["train"]]
    inverted = defaultdict(set)
    for index, grams in enumerate(train_grams):
        for gram in grams:
            inverted[gram].add(index)
    near_duplicates = []
    for row in splits["validation"]:
        grams = bigrams(row["query"])
        candidates = (
            set().union(*(inverted.get(gram, set()) for gram in grams))
            if grams
            else set()
        )
        for index in candidates:
            other = train_grams[index]
            score = len(grams & other) / len(grams | other) if grams | other else 0.0
            if score >= 0.75:
                near_duplicates.append(
                    {
                        "validation_query_id": row["id"],
                        "train_query_id": splits["train"][index]["id"],
                        "jaccard": score,
                    }
                )

    return {
        "dataset": manifest["dataset_id"],
        "audit_script": "work/review/audit_expanded.py",
        "official_test_read": False,
        "counts": {
            **{key: len(value) for key, value in splits.items()},
            "corpus": len(corpus),
        },
        "checks": checks,
        "train_validation_overlap": cross,
        "old_probe_overlap": old_overlap,
        "train_vocab_characters": len(vocabulary),
        "scratch_body_character_budget": budget,
        "scratch_inputs": input_stats,
        "identical_truncated_candidate_groups": sum(
            count > 1 for count in signatures.values()
        ),
        "identical_truncated_candidate_documents": sum(
            count for count in signatures.values() if count > 1
        ),
        "lexical_near_duplicate_query_pairs_jaccard_ge_075": near_duplicates,
        "output_sha256": {
            name: sha256(directory / name) for name in manifest["output_sha256"]
        },
    }


if __name__ == "__main__":
    result = audit()
    (ROOT / "work/review/webfaq-expanded-audit.json").write_text(
        json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(json.dumps(result, ensure_ascii=True, indent=2))
