"""Expose three completed product encoders independently of the Chinese FAQ worker."""

from pathlib import Path

from .summarize_stage2 import read, write_json
from .retrieval_data import digest


def main():
    items = []
    for run_id, label in [
        ("bge-en-frozen-esci-us-s42", "BGE 英文 · 预训练冻结"),
        ("bge-en-finetune-esci-us-s42", "BGE 英文 · 商品难负例适配"),
        ("scratch-modern-esci-us-s42", "从零训练 · 现代 Transformer 商品检索"),
    ]:
        artifact = Path("artifacts") / run_id
        result = read(artifact / "result.json")
        if result["status"] != "completed-development":
            raise ValueError("Cannot publish unfinished model")
        if not result["selected_epoch"] and "frozen" not in run_id:
            label += "（验证回退初始化）"
        items.append(
            {
                "id": run_id,
                "label": label,
                "status": "offline-product-ready",
                "modelVersion": run_id,
                "stage": "product-search-development",
                "calibrated": False,
                "artifact_dir": artifact.as_posix(),
                "config_path": (artifact / "config.json").as_posix(),
                "selected_epoch": result["selected_epoch"],
                "checkpoint_sha256": digest(artifact / "best-model.pt"),
            }
        )
    manifest = read(Path("data/processed/esci-us-products-v1/manifest.json"))
    write_json(
        Path("experiments/model-registry-products.json"),
        {
            "version": 1,
            "task": "product-search",
            "knowledge_format": "products-jsonl",
            "knowledge_path": "data/processed/esci-us-products-v1/products.demo.jsonl",
            "knowledge_sha256": manifest["additional_sha256"]["products.demo.jsonl"],
            "items": items,
        },
    )
    print(
        "Published 3 completed product encoders; random-negative ablation remains offline"
    )


if __name__ == "__main__":
    main()
