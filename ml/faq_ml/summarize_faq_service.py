"""Aggregate a completed service benchmark from its recorded predictions, offline."""

import argparse
import hashlib
import json
from collections import Counter, defaultdict
from pathlib import Path

DATA = Path(__file__).resolve().parents[2] / "data/evaluation/faq-service-zh-v1"


def ratio(numerator: int, denominator: int) -> dict:
    return {
        "count": numerator,
        "total": denominator,
        "rate": round(numerator / denominator, 4) if denominator else None,
    }


def read_lines(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def pass_rate(rows: list[dict], field: str) -> dict:
    return ratio(sum(row.get(field) is True for row in rows), len(rows))


def breakdown(rows: list[dict]) -> dict:
    sessions = defaultdict(list)
    for row in rows:
        sessions[row["caseId"]].append(row)
    targets = [row for row in rows if row["expectedSource"] is not None]
    clarifications = [
        row for row in rows if row["category"] == "multi_turn" and row["expectedAction"] == "clarify"
    ]
    joint_correct = sum(
        bool(row.get("actionPass") and row.get("sourcePass")) for row in rows
    )
    return {
        "turns": len(rows),
        "cases": len(sessions),
        "outcomes": dict(sorted(Counter(row["outcome"] for row in rows).items())),
        "action": pass_rate(rows, "actionPass"),
        "policySourceForExpectedAnswers": pass_rate(targets, "sourcePass"),
        "expectedPolicyTextExact": pass_rate(targets, "policyTextExact"),
        "clickableRefundClarification": pass_rate(clarifications, "clarificationPass"),
        "actionAndSource": ratio(joint_correct, len(rows)),
        "functionalTurns": pass_rate(rows, "functionalPass"),
        "allTurnsPass": ratio(
            sum(all(row["functionalPass"] for row in turns) for turns in sessions.values()),
            len(sessions),
        ),
    }


def group_by(rows: list[dict], field: str) -> dict[str, list[dict]]:
    groups = defaultdict(list)
    for row in rows:
        groups[row[field]].append(row)
    return dict(sorted(groups.items()))


def signature(row: dict) -> tuple | None:
    if row["outcome"] != "response":
        return None
    body = row["response"]
    return body["action"], tuple(source["faqId"] for source in body["sources"])


def paired_summary(rows: list[dict]) -> dict:
    pairs = group_by([row for row in rows if row["pairId"]], "pairId")
    matched, all_right = {}, 0
    for pair_id, group in pairs.items():
        by_register = {row["register"]: row for row in group}
        if set(by_register) != {"neutral", "honorific", "colloquial"} or len(group) != 3:
            raise ValueError(f"Incomplete register group {pair_id}")
        matched[pair_id] = by_register
        all_right += all(row["functionalPass"] for row in group)
    comparisons = {}
    for register in ("honorific", "colloquial"):
        transitions = Counter()
        same = 0
        for case in matched.values():
            neutral, variant = case["neutral"], case[register]
            baseline = "pass" if neutral["functionalPass"] else "fail"
            changed = "pass" if variant["functionalPass"] else "fail"
            transitions[f"{baseline}_to_{changed}"] += 1
            neutral_result, variant_result = signature(neutral), signature(variant)
            same += neutral_result is not None and neutral_result == variant_result
        comparisons[register] = {
            "sameActionAndSourceAsNeutral": ratio(same, len(pairs)),
            "neutralToVariantFunctional": dict(sorted(transitions.items())),
        }
    return {"allThreePass": ratio(all_right, len(pairs)), "versusNeutral": comparisons}


def style_summary(rows: list[dict], rules: dict) -> dict:
    result = {}
    for name, rule in rules.items():
        planned = [row for row in rows if name in row["applicableStyle"]]
        observed = [row["styleChecks"][name] for row in planned if row["outcome"] == "response"]
        result[name] = {
            "mode": rule["mode"],
            "planned": len(planned),
            "unobserved": len(planned) - len(observed),
            "criterion": ratio(sum(item["met"] for item in observed), len(observed)),
        }
    return result


def summarize(rows: list[dict], rules: dict) -> dict:
    return {
        "overall": breakdown(rows),
        "byCategory": {k: breakdown(v) for k, v in group_by(rows, "category").items()},
        "byRegister": {k: breakdown(v) for k, v in group_by(rows, "register").items()},
        "pairedRegister": paired_summary(rows),
        "style": style_summary(rows, rules),
        "functionalFailures": [
            {"caseId": row["caseId"], "turn": row["turn"], "outcome": row["outcome"]}
            for row in rows if not row["functionalPass"]
        ],
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run_dir", type=Path)
    parser.add_argument("--data-dir", type=Path, default=DATA)
    args = parser.parse_args()
    meta = json.loads((args.run_dir / "run.json").read_text(encoding="utf-8"))
    predictions = args.run_dir / "predictions.jsonl"
    if meta["state"] != "complete" or digest(predictions) != meta["predictionsSHA256"]:
        raise ValueError("Run is incomplete or predictions do not match recorded checksum")
    for name, checksum in meta["inputSHA256"].items():
        if digest(args.data_dir / name) != checksum:
            raise ValueError(f"Input version mismatch for {name}")
    cases = read_lines(args.data_dir / "cases.jsonl")
    rows = read_lines(predictions)
    by_model = group_by(rows, "modelId")
    model_ids = [model["id"] for model in meta["models"]]
    assigned = {
        (model, case["id"], turn)
        for model in model_ids for case in cases for turn in range(1, len(case["turns"]) + 1)
    }
    actual = {(row["modelId"], row["caseId"], row["turn"]) for row in rows}
    if actual != assigned or len(rows) != len(assigned):
        raise ValueError("Prediction matrix mismatch")
    rules = json.loads((args.data_dir / "rubric.json").read_text(encoding="utf-8"))["dimensions"]
    result = {
        "dataset": args.data_dir.name,
        "predictionRecords": len(rows),
        "predictionsSHA256": meta["predictionsSHA256"],
        "models": {model: summarize(by_model[model], rules) for model in model_ids},
    }
    (args.run_dir / "summary.json").write_text(
        json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )


if __name__ == "__main__":
    main()
