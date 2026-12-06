"""Fetch only the pinned, small T2Ranking training-side preparation files.

This script never downloads development/test content, passages, checkpoints,
or mined negatives. It uses stdlib HTTP and validates publisher object hashes.
"""

from __future__ import annotations

import hashlib
import json
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
REVISION = "2a369a430a70979223f1b9a41b1919774d46b432"
REPOSITORY = "THUIR/T2Ranking"
LIMIT_BYTES = 100_000_000
ALLOWLIST = (
    "README.md",
    "T2Ranking.py",
    "data/queries.train.tsv",
    "data/qrels.train.tsv",
    "data/qrels.retrieval.train.tsv",
)


def digest(path: Path, algorithm: str = "sha256") -> str:
    value = hashlib.new(algorithm)
    if algorithm == "sha1":
        value.update(f"blob {path.stat().st_size}\0".encode())
    with path.open("rb") as handle:
        while chunk := handle.read(1024 * 1024):
            value.update(chunk)
    return value.hexdigest()


def main() -> None:
    raw = ROOT / "data/raw/t2ranking" / REVISION
    raw.mkdir(parents=True, exist_ok=True)
    metadata_url = (
        f"https://huggingface.co/api/datasets/{REPOSITORY}"
        f"/revision/{REVISION}?blobs=true"
    )
    request = urllib.request.Request(
        metadata_url, headers={"User-Agent": "ecommerce-faq-dataset-audit/1.0"}
    )
    with urllib.request.urlopen(request, timeout=60) as response:
        metadata_bytes = response.read(1_000_001)
    if len(metadata_bytes) > 1_000_000:
        raise ValueError("Metadata exceeds its bounded budget")
    metadata = json.loads(metadata_bytes)
    if metadata["sha"] != REVISION or metadata.get("gated") is not False:
        raise ValueError("Unexpected revision or access requirement")
    sources = {entry["rfilename"]: entry for entry in metadata["siblings"]}
    declared_bytes = sum(sources[name]["size"] for name in ALLOWLIST)
    if declared_bytes + len(metadata_bytes) > LIMIT_BYTES:
        raise ValueError("Allowlist exceeds the total preparation budget")
    (raw / "source-metadata.json").write_bytes(metadata_bytes)
    received = len(metadata_bytes)
    downloaded = []
    for name in ALLOWLIST:
        entry = sources[name]
        target = raw / name
        target.parent.mkdir(parents=True, exist_ok=True)
        expected_size = entry["size"]
        url = f"https://huggingface.co/datasets/{REPOSITORY}/resolve/{REVISION}/{name}"
        cached = target.exists()
        if not cached:
            partial = target.with_name(target.name + ".part")
            request = urllib.request.Request(
                url, headers={"User-Agent": "ecommerce-faq-dataset-audit/1.0"}
            )
            written = 0
            with urllib.request.urlopen(request, timeout=60) as response:
                with partial.open("wb") as handle:
                    while chunk := response.read(1024 * 1024):
                        written += len(chunk)
                        received += len(chunk)
                        if written > expected_size or received > LIMIT_BYTES:
                            raise ValueError("Download exceeds its bounded budget")
                        handle.write(chunk)
            if written != expected_size:
                raise ValueError(f"Unexpected downloaded size: {name}")
            partial.replace(target)
        if target.stat().st_size != expected_size:
            raise ValueError(f"Unexpected cached size: {name}")
        sha256 = digest(target)
        if "lfs" in entry:
            if sha256 != entry["lfs"]["sha256"]:
                raise ValueError(f"Publisher LFS SHA256 mismatch: {name}")
        elif digest(target, "sha1") != entry["blobId"]:
            raise ValueError(f"Publisher Git blob SHA1 mismatch: {name}")
        downloaded.append(
            {
                "file": name,
                "url": url,
                "local_path": target.relative_to(ROOT).as_posix(),
                "bytes": expected_size,
                "sha256": sha256,
                "publisher_git_blob_id": entry["blobId"],
                "publisher_lfs_sha256": entry.get("lfs", {}).get("sha256"),
                "publisher_hash_verified": True,
                "cached": cached,
            }
        )
        print(json.dumps({"file": name, "bytes": expected_size, "verified": True}))
    manifest = {
        "schema_version": 1,
        "status": "training-side-format-probe-only-not-training-ready",
        "checked_at_utc": datetime.now(timezone.utc).isoformat(),
        "repository": REPOSITORY,
        "revision": REVISION,
        "source_url": f"https://huggingface.co/datasets/{REPOSITORY}",
        "official_code_url": "https://github.com/THUIR/T2Ranking",
        "paper_url": "https://arxiv.org/abs/2304.03679",
        "declared_license": metadata.get("cardData", {}).get("license"),
        "license_scope": "Dataset card body and paper explicitly license the dataset",
        "gated": metadata.get("gated"),
        "download_budget_bytes": LIMIT_BYTES,
        "selected_file_bytes": declared_bytes,
        "metadata_bytes": len(metadata_bytes),
        "received_bytes_this_run": received,
        "downloaded_files": downloaded,
        "not_downloaded_files_metadata_only": [
            {
                "file": name,
                "bytes": entry["size"],
                "publisher_git_blob_id": entry["blobId"],
                "publisher_lfs_sha256": entry.get("lfs", {}).get("sha256"),
                "downloaded": False,
            }
            for name, entry in sorted(sources.items())
            if name not in ALLOWLIST
        ],
        "dev_content_downloaded": False,
        "test_content_downloaded": False,
        "passages_downloaded": False,
        "training_launched": False,
        "official_test_qrels_present_in_file_listing": any(
            "qrels" in name and "test" in name for name in sources
        ),
        "pretraining_exposure": (
            "T2Ranking is a documented bge-large-zh-v1.5 training source; "
            "exact small-student/teacher split exposure remains unknown"
        ),
        "pending": [
            "Passage acquisition and content hashes",
            "Source/near-duplicate grouping and privacy checks",
            "Frozen train/development/confirmation split manifests",
            "Teacher and student revision/input/score verification",
            "Training, frozen evaluation and confidence intervals",
        ],
    }
    output = ROOT / "data/sources/t2ranking-preparation.manifest.json"
    output.write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(
        json.dumps(
            {"manifest": output.relative_to(ROOT).as_posix(), "bytes": declared_bytes}
        )
    )


if __name__ == "__main__":
    main()
