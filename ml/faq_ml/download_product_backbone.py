"""Download the pinned English BGE baseline without Windows symlink requirements."""

from __future__ import annotations

import hashlib
import json
import urllib.request
from pathlib import Path


def sha256(path: Path) -> str:
    hasher = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            hasher.update(chunk)
    return hasher.hexdigest()


def main() -> None:
    manifest = json.loads(
        Path("data/sources/bge-small-en-v1.5.download-manifest.json").read_text(
            encoding="utf-8"
        )
    )
    destination = Path("work/models/bge-small-en-v1.5")
    destination.mkdir(parents=True, exist_ok=True)
    for name, source in manifest["files"].items():
        target = destination / name
        if target.exists() and sha256(target) == source["sha256"]:
            continue
        partial = target.with_suffix(target.suffix + ".partial")
        with (
            urllib.request.urlopen(source["url"], timeout=180) as response,
            partial.open("wb") as stream,
        ):
            for chunk in iter(lambda: response.read(1024 * 1024), b""):
                stream.write(chunk)
        if sha256(partial) != source["sha256"]:
            raise ValueError(f"Pinned model checksum mismatch: {name}")
        partial.replace(target)
        print(f"Verified {name}", flush=True)
    (destination / "download-manifest.json").write_text(
        json.dumps(manifest, indent=2), encoding="utf-8"
    )


if __name__ == "__main__":
    main()
