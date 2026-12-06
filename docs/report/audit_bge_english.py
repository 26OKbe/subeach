"""CPU-only encoder contract audit; no dataset queries or training accessed."""

from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "ml"))
import torch  # noqa: E402
from faq_ml.retrieval_models import BgeRetriever  # noqa: E402


def read(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8-sig"))


def main() -> None:
    frozen = read(ROOT / "configs/bge-en-frozen-esci-us-s42.json")
    trained = read(ROOT / "configs/bge-en-finetune-esci-us-s42.json")
    keys = [
        "dataset",
        "model_id",
        "revision",
        "local_backbone",
        "query_instruction",
        "max_length",
        "candidate_protocol",
        "metric",
    ]
    checks = {"frozen_ft_same_" + key: frozen[key] == trained[key] for key in keys}
    model_path = ROOT / frozen["local_backbone"]
    download = read(model_path / "download-manifest.json")
    checks["local_weights_declared_revision_matches_config"] = (
        download["revision"] == frozen["revision"]
    )
    checks["all_download_file_hashes_match"] = all(
        hashlib.sha256((model_path / name).read_bytes()).hexdigest() == meta["sha256"]
        for name, meta in download["files"].items()
    )
    torch.set_num_threads(2)
    model = BgeRetriever({**frozen, "local_backbone": str(model_path)}).eval()
    texts = ["wireless mouse", "A wireless computer mouse with a USB receiver."]
    with torch.inference_mode():
        query = model(texts, "query")
        document = model(texts, "document")
        tokens = model.tokenizer(
            [frozen["query_instruction"] + value for value in texts],
            padding=True,
            truncation=True,
            max_length=frozen["max_length"],
            return_tensors="pt",
        )
        cls = model.backbone(**tokens).last_hidden_state[:, 0].float()
        direct = cls / cls.norm(dim=1, keepdim=True)
    checks["embedding_dimension_384"] = model.embedding_dim == 384 and tuple(
        query.shape
    ) == (2, 384)
    checks["query_is_instruction_cls_l2"] = torch.allclose(query, direct, atol=1e-6)
    checks["both_query_document_l2"] = torch.allclose(
        query.norm(dim=1), torch.ones(2), atol=1e-6
    ) and torch.allclose(document.norm(dim=1), torch.ones(2), atol=1e-6)
    checks["tokenizer_cls_id_at_first_position"] = all(
        row[0] == model.tokenizer.cls_token_id for row in tokens["input_ids"].tolist()
    )
    checks["query_document_instruction_different"] = not torch.allclose(
        query, document, atol=1e-6
    )
    result = {
        "checks": checks,
        "passed": all(checks.values()),
        "model_id": frozen["model_id"],
        "revision": frozen["revision"],
        "embedding_dimension": model.embedding_dim,
        "parameter_count": sum(value.numel() for value in model.parameters()),
        "tokenizer_class": type(model.tokenizer).__name__,
        "cls_token_id": model.tokenizer.cls_token_id,
        "query_instruction": frozen["query_instruction"],
        "max_length": frozen["max_length"],
        "pooling": "first token CLS",
        "normalization": "L2 query and document",
        "device": "cpu",
        "threads": 2,
        "scope": "One fresh pretrained model; frozen/FT input configuration identity. No fine-tuned checkpoint equivalence claim; no test evaluation.",
    }
    (ROOT / "work/review/bge-english-audit.json").write_text(
        json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(json.dumps(result, indent=2))
    if not result["passed"]:
        raise AssertionError("English encoder contract check failed")


if __name__ == "__main__":
    main()
