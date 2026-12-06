"""Train/evaluate bounded retrieval probes; never evaluate the test split during tuning."""

from __future__ import annotations

import argparse
import json
import os
import platform
import random
import subprocess
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

os.environ.setdefault("CUBLAS_WORKSPACE_CONFIG", ":4096:8")
os.environ.setdefault("TOKENIZERS_PARALLELISM", "false")

import torch  # noqa: E402
from torch import nn  # noqa: E402

from .retrieval_data import load_dataset, train_vocab  # noqa: E402
from .retrieval_metrics import ranking_metrics  # noqa: E402
from .retrieval_models import BgeRetriever, ScratchRetriever, multiple_positive_loss  # noqa: E402


def write_json(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )


@torch.inference_mode()
def encode(
    model: nn.Module, texts: list[str], kind: str, batch_size: int
) -> torch.Tensor:
    model.eval()
    result = [
        model(texts[offset : offset + batch_size], kind).cpu()
        for offset in range(0, len(texts), batch_size)
    ]
    return torch.cat(result)


def evaluate(
    model: nn.Module,
    rows: list[dict[str, Any]],
    corpus: dict[str, str],
    batch_size: int,
) -> tuple[dict[str, float], list[dict[str, Any]]]:
    start = time.perf_counter()
    document_ids = sorted(corpus)
    docs = encode(model, [corpus[key] for key in document_ids], "document", batch_size)
    queries = encode(model, [row["query"] for row in rows], "query", batch_size)
    scores = queries @ docs.T
    ranked = torch.argsort(scores, descending=True, stable=True)[:, :10]
    predictions = [
        {
            "query_id": row["id"],
            "positive_id": row["positive_id"],
            "top_results": [
                {
                    "document_id": document_ids[index],
                    "score": float(scores[number, index]),
                }
                for index in ranked[number].tolist()
            ],
        }
        for number, row in enumerate(rows)
    ]
    return {
        **ranking_metrics(predictions),
        "evaluation_seconds": time.perf_counter() - start,
    }, predictions


def run(config: dict[str, Any], resume: Path | None = None) -> None:
    seed = config["seed"]
    random.seed(seed)
    torch.manual_seed(seed)
    torch.set_num_threads(config["cpu_threads"])
    torch.use_deterministic_algorithms(True, warn_only=True)
    if not torch.cuda.is_available() and config["device"] == "cuda":
        raise RuntimeError(
            "CUDA unavailable: do not silently substitute a different hardware experiment"
        )
    device = torch.device(config["device"])
    if device.type == "cuda":
        free, total = torch.cuda.mem_get_info()
        if free < 2 * 1024**3:
            raise RuntimeError(
                "Less than 2 GiB GPU memory free; preserve other applications"
            )
        torch.cuda.set_per_process_memory_fraction(
            min(config["gpu_memory_fraction"], (free - 1024**3) / total)
        )
        torch.cuda.reset_peak_memory_stats()
    rows, corpus, manifest = load_dataset(Path(config["dataset"]))
    training = [row for row in rows if row["split"] == "train"]
    validation = [row for row in rows if row["split"] == "validation"]
    if not training or not validation:
        raise ValueError("Both train and validation are required")
    output = Path(config["output_dir"])
    if (output / "result.json").exists() and not resume:
        raise ValueError("Completed run exists: use a new output directory")
    if resume:
        if (
            resume.resolve().parent != output.resolve()
            or not (output / "best-model.pt").exists()
        ):
            raise ValueError(
                "Resume requires the original run directory and best checkpoint"
            )
        previous_config = json.loads(
            (output / "config.json").read_text(encoding="utf-8")
        )
        previous_manifest = json.loads(
            (output / "data-manifest.json").read_text(encoding="utf-8")
        )
        if (
            config != previous_config
            or manifest["processed_sha256"] != previous_manifest["processed_sha256"]
        ):
            raise ValueError("Resume configuration or data differs from the saved run")
    output.mkdir(parents=True, exist_ok=True)
    write_json(output / "config.json", config)
    write_json(output / "data-manifest.json", manifest)
    if config["architecture"] == "scratch-llama":
        vocabulary = train_vocab(rows, corpus, config["vocab_limit"])
        write_json(output / "vocabulary.json", vocabulary)
        model = ScratchRetriever(vocabulary, config)
    else:
        model = BgeRetriever(config)
    model = model.to(device)
    train_document_ids = sorted({row["positive_id"] for row in training})
    signatures = model.document_signatures([corpus[key] for key in train_document_ids])
    train_document_groups = dict(zip(train_document_ids, signatures))
    signature_collisions = len(signatures) - len(set(signatures))
    write_json(
        output / "input-audit.json",
        {
            "train_documents": len(signatures),
            "identical_truncated_token_sequences": signature_collisions,
            "handling": "Treat identical token sequences as multiple positives in the training loss; original frozen dataset bytes remain unchanged",
            "scratch_answer_character_truncation": {
                "train": sum(
                    len(corpus[row["positive_id"]]) > config["max_length"] - 2
                    for row in training
                ),
                "validation": sum(
                    len(corpus[row["positive_id"]]) > config["max_length"] - 2
                    for row in validation
                ),
            }
            if config["architecture"] == "scratch-llama"
            else None,
        },
    )
    parameter_count = sum(parameter.numel() for parameter in model.parameters())
    frozen = config["training_mode"] == "frozen"
    for parameter in model.parameters():
        parameter.requires_grad_(not frozen)
    optimizer = (
        None
        if frozen
        else torch.optim.AdamW(
            model.parameters(),
            lr=config["learning_rate"],
            weight_decay=config["weight_decay"],
        )
    )
    history: list[dict[str, Any]] = []
    best_score = -1.0
    first_epoch = 0
    if resume:
        checkpoint = torch.load(resume, map_location=device, weights_only=True)
        model.load_state_dict(checkpoint["model"])
        if optimizer is not None:
            optimizer.load_state_dict(checkpoint["optimizer"])
        first_epoch, best_score, history = (
            checkpoint["epoch"],
            checkpoint["best_score"],
            checkpoint["history"],
        )
        torch.set_rng_state(checkpoint["rng"].cpu())
        if device.type == "cuda":
            torch.cuda.set_rng_state(checkpoint["cuda_rng"].cpu())
    start = time.perf_counter()
    print(
        json.dumps(
            {
                "event": "start",
                "run_id": config["run_id"],
                "parameters": parameter_count,
                "train": len(training),
                "validation": len(validation),
                "corpus": len(corpus),
            }
        ),
        flush=True,
    )
    initial_metrics, initial_predictions = evaluate(
        model, validation, corpus, config["eval_batch_size"]
    )
    write_json(
        output / ("resume-validation.json" if resume else "initial-validation.json"),
        initial_metrics,
    )
    write_json(
        output / ("resume-predictions.json" if resume else "initial-predictions.json"),
        initial_predictions,
    )
    if resume:
        initial_metrics = json.loads(
            (output / "initial-validation.json").read_text(encoding="utf-8")
        )
    if not resume:
        best_score = initial_metrics["mrr@10"]
        torch.save(model.state_dict(), output / "best-model.pt")
    epochs = 0 if frozen else config["epochs"]
    for epoch in range(first_epoch, epochs):
        model.train()
        shuffled = list(training)
        random.Random(seed + epoch).shuffle(shuffled)
        losses = []
        epoch_start = time.perf_counter()
        assert optimizer is not None
        for offset in range(0, len(shuffled), config["batch_size"]):
            batch = shuffled[offset : offset + config["batch_size"]]
            if len(batch) < 2:
                continue
            identifiers = [row["positive_id"] for row in batch]
            optimizer.zero_grad(set_to_none=True)
            query_vectors = model([row["query"] for row in batch], "query")
            document_vectors = model([corpus[key] for key in identifiers], "document")
            input_groups = [train_document_groups[key] for key in identifiers]
            loss = multiple_positive_loss(
                query_vectors,
                document_vectors,
                input_groups,
                input_groups,
                config["temperature"],
            )
            loss.backward()
            nn.utils.clip_grad_norm_(model.parameters(), config["gradient_clip"])
            optimizer.step()
            losses.append(float(loss.detach()))
            if (offset // config["batch_size"]) % 32 == 0:
                print(
                    json.dumps(
                        {
                            "event": "step",
                            "epoch": epoch + 1,
                            "examples": offset,
                            "loss": losses[-1],
                        }
                    ),
                    flush=True,
                )
        training_seconds = time.perf_counter() - epoch_start
        metrics, predictions = evaluate(
            model, validation, corpus, config["eval_batch_size"]
        )
        improved = metrics["mrr@10"] > best_score
        if improved:
            best_score = metrics["mrr@10"]
            torch.save(model.state_dict(), output / "best-model.pt")
        record = {
            "epoch": epoch + 1,
            "mean_train_loss": sum(losses) / len(losses),
            "training_seconds": training_seconds,
            "training_examples_per_second": len(shuffled) / training_seconds,
            "epoch_seconds": time.perf_counter() - epoch_start,
            "validation": metrics,
            "selected": improved,
        }
        history.append(record)
        write_json(output / "history.json", history)
        write_json(output / f"validation-epoch-{epoch + 1}.json", predictions)
        torch.save(
            {
                "model": model.state_dict(),
                "optimizer": optimizer.state_dict(),
                "epoch": epoch + 1,
                "best_score": best_score,
                "history": history,
                "rng": torch.get_rng_state(),
                "cuda_rng": torch.cuda.get_rng_state()
                if device.type == "cuda"
                else torch.get_rng_state(),
            },
            output / "last-checkpoint.pt",
        )
        print(json.dumps({"event": "epoch", **record}), flush=True)
    model.load_state_dict(
        torch.load(output / "best-model.pt", map_location=device, weights_only=True)
    )
    final_metrics, predictions = evaluate(
        model, validation, corpus, config["eval_batch_size"]
    )
    write_json(output / "predictions.json", predictions)
    hardware = {
        "platform": platform.platform(),
        "python": platform.python_version(),
        "torch": torch.__version__,
        "cuda_version": torch.version.cuda,
        "device": torch.cuda.get_device_name() if device.type == "cuda" else "cpu",
    }
    result = {
        "run_id": config["run_id"],
        "status": "completed-probe",
        "completed_at": datetime.now(timezone.utc).isoformat(),
        "scope": config.get(
            "scope",
            "Public general-FAQ validation probe; not ecommerce benchmark, not held-out test accuracy",
        ),
        "training_mode": config["training_mode"],
        "parameters": parameter_count,
        "trainable_parameters": 0 if frozen else parameter_count,
        "train_examples": len(training),
        "validation_examples": len(validation),
        "corpus_documents": len(corpus),
        "initial_validation": initial_metrics,
        "selected_validation": final_metrics,
        "selection": "best validation MRR@10 including epoch zero",
        "history": history,
        "elapsed_seconds": time.perf_counter() - start,
        "peak_gpu_allocated_mib": torch.cuda.max_memory_allocated() / 1024**2
        if device.type == "cuda"
        else 0,
        "hardware": hardware,
        "test_evaluated": False,
        "data_sha256": manifest["processed_sha256"],
    }
    write_json(output / "result.json", result)
    summary_dir = (
        Path(config.get("registry_path", "experiments/model-registry.json")).parent
        / "runs"
        / config["run_id"]
    )
    write_json(summary_dir / "result.json", result)
    write_json(summary_dir / "config.json", config)
    write_json(summary_dir / "data-manifest.json", manifest)
    model.backbone.save_pretrained(output / "backbone", safe_serialization=True)
    if isinstance(model, BgeRetriever):
        model.tokenizer.save_pretrained(output / "backbone")
    write_json(
        output / "registry.json",
        {
            "model_id": config["run_id"],
            "task": "faq-retrieval",
            "status": "offline-probe-ready",
            "engine": "pytorch",
            "architecture": config["architecture"],
            "model_path": output.as_posix(),
            "pooling": "last-effective-token"
            if config["architecture"] == "scratch-llama"
            else "cls",
            "tokenizer_type": "train-only-character"
            if config["architecture"] == "scratch-llama"
            else "bge-wordpiece",
            "max_length": config["max_length"],
            "embedding_dim": model.embedding_dim,
            "normalization": "l2",
            "training_mode": config["training_mode"],
            "dataset_sha256": manifest["processed_sha256"],
            "pretrained_revision": config.get("revision"),
            "online_deployed": False,
        },
    )
    registry_path = Path(config.get("registry_path", "experiments/model-registry.json"))
    registry = (
        json.loads(registry_path.read_text(encoding="utf-8"))
        if registry_path.exists()
        else {"version": 1, "items": []}
    )
    registry["items"] = [
        item for item in registry["items"] if item["id"] != config["run_id"]
    ]
    registry["items"].append(
        {
            "id": config["run_id"],
            "label": config["label"],
            "status": "offline-probe-ready",
            "modelVersion": config["run_id"],
            "stage": config.get("stage", "general-faq-probe"),
            "calibrated": False,
            "artifact_dir": output.as_posix(),
            "config_path": (output / "config.json").as_posix(),
            "selected_epoch": max(
                (item["epoch"] for item in history if item["selected"]), default=0
            ),
        }
    )
    write_json(registry_path, registry)
    print(
        json.dumps(
            {
                "event": "completed",
                "run_id": config["run_id"],
                "metrics": final_metrics,
                "parameters": parameter_count,
            }
        ),
        flush=True,
    )
    environment = subprocess.check_output(
        [os.sys.executable, "-m", "pip", "freeze"], text=True
    )
    (summary_dir / "environment.txt").write_text(environment, encoding="utf-8")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", required=True, type=Path)
    parser.add_argument(
        "--resume",
        type=Path,
        help="Trusted local checkpoint; resumes at epoch boundary",
    )
    args = parser.parse_args()
    run(json.loads(args.config.read_text(encoding="utf-8-sig")), args.resume)


if __name__ == "__main__":
    main()
