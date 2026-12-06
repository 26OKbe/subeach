"""Shared retrieval format and deterministic train-only vocabulary."""

from __future__ import annotations

import hashlib
import json
import re
import unicodedata
from collections import Counter
from pathlib import Path
from typing import Any


def normalized(text: str) -> str:
    return re.sub(r"[\W_]+", "", unicodedata.normalize("NFKC", text).casefold())


def read_jsonl(path: Path) -> list[dict[str, Any]]:
    # Iterating physical newline-delimited records preserves U+2028/U+2029
    # characters inside JSON strings; str.splitlines() would corrupt such data.
    with path.open(encoding="utf-8-sig") as stream:
        return [json.loads(line) for line in stream if line.strip()]


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def train_vocab(
    queries: list[dict[str, Any]], corpus: dict[str, str], limit: int
) -> dict[str, int]:
    """No validation text, test text, or unrelated corpus documents may enter the vocabulary."""
    counts: Counter[str] = Counter()
    training = [query for query in queries if query["split"] == "train"]
    for query in training:
        counts.update(query["query"])
    for identifier in sorted({query["positive_id"] for query in training}):
        counts.update(corpus[identifier])
    return {
        character: index + 4
        for index, (character, _) in enumerate(counts.most_common(limit - 4))
    }


def load_dataset(
    directory: Path,
) -> tuple[list[dict[str, Any]], dict[str, str], dict[str, Any]]:
    queries = read_jsonl(directory / "queries.jsonl")
    documents = read_jsonl(directory / "corpus.jsonl")
    corpus = {str(row["id"]): row["text"] for row in documents}
    if len(corpus) != len(documents):
        raise ValueError("Duplicate document IDs")
    groups: dict[str, str] = {}
    positives: dict[str, str] = {}
    texts: dict[str, str] = {}
    ids: set[str] = set()
    for row in queries:
        if row["id"] in ids or row["positive_id"] not in corpus:
            raise ValueError("Duplicate query ID or missing positive document")
        ids.add(row["id"])
        for key, tracker in [
            (row["source_group"], groups),
            (row["positive_id"], positives),
            (normalized(row["query"]), texts),
        ]:
            if key in tracker and tracker[key] != row["split"]:
                raise ValueError(
                    "Source group, positive document, or duplicate query crosses splits"
                )
            tracker[key] = row["split"]
        if row["split"] not in {"train", "validation", "test"}:
            raise ValueError("Unknown split")
    manifest = json.loads((directory / "manifest.json").read_text(encoding="utf-8-sig"))
    manifest["processed_sha256"] = {
        name: digest(directory / name) for name in ["queries.jsonl", "corpus.jsonl"]
    }
    if manifest.get("output_sha256") != manifest["processed_sha256"]:
        raise ValueError("Dataset bytes do not match the frozen manifest")
    return queries, corpus, manifest
