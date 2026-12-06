"""Freeze a small general-Chinese FAQ development probe from official train only.

This is not a reviewed ecommerce benchmark. No official test queries or qrels are read.
"""
from __future__ import annotations

import hashlib
import json
import random
import re
import unicodedata
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
REVISION = "1abff20b9ea37abeec151bd8bcfa78c31a48f9fb"
BASE = f"https://huggingface.co/datasets/PaDaS-Lab/webfaq-retrieval/resolve/{REVISION}/"
RAW = ROOT / "data" / "raw" / "webfaq-retrieval" / REVISION
OUT = ROOT / "data" / "processed" / "webfaq-probe"
SEED = 20261207
FILES = ["README.md", "zho/corpus.jsonl", "zho/queries-train.jsonl", "zho/qrels-train.jsonl"]
EXPECTED_SHA256 = {
    "README.md": "0c254e7f764673c07cdcb81c58d721264df09f25ebda791381de49cd18be465c",
    "zho/corpus.jsonl": "b765c8e8fed0e98ed22a31fb2626d1ba321211e924a4c9bd8f52a943ea61beb7",
    "zho/queries-train.jsonl": "9b2e24d8714dc20bc8b32ad8391dff3582858feff6ab055d19a0bf61e5e10e32",
    "zho/qrels-train.jsonl": "6789d1da802e1febdf11ab9da034e572b3c0dbb3e149f3146c7dc2b34d785e0d",
}


def download(relative: str) -> dict:
    path = RAW / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    if not path.exists():
        temporary = path.with_suffix(path.suffix + ".partial")
        request = urllib.request.Request(BASE + relative, headers={"User-Agent": "CourseFAQResearch/0.1"})
        with urllib.request.urlopen(request, timeout=180) as response, temporary.open("wb") as target:
            while chunk := response.read(1024 * 1024):
                target.write(chunk)
        temporary.replace(path)
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    if digest != EXPECTED_SHA256[relative]:
        raise ValueError(f"SHA256 mismatch for {relative}; preserve the file and inspect the download")
    print(f"Ready: {relative} ({path.stat().st_size} bytes)", flush=True)
    return {"path": path.relative_to(ROOT).as_posix(), "url": BASE + relative,
            "sha256": digest, "bytes": path.stat().st_size}


def normalize(text: str) -> str:
    text = unicodedata.normalize("NFKC", text).lower()
    return "".join(character for character in text if character.isalnum())


def read_jsonl(path: Path) -> list[dict]:
    with path.open(encoding="utf-8") as stream:
        return [json.loads(line) for line in stream if line.strip()]


def write_jsonl(path: Path, rows: list[dict]) -> str:
    with path.open("w", encoding="utf-8", newline="\n") as stream:
        for row in rows:
            stream.write(json.dumps(row, ensure_ascii=False) + "\n")
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main() -> None:
    with ThreadPoolExecutor(max_workers=3) as pool:
        sources = list(pool.map(download, FILES))
    corpus = {str(row["_id"]): row["text"] for row in read_jsonl(RAW / "zho/corpus.jsonl")}
    queries = {str(row["_id"]): row["text"] for row in read_jsonl(RAW / "zho/queries-train.jsonl")}
    qrels = read_jsonl(RAW / "zho/qrels-train.jsonl")
    parent: dict[str, str] = {}

    def find(item: str) -> str:
        parent.setdefault(item, item)
        while parent[item] != item:
            parent[item] = parent[parent[item]]
            item = parent[item]
        return item

    def union(a: str, b: str) -> None:
        a, b = find(a), find(b)
        if a != b:
            parent[max(a, b)] = min(a, b)

    first_question: dict[str, str] = {}
    first_answer: dict[str, str] = {}
    candidates = []
    for item in qrels:
        if float(item["score"]) <= 0:
            continue
        qid, did = str(item["query-id"]), str(item["corpus-id"])
        question, answer = queries[qid], corpus[did]
        nq, na = normalize(question), normalize(answer)
        union(did, first_question.setdefault(nq, did))
        union(did, first_answer.setdefault(na, did))
        if (5 <= len(question) <= 200 and 15 <= len(answer) <= 1500
                and len(re.findall(r"[\u4e00-\u9fff]", question)) >= 2):
            candidates.append((qid, did))

    # One query/answer per connected exact-normalized duplicate component for this probe.
    rng = random.Random(SEED)
    rng.shuffle(candidates)
    representatives = {}
    for qid, did in candidates:
        representatives.setdefault(find(did), (qid, did))
    selected = list(representatives.items())[:3000]
    if len(selected) < 3000:
        raise ValueError("Insufficient eligible independent FAQ groups")
    rows = []
    docs = []
    for index, (component, (qid, did)) in enumerate(selected):
        docs.append({"id": did, "text": corpus[did]})
        if index < 1152:
            rows.append({"id": qid, "query": queries[qid], "positive_id": did,
                         "split": "validation" if index < 128 else "train",
                         "source_group": f"answer-duplicate-component:{component}",
                         "label_status": "publisher-pair-unreviewed"})
    OUT.mkdir(parents=True, exist_ok=True)
    hashes = {"corpus.jsonl": write_jsonl(OUT / "corpus.jsonl", docs),
              "queries.jsonl": write_jsonl(OUT / "queries.jsonl", rows)}
    manifest = {
        "dataset_kind": "public-general-faq-probe", "dataset_id": "PaDaS-Lab/webfaq-retrieval",
        "revision": REVISION, "prepared_at": datetime.now(timezone.utc).isoformat(), "seed": SEED,
        "license": "CC-BY-4.0 (collection); original website terms also apply",
        "license_url": "https://huggingface.co/datasets/PaDaS-Lab/webfaq-retrieval#license",
        "sources": sources, "output_sha256": hashes,
        "counts": {"source_train_qrels": len(qrels), "source_corpus": len(corpus),
                   "eligible_unique_components": len(representatives),
                   "train": 1024, "validation": 128, "test": 0, "candidate_corpus": 3000},
        "split_protocol": "Only official training queries/qrels; duplicate question/answer connected components disjoint; one pair per component; deterministic shuffled selection.",
        "training_negative_constraint": "Only documents positive to local train queries may be mined or used as training negatives; never local validation positives or held-out candidate distractors.",
        "candidate_protocol": "All models rank all the same 3000 answer-only documents for validation. No query text appended to indexed answers.",
        "provenance_limit": "The retrieval export has no origin/url. source_group means exact-normalized duplicate component, NOT source website. Semantic near-duplicates may remain.",
        "limitations": ["General web FAQ, not ecommerce-only", "Not human-reviewed by this project", "Not an official full-corpus benchmark score", "No test set used; validation is development only", "One published positive does not exhaust all possible relevant answers", "132k FAQ pairs do not support claiming a general-purpose LLM trained from scratch"],
    }
    (OUT / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(manifest["counts"]), flush=True)


if __name__ == "__main__":
    main()
