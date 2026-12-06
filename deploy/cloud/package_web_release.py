"""Package the complete reviewed static build without API/model artifacts."""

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
BASE_IMAGE = (
    "nginx@sha256:a8b39bd9cf0f83869a2162827a0caf6137ddf759d50a171451b335cecc87d236"
)


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--release-id", required=True)
    args = parser.parse_args()
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]{1,79}", args.release_id):
        raise ValueError("Invalid release ID")
    target = ROOT / "work/deploy/web-releases" / args.release_id
    if target.exists():
        raise ValueError("Use a new release ID; never overwrite an existing release")
    dist = ROOT / "frontend/dist"
    assets = sorted(path for path in dist.rglob("*") if path.is_file())
    if not 1 <= len(assets) <= 32:
        raise ValueError("Unexpected static asset count")
    if sum(path.stat().st_size for path in assets) > 16 * 1024**2:
        raise ValueError("Static build exceeds this release's size budget")
    required = [
        dist / "index.html",
        *(dist / "assets" / name for name in ("subeach-logo.png", "subeach-coast.png")),
    ]
    if not all(path in assets for path in required):
        raise ValueError("Incomplete subeach build")
    index = (dist / "index.html").read_text(encoding="utf-8")
    if "<title>subeach" not in index:
        raise ValueError("The reviewed brand is missing from the HTML title")
    for url in re.findall(r'(?:src|href)="(/assets/[^"?#]+)"', index):
        if dist / url.lstrip("/") not in assets:
            raise ValueError("Index references an asset outside the static build")
    for path in required[1:]:
        header = path.read_bytes()[:26]
        if header[:8] != b"\x89PNG\r\n\x1a\n" or header[25] != 6:
            raise ValueError("Expected RGBA PNG brand assets")
    files = assets + [
        ROOT / "deploy/cloud" / name
        for name in ("Dockerfile.web", "Dockerfile.web.dockerignore", "nginx.conf")
    ]
    entries = []
    for source in files:
        if source.is_symlink() or not source.resolve().is_relative_to(ROOT):
            raise ValueError("Unexpected source path")
        relative = source.relative_to(ROOT)
        destination = target / relative
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, destination)
        entries.append(
            {
                "path": relative.as_posix(),
                "bytes": source.stat().st_size,
                "sha256": sha(destination),
            }
        )
    manifest = {
        "release_id": args.release_id,
        "created_at_utc": datetime.now(timezone.utc).isoformat(),
        "scope": "Complete frontend/dist and unchanged web build configuration only",
        "base_image": BASE_IMAGE,
        "static_file_count": len(assets),
        "static_bytes": sum(path.stat().st_size for path in assets),
        "files": entries,
        "handoff_sha256": {
            name: sha(ROOT / "work/supervision" / name)
            for name in (
                "message-05-frontend-ready.txt",
                "message-06-subeach-ready.txt",
            )
        },
        "forbidden_in_package": [
            "API artifacts",
            "Models",
            "Experiments",
            "Private configuration",
            "Credentials",
        ],
    }
    (target / "web-release-manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    archive = target.with_suffix(".tar.gz")
    with tarfile.open(archive, "w:gz") as handle:
        for path in sorted(target.rglob("*")):
            if path.is_file():
                handle.add(
                    path,
                    arcname=f"{args.release_id}/{path.relative_to(target).as_posix()}",
                    recursive=False,
                )
    proof = {
        "release_id": args.release_id,
        "archive": archive.relative_to(ROOT).as_posix(),
        "bytes": archive.stat().st_size,
        "sha256": sha(archive),
        "manifest_sha256": sha(target / "web-release-manifest.json"),
        "static_file_count": len(assets),
    }
    target.with_suffix(".archive.json").write_text(
        json.dumps(proof, indent=2) + "\n", encoding="utf-8"
    )
    print(json.dumps(proof))


if __name__ == "__main__":
    main()
