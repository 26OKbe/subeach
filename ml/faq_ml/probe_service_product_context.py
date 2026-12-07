"""Fit one train-only context augmentation and evaluate two frozen intent heads on paired probes."""

import argparse
import csv
import json
import subprocess
import sys
import unicodedata
from pathlib import Path

import torch

from .retrieval_models import BgeRetriever
from .service_router import ServiceRouter
from .train_service_router import dump, load_examples, sha

RUN = Path("experiments/generalization-faq-context-v1")
BASE = Path("configs/faq-service-intent-v1.json")
DATA = Path("data/training/faq-service-intent-v1")
STAGE = Path("work/faq-context-study-v1")
HEAD = Path("data/models/bge-service-intent-v1/head.npz")


def normalized(text: str) -> str:
    return "".join(
        c for c in unicodedata.normalize("NFKC", text).casefold() if c.isalnum()
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("operation", choices=["train", "evaluate"])
    args = parser.parse_args()
    recipe = json.loads((RUN / "recipe.json").read_bytes())
    config = json.loads(BASE.read_bytes())
    config["product_context_augmentation"] = {
        k: recipe[k] for k in ("seed", "per_label", "names", "templates")
    }
    STAGE.mkdir(parents=True, exist_ok=True)
    candidate = STAGE / "candidate"
    challenge = RUN / "challenge.tsv"
    frozen = STAGE / "inputs.json"
    identity = {
        f.name: sha(f)
        for f in (
            RUN / "protocol.md",
            RUN / "recipe.json",
            challenge,
            BASE,
            HEAD,
            DATA / "utterances.tsv",
            DATA / "contrastive.json",
            DATA / "business-context.json",
        )
    }
    if args.operation == "train":
        if frozen.exists():
            raise SystemExit(
                "A frozen run already exists, see work/faq-context-study-v1."
            )
        dump(frozen, identity)
        cfg = STAGE / "config.json"
        dump(cfg, config)
        subprocess.run(
            [
                sys.executable,
                "-m",
                "ml.faq_ml.train_service_router",
                "--config",
                str(cfg),
                "--augmentation",
                str(DATA / "contrastive.json"),
                "--business-context",
                str(DATA / "business-context.json"),
                "--focus-version",
                "2",
                "--device",
                "cpu",
                "--output-dir",
                str(candidate),
            ],
            check=True,
        )
        return
    if (
        identity != json.loads(frozen.read_bytes())
        or (RUN / "predictions.jsonl").exists()
    ):
        raise SystemExit("An input changed or the challenge was already evaluated.")
    config["contrastiveAugmentation"] = json.loads(
        (DATA / "contrastive.json").read_bytes()
    )
    config["businessContext"] = json.loads(
        (DATA / "business-context.json").read_bytes()
    )
    examples, _ = load_examples(config)
    known = {normalized(x["text"]) for x in examples}
    policies = [p["id"] for p in json.loads(Path(config["knowledge"]).read_bytes())]
    items, duplicates = [], []
    for i, case in enumerate(
        csv.DictReader(challenge.read_text("utf8").splitlines(), delimiter="\t")
    ):
        name = recipe["holdout_names"][i % len(recipe["holdout_names"])]
        template = recipe["holdout_templates"][i % len(recipe["holdout_templates"])]
        paired = template.format(item=name, text=case["plain"])
        if normalized(case["plain"]) in known or normalized(paired) in known:
            duplicates.append(i + 1)
            continue
        items.append({**case, "context": paired, "row": i + 1})
    artifact = Path(config["base_artifact"])
    weights = artifact / "best-model.pt"
    assert sha(weights) == config["checkpoint_sha256"]
    torch.set_num_threads(2)
    net = BgeRetriever(
        {
            **json.loads((artifact / "config.json").read_bytes()),
            "local_backbone": str(artifact / "backbone"),
        }
    )
    net.load_state_dict(torch.load(weights, weights_only=True, map_location="cpu"))
    net.eval()
    result = {
        "newTrainingRows": sum(
            x["source"] == "train-product-context" for x in examples
        ),
        "trainRows": sum(x["split"] == "train" for x in examples),
        "excludedExactDuplicates": duplicates,
        "pairs": len(items),
        "protocolHashes": identity,
        "models": {},
    }
    candidate_state = json.loads((candidate / "result.json").read_bytes())
    models = {
        "deployed": (HEAD, identity[HEAD.name]),
        "augmentation": (candidate / "head.npz", candidate_state["headSHA256"]),
    }
    result["candidateDev"] = candidate_state["selected"]["dev"]
    with torch.inference_mode():
        for name, (path, digest) in models.items():
            head = ServiceRouter(path, digest, policies)
            for field in ("plain", "context"):
                texts = [head.input_text(x[field]) for x in items]
                embeddings = torch.cat(
                    [net(texts[i : i + 16], "query") for i in range(0, len(texts), 16)]
                )
                for row, e, t in zip(items, embeddings, texts, strict=True):
                    row.setdefault(name, {})[field] = head.predict(e[None], t)["label"]
            result["models"][name] = {
                "sha256": digest,
                **{
                    f: sum(row[name][f] == row["label"] for row in items)
                    for f in ("plain", "context")
                },
                "both": sum(
                    row[name]["plain"] == row[name]["context"] == row["label"]
                    for row in items
                ),
            }
    with (RUN / "predictions.jsonl").open("x", encoding="utf8") as dest:
        for row in items:
            dest.write(json.dumps(row, ensure_ascii=False) + "\n")
    result["predictionsSHA256"] = sha(RUN / "predictions.jsonl")
    dump(RUN / "result.json", result)
    print(
        json.dumps(
            {"pairs": len(items), "excluded": duplicates, "scores": result["models"]},
            ensure_ascii=False,
        )
    )


if __name__ == "__main__":
    main()
