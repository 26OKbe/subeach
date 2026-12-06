"""One CPU runtime, two loopback-only domains, one verified model per domain.

Run from the release/project root with ``python -m deploy.cloud.worker``.
This deployment adapter reuses the existing model and HTTP implementation.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import logging
import os
import signal
import threading
import time
from http.server import HTTPServer
from pathlib import Path
from typing import Any


def digest(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def validate_profile(profile: dict[str, Any]) -> None:
    items = profile.get("items", [])
    if len(items) != 2 or {item.get("domain") for item in items} != {"faq", "product"}:
        raise ValueError("Cloud profile requires exactly one FAQ and one product model")
    if len({item["id"] for item in items}) != 2:
        raise ValueError("Cloud model identities must be distinct")
    for item in items:
        is_product = item["stage"].startswith("product-search-")
        if is_product != (item["domain"] == "product"):
            raise ValueError("Model stage does not match its endpoint domain")
        checkpoint = Path(item["artifact_dir"]) / "best-model.pt"
        if digest(checkpoint) != item["checkpoint_sha256"]:
            raise ValueError(f"Frozen checkpoint mismatch: {item['id']}")
    for entry in profile["knowledge"].values():
        if digest(Path(entry["path"])) != entry["sha256"]:
            raise ValueError("Knowledge snapshot checksum mismatch")


class SerializedStore:
    """Share a one-request compute gate without mixing model stores or document IDs."""

    def __init__(self, store: Any, gate: threading.Lock) -> None:
        self.store = store
        self.gate = gate
        self.models = store.models

    def listing(self) -> list[dict[str, Any]]:
        return self.store.listing()

    def retrieve(self, model_id: str, message: str, top_k: int) -> dict[str, Any]:
        with self.gate:
            return self.store.retrieve(model_id, message, top_k)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--profile", type=Path, default=Path("deploy/cloud/models.json")
    )
    parser.add_argument("--state-dir", type=Path, default=Path("work/cloud-worker"))
    parser.add_argument("--faq-port", type=int, default=8091)
    parser.add_argument("--product-port", type=int, default=8092)
    parser.add_argument("--threads", type=int, default=1)
    args = parser.parse_args()
    if args.faq_port == args.product_port or not all(
        1024 <= port <= 65535 for port in (args.faq_port, args.product_port)
    ):
        raise ValueError("Endpoint ports must be distinct, unprivileged TCP ports")
    if args.threads != 1:
        raise ValueError("Small-cloud profile uses exactly one CPU thread")
    os.environ["CUDA_VISIBLE_DEVICES"] = ""
    os.environ["HF_HUB_OFFLINE"] = "1"
    os.environ["TRANSFORMERS_OFFLINE"] = "1"
    os.environ["TOKENIZERS_PARALLELISM"] = "false"
    os.environ["OMP_NUM_THREADS"] = "1"
    os.environ["MKL_NUM_THREADS"] = "1"
    args.state_dir.mkdir(parents=True, exist_ok=True)
    readiness = args.state_dir / "ready.json"
    readiness.unlink(missing_ok=True)
    profile = json.loads(args.profile.read_text(encoding="utf-8"))
    validate_profile(profile)
    started = time.monotonic()
    # Import after enforcing CPU/offline settings; no download or training is performed.
    import torch

    from ml.faq_ml.inference_worker import ModelStore, handler_for

    torch.set_num_interop_threads(1)
    gate = threading.Lock()
    servers: list[HTTPServer] = []
    threads: list[threading.Thread] = []
    stop = threading.Event()
    loaded = {}
    try:
        for domain, port in ("faq", args.faq_port), ("product", args.product_port):
            entry = next(item for item in profile["items"] if item["domain"] == domain)
            registry = args.state_dir / f"{domain}-registry.json"
            registry.write_text(
                json.dumps({"items": [entry]}, ensure_ascii=False), encoding="utf-8"
            )
            knowledge = profile["knowledge"][domain]
            store = ModelStore(
                registry, Path(knowledge["path"]), 1, knowledge["format"]
            )
            servers.append(
                HTTPServer(
                    ("127.0.0.1", port), handler_for(SerializedStore(store, gate))
                )
            )
            loaded[domain] = {
                "model_id": entry["id"],
                "checkpoint_sha256": entry["checkpoint_sha256"],
                "document_count": len(store.faq_ids),
                "port": port,
            }
        for server in servers:
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            threads.append(thread)
        record = {
            "status": "ready",
            "pid": os.getpid(),
            "device": "cpu",
            "torch": torch.__version__,
            "threads": 1,
            "inference_concurrency": 1,
            "initialization_seconds": time.monotonic() - started,
            "models": loaded,
        }
        readiness.write_text(
            json.dumps(record, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        print(json.dumps(record, ensure_ascii=False), flush=True)
        for signum in (signal.SIGINT, signal.SIGTERM):
            signal.signal(signum, lambda _signum, _frame: stop.set())
        stop.wait()
    finally:
        for server, thread in zip(servers, threads):
            server.shutdown()
            thread.join(timeout=2)
        for server in servers:
            server.server_close()
        readiness.unlink(missing_ok=True)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    main()
