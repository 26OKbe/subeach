"""Build a checksum-addressed release from an explicit public-artifact allowlist."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import shutil
import tarfile
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def digest(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--release-id", required=True)
    parser.add_argument(
        "--output-root", type=Path, default=ROOT / "work/deploy/releases"
    )
    args = parser.parse_args()
    if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_-]{1,80}", args.release_id):
        raise ValueError("Invalid release identifier")
    target = args.output_root.resolve() / args.release_id
    if target.exists():
        raise ValueError("Release directory already exists; select a fresh release ID")
    profile = json.loads(
        (ROOT / "deploy/cloud/models.json").read_text(encoding="utf-8")
    )
    selected = {
        "backend/target/ecommerce-faq-0.1.0-SNAPSHOT.jar",
        "data/faq.seed.json",
        "data/processed/esci-us-products-v1/products.demo.jsonl",
        "data/processed/esci-us-products-v1/manifest.json",
        "data/processed/esci-us-products-v1/LICENSE",
        "data/processed/esci-us-products-v1/NOTICE",
        "data/sources/esci-us-products-v1.manifest.json",
    }
    for folder, pattern in (
        ("frontend/dist", "**/*"),
        ("ml/faq_ml", "*.py"),
        ("experiments/benchmarks", "**/*.json"),
    ):
        for path in (ROOT / folder).glob(pattern):
            if path.is_file():
                selected.add(path.relative_to(ROOT).as_posix())
    selected.update(
        f"deploy/cloud/{name}"
        for name in (
            "compose.yaml", "models.json", "nginx.conf", "worker.py", "requirements-worker.txt",
            "Dockerfile.api", "Dockerfile.api.dockerignore",
            "Dockerfile.web", "Dockerfile.web.dockerignore",
            "Dockerfile.worker", "Dockerfile.worker.dockerignore",
        )
    )
    for item in profile["items"]:
        artifact = ROOT / item["artifact_dir"]
        if "service_router" in item:
            router = item["service_router"]
            if digest(ROOT / router["path"]) != router["sha256"]:
                raise ValueError(
                    "Service router head changed after deployment profile was frozen"
                )
            selected.add(router["path"])
        if digest(artifact / "best-model.pt") != item["checkpoint_sha256"]:
            raise ValueError("Checkpoint changed after deployment profile was frozen")
        selected.update(
            f"{item['artifact_dir']}/{name}"
            for name in ("config.json", "best-model.pt")
        )
        selected.update(
            path.relative_to(ROOT).as_posix()
            for path in (artifact / "backbone").rglob("*")
            if path.is_file()
        )
    target.mkdir(parents=True)
    files = []
    for name in sorted(selected):
        source = ROOT / name
        if (
            source.is_symlink()
            or not source.resolve().is_relative_to(ROOT)
            or not source.is_file()
        ):
            raise ValueError(f"Source is not an owned ordinary file: {name}")
        destination = target / name
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, destination)
        files.append(
            {
                "path": name,
                "bytes": destination.stat().st_size,
                "sha256": digest(destination),
            }
        )
    manifest = {
        "release_id": args.release_id,
        "created_at_utc": datetime.now(timezone.utc).isoformat(),
        "scope": "localhost deployment candidate; two verified neural models; benchmark snapshot may be superseded after final evaluation",
        "files": files,
        "total_bytes": sum(item["bytes"] for item in files),
    }
    (target / "release-manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    archive = target.with_suffix(".tar.gz")
    with tarfile.open(archive, "w:gz", compresslevel=1) as stream:
        for path in sorted(target.rglob("*")):
            if not path.is_file():
                continue
            info = stream.gettarinfo(
                str(path),
                arcname=f"{args.release_id}/{path.relative_to(target).as_posix()}",
            )
            info.uid = info.gid = 10001
            info.uname = info.gname = "faq"
            info.mode = 0o644
            with path.open("rb") as content:
                stream.addfile(info, content)
    summary = {
        "release_id": args.release_id,
        "files": len(files),
        "uncompressed_bytes": manifest["total_bytes"],
        "archive_bytes": archive.stat().st_size,
        "archive_sha256": digest(archive),
        "archive": str(archive),
    }
    archive.with_suffix(".sha256.json").write_text(
        json.dumps(summary, indent=2), encoding="utf-8"
    )
    print(json.dumps(summary), flush=True)


if __name__ == "__main__":
    main()
