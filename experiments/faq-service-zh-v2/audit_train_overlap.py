"""Reconstruct the router's actual training rows and check for exact held-out overlap."""

import hashlib
import json
import sys
import unicodedata
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "ml"))


def read(path):
    return json.loads(path.read_bytes())


def norm(text):
    return "".join(
        c for c in unicodedata.normalize("NFKC", text).casefold() if c.isalnum()
    )


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def audit(cases_path, output):
    from faq_ml.service_router import request_focus
    from faq_ml.train_service_router import load_examples

    cases = [json.loads(line) for line in cases_path.read_bytes().splitlines()]
    questions = [t["message"] for c in cases for t in c["turns"]]
    normalized = {norm(t) for t in questions}
    audits = []
    for trial in sorted(
        (ROOT / "experiments/service-router-v1").glob("training-*/result.json")
    ):
        trained = read(trial)
        cfg = trained["config"]
        if sha(ROOT / cfg["data"]) != trained["utterancesSHA256"]:
            raise ValueError("Router corpus identity differs from training")
        if sha(ROOT / cfg["knowledge"]) != trained["catalogueSHA256"]:
            raise ValueError("Knowledge hash differs from training")
        examples, _ = load_examples(cfg)
        sampling = Counter(row["split"] + ":" + row["source"] for row in examples)
        if sampling != trained["sampling"]:
            raise ValueError("Augmentation reconstruction has different row counts")
        focus = trained.get(
            "focusVersion",
            1 if cfg.get("businessContext", {}).get("focusInput") else None,
        )

        def transform(text):
            return request_focus(text, focus) if focus else text

        focused_test = {norm(transform(t)) for t in questions}
        splits = {}
        for split in ("train", "dev"):
            examples_in_split = [r["text"] for r in examples if r["split"] == split]
            canonical = {norm(t) for t in examples_in_split}
            observed = {norm(transform(t)) for t in examples_in_split}
            splits[split] = {
                "rowsIncludingAugmentations": len(examples_in_split),
                "uniqueText": len(canonical),
                "uniqueFocusedText": len(observed),
                "heldoutRawExactOverlap": len(normalized & canonical),
                "heldoutFocusedExactOverlap": len(focused_test & observed),
            }
        audits.append(
            {
                "run": trial.parent.name,
                "focusVersion": focus,
                "headSHA256": trained["headSHA256"],
                "splits": splits,
            }
        )
    if len(audits) != 4:
        raise ValueError("Expected the four archived development variants")
    result = {
        "casesSHA256": sha(cases_path),
        "turns": len(questions),
        "unique": len(normalized),
        "scope": "All four archived router runs. Check authored rows, catalogue anchors, train-only augmentation and actual request_focus preprocessing. No model inference.",
        "normalization": "NFKC + casefold + retain alphanumerics",
        "runs": audits,
    }
    with output.open("x", encoding="utf-8") as stream:
        json.dump(result, stream, indent=2, ensure_ascii=False)
        stream.write("\n")


if __name__ == "__main__":
    audit(Path(sys.argv[1]), Path(sys.argv[2]))
