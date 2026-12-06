"""Bounded, train-only feasibility probe for the public Qwen3 reranking teacher.

Uses yes/no next-token logits with a fixed product instruction. These scores are
ranking signals, not calibrated probabilities that a customer answer is correct.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import random
import time
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


def digest(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def write(path: Path, value: Any) -> None:
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(
        json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    temporary.replace(path)


def run(config_path: Path) -> None:
    config = json.loads(config_path.read_text(encoding="utf-8"))
    output = Path(config["output_dir"])
    if output.exists():
        raise ValueError(
            "Probe output already exists; preserve prior results and use a new run identity"
        )
    directory = Path(config["dataset"])
    # This entry point intentionally has no sealed/test-file option or loader.
    query_path, corpus_path = directory / "queries.jsonl", directory / "corpus.jsonl"
    if (
        digest(query_path) != config["query_file_sha256"]
        or digest(corpus_path) != config["corpus_file_sha256"]
    ):
        raise ValueError("Training data identity mismatch")
    with query_path.open(encoding="utf-8") as source:
        train = [
            row for line in source if (row := json.loads(line))["split"] == "train"
        ]
    if len(train) != config["expected_train_queries"]:
        raise ValueError("Unexpected training-query count")
    selected = random.Random(config["sampling_seed"]).sample(
        sorted(train, key=lambda row: row["id"]), config["sample_train_queries"]
    )
    needed = {
        candidate["document_id"] for row in selected for candidate in row["candidates"]
    }
    corpus = {}
    with corpus_path.open(encoding="utf-8") as source:
        for line in source:
            row = json.loads(line)
            if row["id"] in needed:
                corpus[row["id"]] = row["text"]
    if set(corpus) != needed:
        raise ValueError("Training candidate document missing")
    pairs = [
        {
            "query_id": row["id"],
            "query": row["query"],
            "document_id": candidate["document_id"],
            "label": candidate["label"],
        }
        for row in selected
        for candidate in row["candidates"]
    ]
    model_path = Path(config["local_model"])
    download = json.loads(
        (model_path / "download-manifest.json").read_text(encoding="utf-8")
    )
    if (
        download["model_id"] != config["model_id"]
        or download["revision"] != config["revision"]
    ):
        raise ValueError("Teacher revision mismatch")
    for name, expected in download["files_sha256"].items():
        if digest(model_path / name) != expected:
            raise ValueError("Teacher downloaded-file identity mismatch")
    output.mkdir(parents=True)
    write(output / "config.json", config)
    write(
        output / "sample.json",
        {
            "query_ids": [row["id"] for row in selected],
            "query_count": len(selected),
            "candidate_pairs": len(pairs),
            "unique_products": len(needed),
            "label_counts": dict(Counter(pair["label"] for pair in pairs)),
            "split": "train-only",
            "source_config_sha256": digest(config_path),
            "source_implementation_sha256": digest(Path(__file__)),
            "teacher_files_sha256": download["files_sha256"],
        },
    )
    started_at = datetime.now(timezone.utc).isoformat()
    write(output / "run-state.json", {"status": "started", "started_at": started_at})
    predictions: list[dict[str, Any]] = []
    clock = time.monotonic()
    status, error = "failed", None
    scoring_seconds = 0.0
    query_truncations = 0
    document_truncations = 0
    torch = None
    try:
        import torch
        from transformers import AutoModelForCausalLM, AutoTokenizer

        if not torch.cuda.is_available():
            raise RuntimeError(
                "The predeclared probe requires CUDA; no unreported CPU fallback"
            )
        torch.set_num_threads(config["cpu_threads"])
        torch.cuda.set_per_process_memory_fraction(config["gpu_memory_fraction"])
        tokenizer = AutoTokenizer.from_pretrained(
            model_path, local_files_only=True, padding_side="left"
        )
        no_id, yes_id = [
            tokenizer.convert_tokens_to_ids(value) for value in ("no", "yes")
        ]
        if any(
            tokenizer.encode(value, add_special_tokens=False) != [token_id]
            for value, token_id in (("no", no_id), ("yes", yes_id))
        ):
            raise ValueError("Expected single-token yes/no identities")
        model = (
            AutoModelForCausalLM.from_pretrained(
                model_path,
                local_files_only=True,
                torch_dtype=torch.float16,
                attn_implementation=config["attention"],
            )
            .to("cuda")
            .eval()
        )
        prefix = tokenizer.encode(
            "<|im_start|>system\n"
            + config["system_instruction"]
            + "<|im_end|>\n<|im_start|>user\n<Instruct>: "
            + config["task_instruction"]
            + "\n<Query>: ",
            add_special_tokens=False,
        )
        separator = tokenizer.encode("\n<Document>: ", add_special_tokens=False)
        suffix = tokenizer.encode(
            "<|im_end|>\n<|im_start|>assistant\n<think>\n\n</think>\n\n",
            add_special_tokens=False,
        )

        def inputs(rows: list[dict[str, Any]]) -> dict[str, Any]:
            nonlocal query_truncations, document_truncations
            sequences = []
            for row in rows:
                query_tokens = tokenizer.encode(row["query"], add_special_tokens=False)
                query_truncations += int(len(query_tokens) > config["max_query_tokens"])
                query_tokens = query_tokens[: config["max_query_tokens"]]
                document_tokens = tokenizer.encode(
                    corpus[row["document_id"]], add_special_tokens=False
                )
                budget = (
                    config["max_length"]
                    - len(prefix)
                    - len(query_tokens)
                    - len(separator)
                    - len(suffix)
                )
                if budget < 1:
                    raise ValueError("Prompt exceeds the predeclared context length")
                document_truncations += int(len(document_tokens) > budget)
                sequences.append(
                    prefix
                    + query_tokens
                    + separator
                    + document_tokens[:budget]
                    + suffix
                )
            return tokenizer.pad(
                {"input_ids": sequences}, padding=True, return_tensors="pt"
            ).to("cuda")

        with torch.inference_mode():
            warmup = inputs(pairs[: config["warmup_pairs"]])
            model(**warmup, use_cache=False, logits_to_keep=1)
            torch.cuda.synchronize()
            query_truncations, document_truncations = 0, 0
            scoring_start = time.monotonic()
            with (output / "predictions.jsonl").open("w", encoding="utf-8") as target:
                for offset in range(0, len(pairs), config["batch_size"]):
                    if (
                        time.monotonic() - clock
                        >= config["gpu_slot_wall_limit_seconds"]
                    ):
                        status = "budget-exceeded"
                        break
                    batch = pairs[offset : offset + config["batch_size"]]
                    logits = model(
                        **inputs(batch), use_cache=False, logits_to_keep=1
                    ).logits[:, -1, :]
                    values = (
                        (logits[:, yes_id] - logits[:, no_id]).float().cpu().tolist()
                    )
                    for row, value in zip(batch, values, strict=True):
                        if not math.isfinite(value):
                            raise ValueError("Nonfinite teacher logit")
                        prediction = {
                            key: row[key]
                            for key in ("query_id", "document_id", "label")
                        }
                        prediction["yes_minus_no_logit"] = value
                        predictions.append(prediction)
                        target.write(json.dumps(prediction) + "\n")
                    if offset % 200 == 0:
                        target.flush()
                        print(
                            json.dumps(
                                {
                                    "scored_pairs": len(predictions),
                                    "total_pairs": len(pairs),
                                }
                            ),
                            flush=True,
                        )
                        write(
                            output / "run-state.json",
                            {
                                "status": "running",
                                "started_at": started_at,
                                "scored_pairs": len(predictions),
                                "total_pairs": len(pairs),
                            },
                        )
                else:
                    status = "completed-train-only-feasibility"
            torch.cuda.synchronize()
            scoring_seconds = time.monotonic() - scoring_start
    except Exception as cause:
        error = f"{type(cause).__name__}: {cause}"
    finally:
        grouped: dict[str, dict[str, list[float]]] = defaultdict(
            lambda: defaultdict(list)
        )
        for row in predictions:
            grouped[row["query_id"]][row["label"]].append(row["yes_minus_no_logit"])
        pairwise = []
        for labels in grouped.values():
            if labels["E"] and labels["I"]:
                pairwise.append(
                    sum(
                        (e > i) + 0.5 * (e == i)
                        for e in labels["E"]
                        for i in labels["I"]
                    )
                    / (len(labels["E"]) * len(labels["I"]))
                )
        result = {
            "status": status,
            "started_at": started_at,
            "completed_at": datetime.now(timezone.utc).isoformat(),
            "scope": "train-only feasibility; not heldout evaluation or calibrated answer accuracy",
            "query_count": len(selected),
            "candidate_pairs": len(pairs),
            "scored_pairs": len(predictions),
            "all_pairs_completed": len(predictions) == len(pairs),
            "scoring_seconds": scoring_seconds,
            "scored_pairs_per_second": len(predictions) / scoring_seconds
            if scoring_seconds
            else None,
            "gpu_slot_wall_seconds": time.monotonic() - clock,
            "peak_gpu_allocated_mib": torch.cuda.max_memory_allocated() / 2**20
            if torch is not None and torch.cuda.is_available()
            else None,
            "peak_gpu_reserved_mib": torch.cuda.max_memory_reserved() / 2**20
            if torch is not None and torch.cuda.is_available()
            else None,
            "query_pair_truncations": query_truncations,
            "document_pair_truncations": document_truncations,
            "mean_query_pairwise_E_over_I": sum(pairwise) / len(pairwise)
            if pairwise
            else None,
            "pairwise_eligible_queries": len(pairwise),
            "partial_results_if_budget_or_failure": status
            != "completed-train-only-feasibility",
            "model_revision": config["revision"],
            "predictions_sha256": digest(output / "predictions.jsonl")
            if (output / "predictions.jsonl").exists()
            else None,
            "test_accessed": False,
            "error": error,
        }
        write(output / "result.json", result)
        write(
            output / "run-state.json",
            {
                "status": status,
                "started_at": started_at,
                "completed_at": result["completed_at"],
                "error": error,
            },
        )
        print(json.dumps(result, ensure_ascii=False), flush=True)
    if status != "completed-train-only-feasibility":
        raise RuntimeError(error or status)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--config", type=Path, default=Path("configs/qwen3-product-teacher-probe.json")
    )
    run(parser.parse_args().config)
