"""Train and evaluate local ESCI candidate ranking without treating unjudged items as negatives.

ESCI gains are linear E=1/S=.1/C=.01/I=0. This is not a FAQ-answer accuracy benchmark.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import random
import re
import shutil
import time
from collections import Counter
from pathlib import Path
from typing import Any

os.environ.setdefault("CUBLAS_WORKSPACE_CONFIG", ":4096:8")
os.environ.setdefault("TOKENIZERS_PARALLELISM", "false")
os.environ.setdefault("RAYON_NUM_THREADS", "4")
import torch  # noqa: E402
from torch import nn  # noqa: E402
from .retrieval_data import read_jsonl, train_vocab, normalized, digest  # noqa: E402
from .retrieval_models import BgeRetriever, ScratchRetriever  # noqa: E402
from .train_retrieval import encode, write_json  # noqa: E402
from .training_state import (
    atomic_checkpoint,
    atomic_json,
    begin_training,
    update_state,
    capture_rng,
    restore_rng,
    validate_resume,
)  # noqa: E402
from tokenizers import Tokenizer, models, pre_tokenizers, trainers, decoders  # noqa: E402

GAINS = {"E": 1.0, "S": 0.1, "C": 0.01, "I": 0.0}


def train_product_bpe(
    training: list[dict[str, Any]],
    corpus: dict[str, str],
    output: Path,
    vocab_size: int,
) -> None:
    """Learn lexical segmentation on train questions and train-labelled products only."""
    tokenizer = Tokenizer(models.BPE(unk_token="[UNK]"))
    tokenizer.pre_tokenizer = pre_tokenizers.ByteLevel(add_prefix_space=False)
    tokenizer.decoder = decoders.ByteLevel()
    trainer = trainers.BpeTrainer(
        vocab_size=vocab_size,
        min_frequency=2,
        special_tokens=["[PAD]", "[UNK]", "[BOS]", "[EOS]"],
        initial_alphabet=pre_tokenizers.ByteLevel.alphabet(),
        show_progress=False,
    )
    document_ids = sorted(
        {item["document_id"] for row in training for item in row["candidates"]}
    )

    def texts():
        yield from (row["query"] for row in training)
        yield from (corpus[key] for key in document_ids)

    tokenizer.train_from_iterator(
        texts(), trainer=trainer, length=len(training) + len(document_ids)
    )
    tokenizer.save(str(output / "tokenizer.json"))
    write_json(
        output / "tokenizer-training.json",
        {
            "type": "train-only-byte-bpe",
            "vocab_size": tokenizer.get_vocab_size(),
            "train_queries": len(training),
            "train_documents": len(document_ids),
            "validation_queries_used": False,
            "test_queries_used": False,
            "tokenizer_sha256": digest(output / "tokenizer.json"),
        },
    )


def labels_for(row: dict[str, Any]) -> dict[str, str]:
    return {str(item["document_id"]): item["label"] for item in row["candidates"]}


def load_product_data(
    directory: Path, sealed: bool = False
) -> tuple[list[dict[str, Any]], dict[str, str], dict[str, Any]]:
    manifest = json.loads((directory / "manifest.json").read_text(encoding="utf-8"))
    names = ["corpus.jsonl", "queries-test.sealed.jsonl" if sealed else "queries.jsonl"]
    hashes = {**manifest["output_sha256"], **manifest.get("additional_sha256", {})}
    for name in names:
        if digest(directory / name) != hashes[name]:
            raise ValueError(f"Data hash mismatch: {name}")
    corpus_rows = read_jsonl(directory / "corpus.jsonl")
    corpus = {str(row["id"]): row["text"] for row in corpus_rows}
    rows = read_jsonl(directory / names[1])
    groups, texts, ids = {}, {}, set()
    for row in rows:
        if row["id"] in ids:
            raise ValueError("Duplicate query ID")
        ids.add(row["id"])
        for key, seen in [
            (row["source_group"], groups),
            (normalized(row["query"]), texts),
        ]:
            if key in seen and seen[key] != row["split"]:
                raise ValueError("Query group crosses split")
            seen[key] = row["split"]
        labels = labels_for(row)
        if (
            len(labels) != len(row["candidates"])
            or not labels
            or not set(labels) <= corpus.keys()
        ):
            raise ValueError("Duplicate, empty or missing candidate document")
        if not set(labels.values()) <= GAINS.keys() or not any(
            GAINS[label] for label in labels.values()
        ):
            raise ValueError("Invalid candidate labels")
        if set(row["positive_ids"]) != {
            key for key, label in labels.items() if label == "E"
        }:
            raise ValueError("Exact positives differ from candidate labels")
    return rows, corpus, manifest


def graded_metrics(predictions: list[dict[str, Any]]) -> dict[str, Any]:
    if not predictions:
        raise ValueError("Empty evaluation split")
    ndcg10, ndcgall, hits, rec1, rec5, reciprocal = [], [], [], [], [], []
    for row in predictions:
        labels = row["relevance_labels"]
        ranked = row["top_results"]
        ranked_ids = [item["document_id"] for item in ranked]
        if len(ranked_ids) != len(set(ranked_ids)) or set(ranked_ids) != set(labels):
            raise ValueError(
                "Full judged candidate ranking required exactly once per document"
            )
        gains = [GAINS[labels[item["document_id"]]] for item in ranked]
        ideal = sorted([GAINS[label] for label in labels.values()], reverse=True)

        def dcg(values):
            return sum(
                value / math.log2(index + 2) for index, value in enumerate(values)
            )

        ndcg10.append(dcg(gains[:10]) / dcg(ideal[:10]))
        ndcgall.append(dcg(gains) / dcg(ideal))
        positives = {key for key, label in labels.items() if label == "E"}
        if positives:
            ids = [item["document_id"] for item in ranked]
            hits.append(float(ids[0] in positives))
            rec1.append(len(set(ids[:1]) & positives) / len(positives))
            rec5.append(len(set(ids[:5]) & positives) / len(positives))
            reciprocal.append(
                next(
                    (1 / (i + 1) for i, key in enumerate(ids[:10]) if key in positives),
                    0.0,
                )
            )

    def mean(values):
        return sum(values) / len(values) if values else None

    return {
        "ndcg@10": mean(ndcg10),
        "ndcg_full": mean(ndcgall),
        "exact_hit@1": mean(hits),
        "exact_recall@1": mean(rec1),
        "exact_recall@5": mean(rec5),
        "exact_mrr@10": mean(reciprocal),
        "query_count": len(predictions),
        "eligible_exact_queries": len(hits),
        "without_exact_queries": len(predictions) - len(hits),
    }


@torch.inference_mode()
def evaluate(
    model: nn.Module,
    rows: list[dict[str, Any]],
    corpus: dict[str, str],
    batch_size: int,
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    started = time.perf_counter()
    documents = sorted({key for row in rows for key in labels_for(row)})
    positions = {key: index for index, key in enumerate(documents)}
    vectors = encode(model, [corpus[key] for key in documents], "document", batch_size)
    queries = encode(model, [row["query"] for row in rows], "query", batch_size)
    predictions = []
    for query, row in zip(queries, rows):
        labels = labels_for(row)
        ids = sorted(labels)
        scores = query @ vectors[[positions[key] for key in ids]].T
        ordered = sorted(range(len(ids)), key=lambda i: (-float(scores[i]), ids[i]))
        predictions.append(
            {
                "query_id": row["id"],
                "relevance_labels": labels,
                "positive_ids": row["positive_ids"],
                "top_results": [
                    {"document_id": ids[i], "score": float(scores[i])} for i in ordered
                ],
            }
        )
    return {
        **graded_metrics(predictions),
        "evaluation_seconds": time.perf_counter() - started,
    }, predictions


def words(text: str) -> list[str]:
    return re.findall(r"[a-z0-9]+", text.casefold())


def sampled_query_loss(
    scores: torch.Tensor, chosen: list[tuple[list[str], list[str]]], ids: list[str]
) -> torch.Tensor:
    """Only a query's sampled judged E/I contributes; no cross-query negatives."""
    positive_mask = torch.tensor(
        [[key in pos for key in ids] for pos, _ in chosen], device=scores.device
    )
    eligible_mask = torch.tensor(
        [[key in pos + neg for key in ids] for pos, neg in chosen], device=scores.device
    )
    return (
        torch.logsumexp(scores.masked_fill(~eligible_mask, float("-inf")), dim=1)
        - torch.logsumexp(scores.masked_fill(~positive_mask, float("-inf")), dim=1)
    ).mean()


def bm25(
    rows: list[dict[str, Any]], corpus: dict[str, str]
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    terms = {key: Counter(words(text)) for key, text in corpus.items()}
    df = Counter(term for counts in terms.values() for term in counts)
    lengths = {key: sum(counts.values()) for key, counts in terms.items()}
    average = sum(lengths.values()) / len(lengths)
    predictions = []
    for row in rows:
        labels = labels_for(row)
        scores = {}
        for key in labels:
            scores[key] = sum(
                math.log(1 + (len(corpus) - df[term] + 0.5) / (df[term] + 0.5))
                * terms[key][term]
                * 2.2
                / (terms[key][term] + 1.2 * (0.25 + 0.75 * lengths[key] / average))
                for term in set(words(row["query"]))
                if terms[key][term]
            )
        predictions.append(
            {
                "query_id": row["id"],
                "relevance_labels": labels,
                "positive_ids": row["positive_ids"],
                "top_results": [
                    {"document_id": key, "score": scores[key]}
                    for key in sorted(scores, key=lambda key: (-scores[key], key))
                ],
            }
        )
    return graded_metrics(predictions), predictions


def input_encoder_hashes(config: dict[str, Any], output: Path) -> dict[str, str]:
    if config["architecture"] == "scratch-llama":
        paths = [
            output
            / (
                "tokenizer.json"
                if config.get("tokenizer_type") == "train-only-byte-bpe"
                else "vocabulary.json"
            )
        ]
    elif config["architecture"] == "bm25-word":
        paths = []
    else:
        paths = [
            Path(config["local_backbone"]) / name
            for name in [
                "tokenizer.json",
                "tokenizer_config.json",
                "special_tokens_map.json",
                "vocab.txt",
                "config.json",
            ]
        ]
    return {path.as_posix(): digest(path) for path in paths}


def frozen_identity(config: dict[str, Any]) -> dict[str, Any]:
    """Check identity using metadata only, without reading held-out questions or labels."""
    output = Path(config["output_dir"])
    saved_config = json.loads((output / "config.json").read_text(encoding="utf-8"))
    saved_manifest = json.loads(
        (output / "data-manifest.json").read_text(encoding="utf-8")
    )
    manifest = json.loads(
        (Path(config["dataset"]) / "manifest.json").read_text(encoding="utf-8")
    )
    result = json.loads((output / "result.json").read_text(encoding="utf-8"))

    def training_identity(value):
        return {
            "dataset_id": value["dataset_id"],
            "revision": value["revision"],
            "output_sha256": value["output_sha256"],
            "sealed_sha256": value["additional_sha256"]["queries-test.sealed.jsonl"],
        }

    # The separate 500-product UI sample may change without changing experimental data.
    if config != saved_config or training_identity(manifest) != training_identity(
        saved_manifest
    ):
        raise ValueError("Configuration or dataset identity changed after training")
    if result["data_sha256"] != manifest["output_sha256"]:
        raise ValueError("Result data identity does not match frozen dataset")
    return {
        "config": config,
        "manifest_sha256": digest(output / "data-manifest.json"),
        "result_sha256": digest(output / "result.json"),
        "input_encoder_files_sha256": input_encoder_hashes(config, output),
        "implementation_sha256": {
            name: digest(Path(__file__).parent / name)
            for name in [
                "product_ranking.py",
                "retrieval_models.py",
                "retrieval_data.py",
                "train_retrieval.py",
                "training_state.py",
            ]
        },
        "checkpoint_sha256": None
        if config["architecture"] == "bm25-word"
        else digest(output / "best-model.pt"),
        "protocol": "local-official-train-query-holdout; judged-candidates; linear E1/S.1/C.01/I0; nDCG@10 primary; no post-test tuning",
    }


def validate_selected_run(config: dict[str, Any]) -> dict[str, Any]:
    """Automatic per-run consistency checks, without suite membership or approval dependencies."""
    output = Path(config["output_dir"])
    if any(
        (output / name).exists()
        for name in ["sealed-test-result.json", "sealed-test-predictions.json"]
    ):
        raise ValueError(
            "Held-out output already exists; do not overwrite or reevaluate it"
        )
    current = frozen_identity(config)
    record_path = output / "evaluation-freeze.json"
    expected = json.loads(record_path.read_text(encoding="utf-8"))
    for key in [
        "config",
        "manifest_sha256",
        "result_sha256",
        "input_encoder_files_sha256",
        "checkpoint_sha256",
    ]:
        if current[key] != expected[key]:
            raise ValueError(f"Selected development artifact changed: {key}")
    manifest = json.loads(
        (Path(config["dataset"]) / "manifest.json").read_text(encoding="utf-8")
    )
    for name, expected_hash in manifest["output_sha256"].items():
        if "sealed" in name:
            raise ValueError("Development hashes unexpectedly include held-out records")
        if digest(Path(config["dataset"]) / name) != expected_hash:
            raise ValueError(f"Development/corpus data changed after selection: {name}")
    result = json.loads((output / "result.json").read_text(encoding="utf-8"))
    if not result.get("status", "").startswith("completed") or result.get(
        "test_evaluated"
    ):
        raise ValueError("A completed development selection is required")
    if "initial_validation" in result:
        choices = [(0, result["initial_validation"]["ndcg@10"])] + [
            (row["epoch"], row["validation"]["ndcg@10"])
            for row in result.get("history", [])
        ]
        if max(choices, key=lambda item: item[1])[0] != result["selected_epoch"]:
            raise ValueError(
                "Checkpoint was not selected by the declared development metric"
            )
    return {
        "selection_record_sha256": digest(record_path),
        "checkpoint_sha256": current["checkpoint_sha256"],
        "input_encoder_files_sha256": current["input_encoder_files_sha256"],
        "evaluation_implementation_sha256": current["implementation_sha256"],
        "implementation_changed_since_selection_record": current[
            "implementation_sha256"
        ]
        != expected.get("implementation_sha256"),
    }


def freeze(config: dict[str, Any]) -> None:
    destination = Path(config["output_dir"]) / "evaluation-freeze.json"
    if destination.exists():
        raise ValueError("Already frozen; do not replace a held-out evaluation freeze")
    write_json(destination, frozen_identity(config))
    print(
        json.dumps(
            {"event": "configuration-checkpoint-frozen", "run_id": config["run_id"]}
        ),
        flush=True,
    )


def run(
    config: dict[str, Any], sealed: bool = False, resume: Path | None = None
) -> None:
    directory = Path(config["dataset"])
    output = Path(config["output_dir"])
    if sealed and resume is not None:
        raise ValueError(
            "Training resume and held-out evaluation are separate operations"
        )
    provenance = validate_selected_run(config) if sealed else None
    if not sealed and (output / "result.json").exists():
        raise ValueError("Completed run must not be overwritten")
    rows, corpus, manifest = load_product_data(directory, sealed)
    training = [row for row in rows if row["split"] == "train"]
    validation = [
        row for row in rows if row["split"] == ("test" if sealed else "validation")
    ]
    output.mkdir(parents=True, exist_ok=True)
    if not sealed and resume is None:
        write_json(output / "config.json", config)
        write_json(output / "data-manifest.json", manifest)
        source_directory = output / "training-source"
        source_directory.mkdir(exist_ok=True)
        source_hashes = {}
        for name in [
            "product_ranking.py",
            "retrieval_models.py",
            "retrieval_data.py",
            "train_retrieval.py",
            "training_state.py",
        ]:
            source = Path(__file__).parent / name
            shutil.copy2(source, source_directory / name)
            source_hashes[name] = digest(source)
        write_json(output / "training-implementation-sha.json", source_hashes)
    if resume is not None:
        if config != json.loads((output / "config.json").read_text(encoding="utf-8")):
            raise ValueError("Resume configuration differs from this run")
    evaluation_file = output / ("sealed-test-result.json" if sealed else "result.json")
    if evaluation_file.exists():
        raise ValueError("Evaluation already exists; do not rerun held-out selection")
    if config["architecture"] == "bm25-word":
        metrics, predictions = bm25(validation, corpus)
        result = {
            "run_id": config["run_id"],
            "status": "completed-local-heldout" if sealed else "completed-development",
            "metrics" if sealed else "selected_validation": metrics,
            "parameters": None,
            "selected_epoch": 0,
            "test_evaluated": sealed,
            "data_sha256": manifest["output_sha256"],
            "heldout_sha256": manifest["additional_sha256"]["queries-test.sealed.jsonl"]
            if sealed
            else None,
            "official_test_used": False,
            "evaluation_provenance": provenance,
        }
        write_json(
            output / ("sealed-test-predictions.json" if sealed else "predictions.json"),
            predictions,
        )
        atomic_json(evaluation_file, result)
        if not sealed:
            freeze(config)
        return
    torch.set_num_threads(config["cpu_threads"])
    random.seed(config["seed"])
    torch.manual_seed(config["seed"])
    torch.use_deterministic_algorithms(True, warn_only=True)
    device = torch.device(config.get("device", "cuda"))
    if device.type == "cuda":
        free, total = torch.cuda.mem_get_info()
        if free < 2 * 1024**3:
            raise RuntimeError("Not enough free GPU memory")
        torch.cuda.set_per_process_memory_fraction(
            min(config["gpu_memory_fraction"], (free - 1024**3) / total)
        )
        torch.cuda.reset_peak_memory_stats()

    def gpu_peak_mib() -> float:
        return (
            torch.cuda.max_memory_allocated() / 1024**2
            if device.type == "cuda"
            else 0.0
        )

    if config["architecture"] == "scratch-llama":
        if config.get("tokenizer_type") == "train-only-byte-bpe":
            if not sealed and resume is None:
                if config.get("tokenizer_source"):
                    source_tokenizer = Path(config["tokenizer_source"])
                    if digest(source_tokenizer) != config["tokenizer_source_sha256"]:
                        raise ValueError("Fixed train-only BPE tokenizer changed")
                    shutil.copy2(source_tokenizer, output / "tokenizer.json")
                    write_json(
                        output / "tokenizer-training.json",
                        {
                            "type": "train-only-byte-bpe",
                            "reused_train_only_tokenizer": source_tokenizer.as_posix(),
                            "tokenizer_sha256": digest(source_tokenizer),
                            "vocab_size": config["vocab_limit"],
                            "validation_queries_used": False,
                            "test_queries_used": False,
                        },
                    )
                else:
                    train_product_bpe(training, corpus, output, config["vocab_limit"])
            vocab = {}
        elif sealed or resume is not None:
            vocab = json.loads((output / "vocabulary.json").read_text(encoding="utf-8"))
        else:
            # Train-only question text and every train-labelled document, excluding all val/test query text.
            vocab_rows = [
                {
                    "query": row["query"],
                    "positive_id": item["document_id"],
                    "split": "train",
                }
                for row in training
                for item in row["candidates"]
            ]
            vocab = train_vocab(vocab_rows, corpus, config["vocab_limit"])
            write_json(output / "vocabulary.json", vocab)
        model = ScratchRetriever(
            vocab, {**config, "local_tokenizer": str(output / "tokenizer.json")}
        )
    else:
        model = BgeRetriever(config)
    model = model.to(device)
    if sealed:
        model.load_state_dict(
            torch.load(output / "best-model.pt", map_location=device, weights_only=True)
        )
        metrics, predictions = evaluate(
            model, validation, corpus, config["eval_batch_size"]
        )
        write_json(
            evaluation_file,
            {
                "run_id": config["run_id"],
                "status": "completed-local-heldout",
                "test_evaluated": True,
                "metrics": metrics,
                "checkpoint_sha256": digest(output / "best-model.pt"),
                "data_sha256": manifest["output_sha256"],
                "heldout_sha256": manifest["additional_sha256"][
                    "queries-test.sealed.jsonl"
                ],
                "official_test_used": False,
                "candidate_protocol": "per-query-judged-full-list",
                "linear_gains": GAINS,
                "evaluation_provenance": provenance,
            },
        )
        write_json(output / "sealed-test-predictions.json", predictions)
        return
    started = time.perf_counter()
    parameters = sum(p.numel() for p in model.parameters())
    checkpoint = None
    start_epoch = 0
    if resume is not None:
        checkpoint = torch.load(resume, map_location="cpu", weights_only=True)
        validate_resume(
            checkpoint,
            config,
            manifest["output_sha256"],
            input_encoder_hashes(config, output),
            output,
        )
        model.load_state_dict(checkpoint["model"])
        initial, history = checkpoint["initial_validation"], checkpoint["history"]
        best, selected_epoch = checkpoint["best_score"], checkpoint["selected_epoch"]
        best_file = checkpoint["best_checkpoint_file"]
        start_epoch = checkpoint["epoch"]
        shutil.copy2(output / best_file, output / "best-model.pt")
        atomic_json(output / "history.json", history)
    else:
        initial, predictions = evaluate(
            model, validation, corpus, config["eval_batch_size"]
        )
        write_json(output / "initial-validation.json", initial)
        write_json(output / "initial-predictions.json", predictions)
        best_file = "best-model-epoch-0.pt"
        atomic_checkpoint(output / best_file, model.state_dict())
        shutil.copy2(output / best_file, output / "best-model.pt")
        best, selected_epoch, history = initial["ndcg@10"], 0, []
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
    if checkpoint is not None:
        if optimizer is None:
            raise ValueError("A frozen baseline has no training optimizer to resume")
        optimizer.load_state_dict(checkpoint["optimizer"])
    # Candidate selection consults only this training query's judged E and I labels.
    candidate_pool = {}
    removed_collisions = 0
    for row in training:
        labels = labels_for(row)
        positives = [key for key, label in labels.items() if label == "E"]
        negatives = [key for key, label in labels.items() if label == "I"]
        signatures = dict(
            zip(
                positives + negatives,
                model.document_signatures(
                    [corpus[key] for key in positives + negatives]
                ),
            )
        )
        positive_signatures = {signatures[key] for key in positives}
        filtered = [
            key for key in negatives if signatures[key] not in positive_signatures
        ]
        removed_collisions += len(negatives) - len(filtered)
        query_terms = set(words(row["query"]))
        filtered.sort(
            key=lambda key: (
                -len(query_terms & set(words(corpus[key])))
                / math.sqrt(max(1, len(set(words(corpus[key]))))),
                key,
            )
        )
        if positives and filtered:
            candidate_pool[row["id"]] = (positives, filtered)
    effective = [row for row in training if row["id"] in candidate_pool]
    write_json(
        output / "training-audit.json",
        {
            "train_queries": len(training),
            "eligible_queries": len(effective),
            "truncated_E_I_collisions_removed": removed_collisions,
            "loss": "Per-query multi-positive InfoNCE; only sampled judged E/I eligible; S/C and unjudged masked",
            "sampling": config.get("negative_sampling", "judged-lexical-hard"),
            "positive_cap": 4,
            "negative_cap": 4,
        },
    )
    print(
        json.dumps(
            {
                "event": "start",
                "run_id": config["run_id"],
                "parameters": parameters,
                "train": len(effective),
                "validation": len(validation),
                "initial": initial,
            }
        ),
        flush=True,
    )
    if checkpoint is not None:
        restore_rng(checkpoint["rng"])
    for epoch in range(start_epoch, 0 if frozen else config["epochs"]):
        update_state(
            output,
            "running",
            phase="training",
            epoch=epoch + 1,
            last_completed_epoch=epoch,
        )
        model.train()
        shuffled = list(effective)
        rng = random.Random(config["seed"] + epoch)
        negative_rng = random.Random(config["seed"] + 100000 + epoch)
        rng.shuffle(shuffled)
        positive_trace = hashlib.sha256()
        losses = []
        epoch_start = time.perf_counter()
        for offset in range(0, len(shuffled), config["batch_size"]):
            batch = shuffled[offset : offset + config["batch_size"]]
            chosen = []
            for row in batch:
                positives, negatives = candidate_pool[row["id"]]
                pos = rng.sample(positives, min(4, len(positives)))
                positive_trace.update(
                    (
                        json.dumps(
                            {"query_id": row["id"], "positive_ids": pos}, sort_keys=True
                        )
                        + "\n"
                    ).encode()
                )
                neg = (
                    negative_rng.sample(negatives, min(4, len(negatives)))
                    if config.get("negative_sampling") == "judged-random"
                    else negatives[:4]
                )
                chosen.append((pos, neg))
            ids = list(dict.fromkeys(key for pos, neg in chosen for key in pos + neg))
            optimizer.zero_grad(set_to_none=True)
            q = model([row["query"] for row in batch], "query")
            d = model([corpus[key] for key in ids], "document")
            scores = q @ d.T / config["temperature"]
            loss = sampled_query_loss(scores, chosen, ids)
            if not torch.isfinite(loss):
                raise FloatingPointError("Non-finite contrastive training loss")
            loss.backward()
            nn.utils.clip_grad_norm_(
                model.parameters(), config.get("gradient_clip", 1.0)
            )
            optimizer.step()
            losses.append(float(loss.detach()))
            if offset % (config["batch_size"] * 64) == 0:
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
        if metrics["ndcg@10"] > best:
            best = metrics["ndcg@10"]
            selected_epoch = epoch + 1
            best_file = f"best-model-epoch-{epoch + 1}.pt"
            atomic_checkpoint(output / best_file, model.state_dict())
            shutil.copy2(output / best_file, output / "best-model.pt")
        record = {
            "epoch": epoch + 1,
            "mean_train_loss": sum(losses) / len(losses),
            "training_seconds": training_seconds,
            "positive_sampling_sha256": positive_trace.hexdigest(),
            "validation": metrics,
        }
        history.append(record)
        atomic_json(output / "history.json", history)
        write_json(output / f"validation-epoch-{epoch + 1}.json", predictions)
        atomic_checkpoint(
            output / "last-checkpoint.pt",
            {
                "checkpoint_schema": 2,
                "model": model.state_dict(),
                "optimizer": optimizer.state_dict(),
                "epoch": epoch + 1,
                "config": config,
                "data_sha256": manifest["output_sha256"],
                "input_encoder_files_sha256": input_encoder_hashes(config, output),
                "history": history,
                "initial_validation": initial,
                "best_score": best,
                "selected_epoch": selected_epoch,
                "best_checkpoint_file": best_file,
                "best_checkpoint_sha256": digest(output / best_file),
                "rng": capture_rng(include_cuda=device.type == "cuda"),
                "peak_gpu_allocated_mib": max(
                    gpu_peak_mib(),
                    checkpoint.get("peak_gpu_allocated_mib", 0) if checkpoint else 0,
                ),
            },
        )
        update_state(
            output, "running", phase="epoch-committed", last_completed_epoch=epoch + 1
        )
        print(json.dumps({"event": "epoch", **record}), flush=True)
    model.load_state_dict(
        torch.load(output / "best-model.pt", map_location=device, weights_only=True)
    )
    metrics, predictions = evaluate(
        model, validation, corpus, config["eval_batch_size"]
    )
    result = {
        "run_id": config["run_id"],
        "status": "completed-development",
        "scope": "English real-product local judged-candidate ranking; query-disjoint warm-product development; not FAQ answer accuracy or official test",
        "parameters": parameters,
        "training_mode": config["training_mode"],
        "train_examples": len(training),
        "validation_examples": len(validation),
        "corpus_documents": len(corpus),
        "initial_validation": initial,
        "selected_validation": metrics,
        "selection": "best development linear-gain nDCG@10 including epoch zero",
        "selected_epoch": selected_epoch,
        "history": history,
        "elapsed_seconds": time.perf_counter() - started,
        "elapsed_seconds_scope": "current process after initialization",
        "resumed_from_epoch": start_epoch,
        "peak_gpu_allocated_mib": max(
            gpu_peak_mib(),
            checkpoint.get("peak_gpu_allocated_mib", 0) if checkpoint else 0,
        ),
        "hardware": {
            "device": torch.cuda.get_device_name() if device.type == "cuda" else "cpu",
            "torch": torch.__version__,
        },
        "test_evaluated": False,
        "data_sha256": manifest["output_sha256"],
    }
    write_json(output / "predictions.json", predictions)
    model.backbone.save_pretrained(output / "backbone", safe_serialization=True)
    if isinstance(model, BgeRetriever):
        model.tokenizer.save_pretrained(output / "backbone")
    atomic_json(evaluation_file, result)
    freeze(config)
    print(
        json.dumps(
            {"event": "completed", "run_id": config["run_id"], "metrics": metrics}
        ),
        flush=True,
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, required=True)
    parser.add_argument(
        "--resume",
        type=Path,
        help="Resume this run's committed epoch checkpoint; restores optimizer, selection and RNG",
    )
    parser.add_argument(
        "--freeze",
        action="store_true",
        help="Freeze config, dataset, result and checkpoint identities without reading held-out labels",
    )
    parser.add_argument(
        "--evaluate-sealed",
        action="store_true",
        help="Only after configuration/checkpoint freeze; one-time local heldout evaluation",
    )
    args = parser.parse_args()
    if sum([args.freeze, args.evaluate_sealed, args.resume is not None]) > 1:
        parser.error(
            "Freeze, held-out evaluation and training resume are separate operations"
        )
    config = json.loads(args.config.read_text(encoding="utf-8"))
    if args.freeze:
        if args.evaluate_sealed:
            parser.error("Freeze and held-out evaluation are separate steps")
        freeze(config)
        return
    if args.evaluate_sealed:
        run(config, sealed=True)
        return
    begin_training(config, args.resume)
    output = Path(config["output_dir"])
    try:
        update_state(output, "running", phase="preparing-data")
        run(config, resume=args.resume)
        update_state(
            output,
            "completed",
            phase="development-complete",
            last_completed_epoch=config["epochs"],
        )
    except BaseException as error:
        update_state(
            output,
            "failed",
            phase="failed",
            error_type=type(error).__name__,
            error_summary=str(error)[:1000],
        )
        raise


if __name__ == "__main__":
    main()
