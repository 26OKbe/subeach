"""Audit the train-only product BPE and actual scratch input contract on CPU."""

from __future__ import annotations

import hashlib
import json
import os
import random
import sys
from pathlib import Path

os.environ["TOKENIZERS_PARALLELISM"] = "false"
ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "ml"))
import torch  # noqa: E402
from tokenizers import Tokenizer  # noqa: E402
from faq_ml.retrieval_models import ScratchRetriever  # noqa: E402


def read(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def rows(path):
    with path.open(encoding="utf-8") as stream:
        return [json.loads(line) for line in stream if line.strip()]


def main():
    config = read(ROOT / "configs/scratch-modern-esci-us-s42.json")
    output = ROOT / config["output_dir"]
    tokenizer_path = output / "tokenizer.json"
    metadata = read(output / "tokenizer-training.json")
    tokenizer = Tokenizer.from_file(str(tokenizer_path))
    tokenizer.no_truncation()
    dataset = ROOT / config["dataset"]
    queries = rows(dataset / "queries.jsonl")
    corpus = {row["id"]: row["text"] for row in rows(dataset / "corpus.jsonl")}
    training = [row for row in queries if row["split"] == "train"]
    train_ids = {item["document_id"] for row in training for item in row["candidates"]}
    checks = {
        "declared_train_queries_match": metadata["train_queries"] == len(training),
        "declared_train_documents_match": metadata["train_documents"] == len(train_ids),
        "no_validation_or_test_query_training_declared": not metadata[
            "validation_queries_used"
        ]
        and not metadata["test_queries_used"],
        "tokenizer_hash_matches": metadata["tokenizer_sha256"]
        == hashlib.sha256(tokenizer_path.read_bytes()).hexdigest(),
        "vocab_8000": tokenizer.get_vocab_size() == config["vocab_limit"] == 8000,
        "special_ids": [
            tokenizer.token_to_id(token)
            for token in ("[PAD]", "[UNK]", "[BOS]", "[EOS]")
        ]
        == [0, 1, 2, 3],
    }
    stats = {}
    for split in ("train", "validation"):
        subset = [row for row in queries if row["split"] == split]
        ids = sorted(
            {item["document_id"] for row in subset for item in row["candidates"]}
        )
        selected = (
            random.Random(20261207).sample(ids, min(1024, len(ids)))
            if split == "train"
            else ids
        )
        split_stats = {}
        for kind, texts in (
            ("query", [row["query"] for row in subset]),
            ("document", [corpus[key] for key in selected]),
        ):
            lengths, unknowns = [], 0
            for offset in range(0, len(texts), 64):
                encodings = tokenizer.encode_batch(
                    texts[offset : offset + 64], add_special_tokens=False
                )
                lengths.extend(len(item.ids) + 2 for item in encodings)
                unknowns += sum(item.ids.count(1) for item in encodings)
            split_stats[kind] = {
                "evaluated": len(lengths),
                "sampled": split == "train" and kind == "document",
                "unknown_tokens": unknowns,
                "truncated_at_192_including_bos_eos": sum(
                    length > 192 for length in lengths
                ),
                "truncation_fraction": sum(length > 192 for length in lengths)
                / len(lengths),
                "mean_tokens_including_bos_eos": sum(lengths) / len(lengths),
            }
        stats[split] = split_stats
    torch.set_num_threads(2)
    torch.manual_seed(0)
    model = ScratchRetriever(
        {}, {**config, "local_tokenizer": str(tokenizer_path)}
    ).eval()
    probe_texts = ["wireless mouse", "[PAD] wireless mouse", "battery " * 500]
    signatures = model.document_signatures(probe_texts)
    checks["actual_special_and_length_contract"] = all(
        row[0] == 2 and row[-1] == 3 and len(row) <= 192 for row in signatures
    )
    with torch.inference_mode():
        actual = model(probe_texts)
        longest = max(map(len, signatures))
        ids = torch.tensor(
            [list(row) + [0] * (longest - len(row)) for row in signatures]
        )
        lengths = torch.tensor([len(row) for row in signatures])
        mask = torch.arange(longest).unsqueeze(0) < lengths.unsqueeze(1)
        hidden = model.backbone(
            input_ids=ids, attention_mask=mask.long(), use_cache=False
        ).last_hidden_state
        manual = hidden[torch.arange(len(signatures)), lengths - 1]
        manual = manual / manual.norm(dim=1, keepdim=True)
    checks["literal_pad_keeps_actual_sequence_positions"] = torch.allclose(
        actual, manual, atol=1e-6
    )
    checks["vectors_normalized_512"] = tuple(actual.shape) == (
        3,
        512,
    ) and torch.allclose(actual.norm(dim=1), torch.ones(3), atol=1e-6)
    report = {
        "scope": "CPU encoding contract and train-only preparation source/metadata review; fresh random model, no checkpoint test or model selection",
        "checks": checks,
        "passed": all(checks.values()),
        "parameter_count": sum(parameter.numel() for parameter in model.parameters()),
        "tokenizer_sha256": metadata["tokenizer_sha256"],
        "splits": stats,
    }
    (ROOT / "work/review/product-bpe-audit.json").write_text(
        json.dumps(report, indent=2) + "\n", encoding="utf-8"
    )
    print(json.dumps(report, indent=2))
    if not report["passed"]:
        raise AssertionError("Scratch BPE input contract failed")


if __name__ == "__main__":
    main()
