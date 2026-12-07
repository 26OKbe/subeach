"""Loopback-only CPU retrieval prototype. Policies still come from the Java service.

Run from project root: python -m ml.faq_ml.inference_worker --port 8091
This API returns raw similarity, never calibrated answer probabilities.
"""

from __future__ import annotations

import argparse
import json
import logging
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from typing import Any

import torch

from .retrieval_models import BgeRetriever, ScratchRetriever
from .retrieval_data import read_jsonl
from .service_router import MODEL_ID, STAGE, ServiceRouter


class ModelStore:
    def __init__(
        self,
        registry_path: Path,
        knowledge_path: Path,
        threads: int,
        knowledge_format: str = "faq-json",
    ) -> None:
        torch.set_num_threads(threads)
        self.models: dict[str, Any] = {}
        entries = json.loads(registry_path.read_text(encoding="utf-8"))["items"]
        knowledge = (
            read_jsonl(knowledge_path)
            if knowledge_format == "products-jsonl"
            else json.loads(knowledge_path.read_text(encoding="utf-8"))
        )
        self.faq_ids = [faq["id"] for faq in knowledge]
        texts = (
            [product["retrievalText"] for product in knowledge]
            if knowledge_format == "products-jsonl"
            else [
                " ".join([faq["title"], faq["question"], *faq["aliases"]])
                for faq in knowledge
            ]
        )
        self.index_schema = (
            "esci-us-product-retrieval-text-v1"
            if knowledge_format == "products-jsonl"
            else "online-demo-question-alias-v1"
        )
        if not knowledge or len(set(self.faq_ids)) != len(self.faq_ids):
            raise ValueError("Knowledge must contain unique, nonempty document IDs")
        for entry in entries:
            artifact = Path(entry["artifact_dir"])
            config = json.loads((artifact / "config.json").read_text(encoding="utf-8"))
            if config["architecture"] == "scratch-llama":
                vocab = (
                    {}
                    if config.get("tokenizer_type") == "train-only-byte-bpe"
                    else json.loads(
                        (artifact / "vocabulary.json").read_text(encoding="utf-8")
                    )
                )
                config["local_tokenizer"] = str(artifact / "tokenizer.json")
                model = ScratchRetriever(vocab, config)
            else:
                config["local_backbone"] = str(artifact / "backbone")
                model = BgeRetriever(config)
            model.load_state_dict(
                torch.load(
                    artifact / "best-model.pt", map_location="cpu", weights_only=True
                )
            )
            model.eval()
            with torch.inference_mode():
                embeddings = torch.cat(
                    [
                        model(texts[offset : offset + 16], "document")
                        for offset in range(0, len(texts), 16)
                    ]
                )
            self.models[entry["id"]] = {
                "entry": entry,
                "model": model,
                "embeddings": embeddings,
            }
            routing = entry.get("service_router")
            if routing:
                if (
                    knowledge_format != "faq-json"
                    or routing["id"] != MODEL_ID
                    or routing["stage"] != STAGE
                ):
                    raise ValueError("Invalid service intent profile")
                self.models[routing["id"]] = {
                    "entry": routing,
                    "model": model,
                    "embeddings": embeddings,
                    "router": ServiceRouter(
                        Path(routing["path"]), routing["sha256"], self.faq_ids
                    ),
                }
        if not self.models:
            raise ValueError("No completed model artifacts available")

    def listing(self) -> list[dict[str, Any]]:
        return [
            {
                key: loaded["entry"][key]
                for key in ["id", "label", "modelVersion", "stage", "calibrated"]
            }
            | {
                "status": "ready",
                "indexSchema": self.index_schema,
                "documentCount": len(self.faq_ids),
            }
            for loaded in self.models.values()
        ]

    def retrieve(self, model_id: str, message: str, top_k: int) -> dict[str, Any]:
        loaded = self.models[model_id]
        router = loaded.get("router")
        focused = router.input_text(message) if router is not None else message
        with torch.inference_mode():
            texts = [message] if focused == message else [message, focused]
            query = loaded["model"](texts, "query")
            scores = query[0] @ loaded["embeddings"].T
            indices = torch.argsort(scores, descending=True, stable=True)[
                :top_k
            ].tolist()
        result = {
            "modelId": model_id,
            "modelVersion": loaded["entry"]["modelVersion"],
            "stage": loaded["entry"]["stage"],
            "calibrated": False,
            "hits": [
                {"faqId": self.faq_ids[index], "score": float(scores[index])}
                for index in indices
            ],
        }
        if router is not None:
            result["route"] = router.predict(query[-1:], focused)
        return result


def handler_for(store: ModelStore) -> type[BaseHTTPRequestHandler]:
    class Handler(BaseHTTPRequestHandler):
        def respond(self, status: int, body: Any) -> None:
            content = json.dumps(body, ensure_ascii=False).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(content)))
            self.end_headers()
            self.wfile.write(content)

        def do_GET(self) -> None:  # noqa: N802
            if self.path == "/models":
                self.respond(200, {"items": store.listing()})
            elif self.path == "/health":
                self.respond(
                    200,
                    {"status": "ready", "models": len(store.models), "device": "cpu"},
                )
            else:
                self.respond(404, {"message": "Unknown endpoint"})

        def do_POST(self) -> None:  # noqa: N802
            if self.path != "/retrieve":
                self.respond(404, {"message": "Unknown endpoint"})
                return
            try:
                length = int(self.headers.get("Content-Length", "0"))
                if not 0 < length <= 8192:
                    raise ValueError("Invalid body size")
                body = json.loads(self.rfile.read(length))
                model_id, message, top_k = (
                    body.get("modelId"),
                    body.get("message"),
                    body.get("topK", 5),
                )
                if not isinstance(model_id, str) or model_id not in store.models:
                    self.respond(422, {"message": "Model unavailable"})
                    return
                if (
                    not isinstance(message, str)
                    or not 1 <= len(message.strip()) <= 500
                    or type(top_k) is not int
                    or not 1 <= top_k <= 12
                ):
                    raise ValueError("Invalid message or topK")
                self.respond(200, store.retrieve(model_id, message.strip(), top_k))
            except (ValueError, TypeError, AttributeError):
                self.respond(400, {"message": "Invalid request"})
            except Exception:
                logging.exception("Retrieval worker error")
                self.respond(500, {"message": "Retrieval unavailable"})

        def log_message(self, format: str, *args: Any) -> None:
            # Do not log request text or headers; only the HTTP method/path/status.
            logging.info(format, *args)

    return Handler


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8091)
    parser.add_argument(
        "--registry", type=Path, default=Path("experiments/model-registry.json")
    )
    parser.add_argument("--knowledge", type=Path, default=Path("data/faq.seed.json"))
    parser.add_argument(
        "--knowledge-format", choices=["faq-json", "products-jsonl"], default="faq-json"
    )
    parser.add_argument("--threads", type=int, default=4)
    args = parser.parse_args()
    store = ModelStore(
        args.registry, args.knowledge, args.threads, args.knowledge_format
    )
    print(
        json.dumps(
            {
                "status": "ready",
                "url": f"http://127.0.0.1:{args.port}",
                "models": len(store.models),
            }
        ),
        flush=True,
    )
    HTTPServer(("127.0.0.1", args.port), handler_for(store)).serve_forever()


if __name__ == "__main__":
    main()
