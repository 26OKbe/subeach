"""Download the fixed public feasibility teacher; no account or paid API is used."""

from __future__ import annotations

import json
from pathlib import Path

from huggingface_hub import hf_hub_download
from huggingface_hub.utils import disable_progress_bars

from .retrieval_data import digest

MODEL = "Qwen/Qwen3-Reranker-0.6B"
REVISION = "e61197ed45024b0ed8a2d74b80b4d909f1255473"
FILES = (
    "README.md",
    "config.json",
    "tokenizer_config.json",
    "tokenizer.json",
    "merges.txt",
    "vocab.json",
    "model.safetensors",
)


def main() -> None:
    disable_progress_bars()
    destination = Path("work/models/qwen3-reranker-0.6b")
    destination.mkdir(parents=True, exist_ok=True)
    hashes = {}
    for filename in FILES:
        local = Path(
            hf_hub_download(MODEL, filename, revision=REVISION, local_dir=destination)
        )
        hashes[filename] = digest(local)
        print(
            json.dumps({"downloaded": filename, "bytes": local.stat().st_size}),
            flush=True,
        )
    manifest = {
        "model_id": MODEL,
        "revision": REVISION,
        "license": "Apache-2.0",
        "license_evidence": f"https://huggingface.co/{MODEL}/blob/{REVISION}/README.md",
        "files_sha256": hashes,
    }
    (destination / "download-manifest.json").write_text(
        json.dumps(manifest, indent=2) + "\n", encoding="utf-8"
    )
    print(
        json.dumps({"status": "downloaded-and-hashed", "path": str(destination)}),
        flush=True,
    )


if __name__ == "__main__":
    main()
