"""Replay the hard run's positive sampler and compare the ablation's recorded runtime trace."""

import hashlib
import json
import random
from pathlib import Path

from .retrieval_data import read_jsonl
from .summarize_stage2 import read, write_json


def main():
    hard = Path("artifacts/bge-en-finetune-esci-us-s42")
    ablation = Path("artifacts/bge-en-random-neg-esci-us-s42")
    config = read(hard / "config.json")
    audit = read(hard / "training-audit.json")
    training = [
        row
        for row in read_jsonl(Path(config["dataset"]) / "queries.jsonl")
        if row["split"] == "train"
    ]
    if audit["eligible_queries"] != len(training):
        raise ValueError("Cannot replay without the exact eligible-query subset")
    history = read(ablation / "history.json")
    records = []
    for epoch in range(config["epochs"]):
        rng = random.Random(config["seed"] + epoch)
        shuffled = list(training)
        rng.shuffle(shuffled)
        trace = hashlib.sha256()
        for row in shuffled:
            positives = [
                item["document_id"]
                for item in row["candidates"]
                if item["label"] == "E"
            ]
            selected = rng.sample(positives, min(4, len(positives)))
            trace.update(
                (
                    json.dumps(
                        {"query_id": row["id"], "positive_ids": selected},
                        sort_keys=True,
                    )
                    + "\n"
                ).encode()
            )
        actual = next(
            item["positive_sampling_sha256"]
            for item in history
            if item["epoch"] == epoch + 1
        )
        if actual != trace.hexdigest():
            raise ValueError(
                "Ablation changed the hard run's positive sampling sequence"
            )
        records.append(
            {
                "epoch": epoch + 1,
                "hard_replayed_trace_sha256": trace.hexdigest(),
                "random_runtime_trace_sha256": actual,
                "matches": True,
            }
        )
    write_json(
        Path("experiments/stage2/positive-sampling-audit.json"),
        {
            "status": "passed",
            "note": "Hard trace is reconstructed from the executed sampler algorithm, fixed seed, data order, and complete eligible-query set; it was not recorded at hard run startup. Random trace is recorded during actual training.",
            "data_sha256": read(hard / "result.json")["data_sha256"],
            "epochs": records,
        },
    )
    print(
        "Ablation positive-sampling runtime trace matches the hard-run sampler replay"
    )


if __name__ == "__main__":
    main()
