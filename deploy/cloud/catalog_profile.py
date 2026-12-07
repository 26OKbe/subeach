"""Derive a read-only inference profile for a specific deployment catalogue."""

import argparse
import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def make_profile(catalog: Path, runtime_path: str) -> dict:
    profile = json.loads(
        (ROOT / "deploy/cloud/models.json").read_text(encoding="utf-8")
    )
    ids = set()
    data = catalog.read_bytes()
    for line in data.splitlines():
        row = json.loads(line)
        if row["id"] in ids or not row["retrievalText"].strip():
            raise ValueError("Duplicate product or missing encoder input")
        ids.add(row["id"])
    if not ids:
        raise ValueError("Empty catalogue")
    profile["knowledge"]["product"] = {
        **profile["knowledge"]["product"],
        "path": runtime_path,
        "sha256": hashlib.sha256(data).hexdigest(),
    }
    return profile


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--catalog", type=Path, required=True)
    parser.add_argument(
        "--runtime-path", help="Path in the worker, defaults to local catalogue"
    )
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    profile = make_profile(
        args.catalog, args.runtime_path or str(args.catalog.resolve())
    )
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(
        json.dumps(profile, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(profile["knowledge"]["product"]["sha256"])


if __name__ == "__main__":
    main()
