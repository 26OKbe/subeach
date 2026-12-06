"""A separate larger development set; excludes every component in the old probe."""

from __future__ import annotations

import hashlib
import json
import random
import re
from datetime import datetime, timezone

from prepare_webfaq_probe import (
    EXPECTED_SHA256,
    FILES,
    RAW,
    REVISION,
    ROOT,
    normalize,
    read_jsonl,
    write_jsonl,
)

OUT = ROOT / "data/processed/webfaq-expanded-v1"
SEED = 20261208


def main() -> None:
    if OUT.exists():
        raise ValueError("Frozen expanded dataset already exists; choose a new version")
    for name in FILES:
        if (
            hashlib.sha256((RAW / name).read_bytes()).hexdigest()
            != EXPECTED_SHA256[name]
        ):
            raise ValueError(f"Original SHA256 mismatch: {name}")
    corpus = {
        str(row["_id"]): row["text"] for row in read_jsonl(RAW / "zho/corpus.jsonl")
    }
    queries = {
        str(row["_id"]): row["text"]
        for row in read_jsonl(RAW / "zho/queries-train.jsonl")
    }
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

    first_q, first_a, candidates = {}, {}, []
    for item in qrels:
        if float(item["score"]) <= 0:
            continue
        qid, did = str(item["query-id"]), str(item["corpus-id"])
        question, answer = queries[qid], corpus[did]
        union(did, first_q.setdefault(normalize(question), did))
        union(did, first_a.setdefault(normalize(answer), did))
        if (
            5 <= len(question) <= 200
            and 15 <= len(answer) <= 1500
            and len(re.findall(r"[\u4e00-\u9fff]", question)) >= 2
        ):
            candidates.append((qid, did))
    old_docs = read_jsonl(ROOT / "data/processed/webfaq-probe/corpus.jsonl")
    excluded = {find(row["id"]) for row in old_docs}
    random.Random(SEED).shuffle(candidates)
    representatives = {}
    for qid, did in candidates:
        component = find(did)
        if component not in excluded:
            representatives.setdefault(component, (qid, did))
    selected = list(representatives.items())[:12000]
    if len(selected) != 12000:
        raise ValueError("Insufficient unique components")
    docs, rows = [], []
    for index, (component, (qid, did)) in enumerate(selected):
        docs.append({"id": did, "text": corpus[did]})
        if index < 8704:
            rows.append(
                {
                    "id": qid,
                    "query": queries[qid],
                    "positive_id": did,
                    "split": "validation" if index < 512 else "train",
                    "source_group": f"answer-duplicate-component:{component}",
                    "label_status": "publisher-pair-unreviewed",
                }
            )
    OUT.mkdir(parents=True)
    hashes = {
        "corpus.jsonl": write_jsonl(OUT / "corpus.jsonl", docs),
        "queries.jsonl": write_jsonl(OUT / "queries.jsonl", rows),
    }
    manifest = {
        "dataset_kind": "public-general-faq-expanded-development",
        "dataset_id": "webfaq-expanded-v1",
        "source_dataset": "PaDaS-Lab/webfaq-retrieval",
        "revision": REVISION,
        "prepared_at": datetime.now(timezone.utc).isoformat(),
        "seed": SEED,
        "license": "CC-BY-4.0 collection; retain original website terms",
        "source_url": "https://huggingface.co/datasets/PaDaS-Lab/webfaq-retrieval",
        "raw_sha256": EXPECTED_SHA256,
        "output_sha256": hashes,
        "counts": {
            "train": 8192,
            "validation": 512,
            "test": 0,
            "candidate_corpus": 12000,
            "old_probe_components_excluded": len(excluded),
        },
        "split_protocol": "Official train only; normalized question/answer connected components; all 3000 old-probe components excluded; new seed; one pair per component",
        "training_negative_constraint": "Local training positive documents only",
        "candidate_protocol": "Full 12000 answer-only corpus, identical across methods",
        "limitations": [
            "Development validation, not held-out test",
            "General Chinese FAQ, not product or ecommerce-only",
            "No source-domain grouping available in retrieval export",
            "No project human review",
            "Semantic near-duplicates and incomplete positives remain possible",
            "Different queries/corpus than old probe, so scores cannot be treated as same-benchmark improvement",
        ],
    }
    (OUT / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    (ROOT / "data/sources/webfaq-expanded-v1.manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(json.dumps(manifest["counts"]))


if __name__ == "__main__":
    main()
