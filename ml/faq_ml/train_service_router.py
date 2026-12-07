"""Train and select a supervised service routing head using train/dev inputs only."""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import platform
import random
import time
from collections import Counter
from pathlib import Path

import numpy as np
import torch
import transformers
from torch import nn
from torch.nn import functional as F

from .retrieval_models import BgeRetriever
from .service_router import EXTRA_LABELS, char_features, feature_matrix, request_focus


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def dump(path: Path, value: object) -> None:
    path.write_text(
        json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )


def load_examples(config: dict) -> tuple[list[dict], list[str]]:
    examples = []
    augmentation = config.get("contrastiveAugmentation", {})
    context = config.get("businessContext", {})
    rng = random.Random(config["seed"])
    with Path(config["data"]).open(encoding="utf-8", newline="") as source:
        for group in csv.DictReader(source, delimiter="\t"):
            if group["split"] not in ("train", "dev"):
                raise ValueError("Use only train and development examples")
            for text in group["utterances"].split("|"):
                examples.append(
                    {
                        "text": text,
                        "label": group["label"],
                        "split": group["split"],
                        "source": "authored",
                    }
                )
    policies = json.loads(Path(config["knowledge"]).read_text(encoding="utf-8"))
    labels = sorted({entry["id"] for entry in policies} | EXTRA_LABELS)
    # The catalogue is the public retrieval target. Its canonical aliases are training anchors.
    for policy in policies:
        for text in [policy["question"], *policy["aliases"]]:
            label = augmentation.get("catalogue_relabels", {}).get(text, policy["id"])
            examples.append(
                {"text": text, "label": label, "split": "train", "source": "catalogue"}
            )
    for extra_set in [augmentation, context]:
        for label, texts in extra_set.get("extra_authored", {}).items():
            examples.extend(
                {
                    "text": text,
                    "label": label,
                    "split": "train",
                    "source": "contrast-authored",
                }
                for text in texts
            )
    for topic in augmentation.get("vocabulary", []):
        templates = augmentation["creative"]
        if context:
            templates = rng.sample(templates, context["creativeTemplatesPerTopic"])
        for template in templates:
            examples.append(
                {
                    "text": template.format(topic=topic),
                    "label": "out-of-scope",
                    "split": "train",
                    "source": "train-creative-task",
                }
            )
    seen, cleaned = {}, []
    for row in examples:
        key = "".join(c for c in row["text"].casefold() if c.isalnum())
        identity = (row["split"], row["label"])
        if key in seen:
            if seen[key] != identity:
                raise ValueError(f"Inconsistent duplicate: {identity} {seen[key]}")
            continue
        seen[key] = identity
        cleaned.append(row)
    for row in tuple(cleaned):
        if row["split"] == "train" and row["label"] not in {"greeting", "thanks"}:
            start, end = rng.choice(config["train_prefix_suffix"])
            cleaned.append(
                {
                    **row,
                    "text": start + row["text"] + end,
                    "source": "train-register-augmentation",
                }
            )
    for row in tuple(cleaned):
        if (
            not augmentation
            or row["split"] != "train"
            or row["source"] not in {"authored", "contrast-authored"}
        ):
            continue
        if row["label"] not in augmentation["topics"]:
            continue
        if context and rng.random() > context["intentCorrectionProbability"]:
            continue
        others = [
            name
            for label, name in augmentation["topics"].items()
            if label != row["label"]
        ]
        text = rng.choice(augmentation["negated_context"]).format(
            distractor=rng.choice(others), request=row["text"]
        )
        cleaned.append({**row, "text": text, "source": "train-intent-correction"})
    if settings := config.get("product_context_augmentation"):
        context_rng = random.Random(settings["seed"])
        for label in sorted(set(labels) - {"greeting", "thanks"}):
            originals = [
                row
                for row in cleaned
                if row["split"] == "train"
                and row["source"] == "authored"
                and row["label"] == label
            ]
            for row in context_rng.sample(
                originals, min(len(originals), settings["per_label"])
            ):
                form = context_rng.choice(settings["templates"])
                example = form.format(
                    item=context_rng.choice(settings["names"]), text=row["text"]
                )
                cleaned.append(
                    {**row, "text": example, "source": "train-product-context"}
                )
    for split in ("train", "dev"):
        if {e["label"] for e in cleaned if e["split"] == split} != set(labels):
            raise ValueError("Every label must be represented in each split")
    return cleaned, labels


def metrics(logits: torch.Tensor, y: torch.Tensor, labels: list[str]) -> dict:
    winners = logits.argmax(1)
    counts, f1 = {}, []
    for i, label in enumerate(labels):
        truth = y == i
        selected = winners == i
        tp = int((truth & selected).sum())
        count = int(truth.sum())
        f1.append(2 * tp / (count + int(selected.sum())))
        counts[label] = {"correct": tp, "total": count}
    return {
        "accuracy": float((winners == y).float().mean()),
        "correct": int((winners == y).sum()),
        "total": len(y),
        "macroF1": sum(f1) / len(f1),
        "crossEntropy": float(F.cross_entropy(logits, y)),
        "byIntent": counts,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--config", type=Path, default=Path("configs/faq-service-intent-v1.json")
    )
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--augmentation", type=Path)
    parser.add_argument("--business-context", type=Path)
    parser.add_argument("--focus-version", type=int, choices=[1, 2], default=1)
    parser.add_argument("--device", choices=("cuda", "cpu"), default="cuda")
    args = parser.parse_args()
    args.output_dir.mkdir(parents=True, exist_ok=False)
    config = json.loads(args.config.read_text(encoding="utf-8"))
    if args.augmentation:
        config["contrastiveAugmentation"] = json.loads(
            args.augmentation.read_text(encoding="utf-8")
        )
    if args.business_context:
        if not args.augmentation:
            parser.error("Business context extends the contrastive augmentation")
        config["businessContext"] = json.loads(
            args.business_context.read_text(encoding="utf-8")
        )
    start = time.monotonic()
    device = torch.device(args.device)
    torch.set_num_threads(2)
    if device.type == "cuda":
        torch.cuda.set_per_process_memory_fraction(0.4)
        torch.cuda.reset_peak_memory_stats()
    torch.manual_seed(config["seed"])
    examples, labels = load_examples(config)
    use_focus = config.get("businessContext", {}).get("focusInput", False)
    texts = [
        request_focus(e["text"], args.focus_version) if use_focus else e["text"]
        for e in examples
    ]
    y = torch.tensor([labels.index(e["label"]) for e in examples], device=device)
    train = torch.tensor([e["split"] == "train" for e in examples], device=device)
    dev = ~train
    artifact = Path(config["base_artifact"])
    checkpoint = artifact / "best-model.pt"
    if sha(checkpoint) != config["checkpoint_sha256"]:
        raise ValueError("Wrong frozen BGE checkpoint")
    base_config = json.loads((artifact / "config.json").read_text(encoding="utf-8"))
    encoder = BgeRetriever(
        {**base_config, "local_backbone": str(artifact / "backbone")}
    )
    encoder.load_state_dict(
        torch.load(checkpoint, weights_only=True, map_location="cpu")
    )
    encoder.eval().requires_grad_(False).to(device)
    batch = config["encoding_batch"]
    with torch.no_grad():
        embeddings = torch.cat(
            [
                encoder(texts[i : i + batch], "query")
                for i in range(0, len(texts), batch)
            ]
        )
    del encoder
    lexical = char_features(texts, config["lexical_dim"]).to(device)
    mu = embeddings[train].mean(0)
    idf = 1 + torch.log((1 + train.sum()) / (1 + lexical[train].sum(0)))
    weights = 1 / torch.bincount(y[train], minlength=len(labels)).float()
    results, best_key = [], None
    selected = None
    for scale in config["lexical_scales"]:
        x = feature_matrix(embeddings, lexical, mu, idf, scale)
        torch.manual_seed(config["seed"])
        head = nn.Linear(x.shape[1], len(labels), device=device)
        optimizer = torch.optim.AdamW(
            head.parameters(),
            lr=config["learning_rate"],
            weight_decay=config["weight_decay"],
        )
        x_train, y_train = x[train], y[train]
        for _ in range(config["epochs"]):
            optimizer.zero_grad(set_to_none=True)
            loss = F.cross_entropy(head(x_train), y_train, weight=weights)
            loss.backward()
            optimizer.step()
        with torch.no_grad():
            dev_logits = head(x[dev])
            val = metrics(dev_logits, y[dev], labels)
            result = {
                "lexicalScale": scale,
                "train": metrics(head(x_train), y_train, labels),
                "dev": val,
            }
            results.append(result)
            key = (val["macroF1"], val["accuracy"], -val["crossEntropy"])
            if best_key is None or key > best_key:
                best_key, selected = key, result
                head_path = args.output_dir / "head.npz"
                np.savez_compressed(
                    head_path,
                    labels=np.array(labels),
                    weight=head.weight.cpu().numpy(),
                    bias=head.bias.cpu().numpy(),
                    scale=np.array(scale, dtype=np.float32),
                    mean=mu.cpu().numpy(),
                    idf=idf.cpu().numpy(),
                    **({"use_focus": np.array(True)} if use_focus else {}),
                    **(
                        {"focus_version": np.array(args.focus_version)}
                        if args.focus_version > 1
                        else {}
                    ),
                )
                guesses = dev_logits.argmax(1).tolist()
                dev_rows = [
                    {**row, "predicted": labels[guess]}
                    for row, guess in zip(
                        (e for e in examples if e["split"] == "dev"),
                        guesses,
                        strict=True,
                    )
                ]
    dump(args.output_dir / "dev-predictions.json", dev_rows)
    dump(args.output_dir / "candidates.json", results)
    info = {
        "config": config,
        "configSHA256": sha(args.config),
        "selected": selected,
        "augmentationSHA256": sha(args.augmentation) if args.augmentation else None,
        "contextSHA256": sha(args.business_context) if args.business_context else None,
        "focusVersion": args.focus_version if use_focus else None,
        "utterancesSHA256": sha(Path(config["data"])),
        "catalogueSHA256": sha(Path(config["knowledge"])),
        "headSHA256": sha(head_path),
        "frozenBaseSHA256": sha(checkpoint),
        "tokenizerSHA256": sha(artifact / "backbone/tokenizer.json"),
        "baseRevision": base_config["revision"],
        "sampling": dict(Counter(e["split"] + ":" + e["source"] for e in examples)),
        "labels": labels,
        "runtime": {
            "device": torch.cuda.get_device_name()
            if device.type == "cuda"
            else platform.processor(),
            "python": platform.python_version(),
            "torch": torch.__version__,
            "transformers": transformers.__version__,
            "numpy": np.__version__,
            "cuda": torch.version.cuda,
            "peakCudaAllocatedBytes": torch.cuda.max_memory_allocated()
            if device.type == "cuda"
            else 0,
            "seconds": time.monotonic() - start,
        },
    }
    dump(args.output_dir / "result.json", info)
    print(
        json.dumps(
            {
                "selectedScale": selected["lexicalScale"],
                "dev": selected["dev"]["accuracy"],
                "headSHA256": info["headSHA256"],
                "seconds": info["runtime"]["seconds"],
            }
        ),
        flush=True,
    )


if __name__ == "__main__":
    main()
