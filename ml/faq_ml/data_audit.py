"""Check provenance and cross-split leakage before any model training.

Run from project root: python -m ml.faq_ml.data_audit dataset.jsonl --output report.json
"""
import argparse
import hashlib
import json
import re
import unicodedata
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

SPLITS = {"train", "validation", "test"}
REQUIRED = {"id", "query", "faq_id", "intent", "seed_group", "split", "source", "source_type", "review_status"}

def normalize(text: str) -> str:
    return re.sub(r"[\W_]+", "", unicodedata.normalize("NFKC", text).casefold())

def audit(rows: list[dict[str, Any]]) -> dict[str, Any]:
    errors: list[str] = []
    identifiers: set[str] = set()
    groups: dict[str, set[str]] = defaultdict(set)
    texts: dict[str, set[str]] = defaultdict(set)
    counts: Counter[str] = Counter()
    for line, row in enumerate(rows, start=1):
        missing = REQUIRED - row.keys()
        if missing:
            errors.append(f"row {line}: missing fields {sorted(missing)}")
            continue
        if not all(isinstance(row[field], str) and row[field].strip() for field in REQUIRED):
            errors.append(f"row {line}: required fields must be nonempty strings")
            continue
        if row["id"] in identifiers:
            errors.append(f"row {line}: duplicate id {row['id']}")
        identifiers.add(row["id"])
        if row["split"] not in SPLITS:
            errors.append(f"row {line}: invalid split {row['split']}")
        if row["split"] in {"validation", "test"} and row["review_status"] != "human-reviewed":
            errors.append(f"row {line}: evaluation question has not been human reviewed")
        groups[row["seed_group"]].add(row["split"])
        normalized = normalize(row["query"])
        if not normalized:
            errors.append(f"row {line}: question contains no text after normalization")
        texts[normalized].add(row["split"])
        counts[row["split"]] += 1
    errors.extend(f"source group crosses splits: {key}" for key, value in groups.items() if len(value) > 1)
    errors.extend("normalized duplicate question crosses splits" for value in texts.values() if len(value) > 1)
    if not rows:
        errors.append("dataset is empty")
    return {"valid": not errors, "rows": len(rows), "split_counts": dict(counts), "errors": errors,
            "limitations": "Exact normalized duplicate and provenance checks only; semantic near-duplicate review remains necessary."}

def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("dataset", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    content = args.dataset.read_bytes()
    rows = [json.loads(line) for line in content.decode("utf-8").splitlines() if line.strip()]
    result = audit(rows)
    result["sha256"] = hashlib.sha256(content).hexdigest()
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({"valid": result["valid"], "rows": result["rows"], "errors": len(result["errors"])}))
    raise SystemExit(0 if result["valid"] else 1)

if __name__ == "__main__":
    main()
