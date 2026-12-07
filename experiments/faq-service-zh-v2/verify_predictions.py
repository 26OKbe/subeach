"""Recompute held-out routing and policy-text counts directly from public response fields."""

import hashlib
import json
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
DATA = ROOT / "data/evaluation/faq-service-zh-v2"
RUN = HERE / "production-01"


def read(path):
    return json.loads(path.read_bytes())


def rows(path):
    return [json.loads(line) for line in path.read_bytes().splitlines() if line]


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main():
    cases = rows(DATA / "cases.jsonl")
    manifest = read(DATA / "manifest.json")
    run = read(RUN / "run.json")
    for name, expected in manifest["files"].items():
        if digest(DATA / name) != expected:
            raise ValueError(f"Input hash mismatch: {name}")
    policy_path = ROOT / manifest["knowledge"]["path"]
    if (
        digest(policy_path) != run["knowledgeSHA256"]
        or digest(RUN / "predictions.jsonl") != run["predictionsSHA256"]
    ):
        raise ValueError("Knowledge or prediction hash mismatch")
    policies = {entry["id"]: entry["answer"] for entry in read(policy_path)}
    rubric = read(DATA / "rubric.json")["dimensions"]
    by_key = {
        (case["id"], i): (case, turn)
        for case in cases
        for i, turn in enumerate(case["turns"], 1)
    }
    seen = set()
    counts = Counter()
    actual_cases = {}
    style = {key: Counter() for key in rubric}
    for prediction in rows(RUN / "predictions.jsonl"):
        key = (prediction["caseId"], prediction["turn"])
        if key in seen or key not in by_key:
            raise ValueError(f"Duplicate or unplanned row: {key}")
        seen.add(key)
        case, expected = by_key[key]
        body = prediction["response"] or {}
        source = expected["expectedSource"]
        ids = [item["faqId"] for item in body.get("sources", [])]
        actual_action = body.get("action")
        allowed = expected.get("acceptableActions", [expected["expectedAction"]])
        is_response = prediction["outcome"] == "response"
        action_ok = is_response and actual_action in allowed
        source_ok = ids == ([source] if source else [])
        option_ok = True
        if case["category"] == "multi_turn" and expected["expectedAction"] == "clarify":
            option_ok = {"requested", "not-requested"} <= {
                o["id"] for o in body.get("options", [])
            }
            # Ephemeral clarification tokens are withheld. The live check recorded their presence.
            option_ok = option_ok and prediction.get("clarificationPass") is True
        function_ok = (
            action_ok
            and source_ok
            and option_ok
            and body.get("modelVersion") == run["models"][0]["modelVersion"]
        )
        actual_cases.setdefault(case["id"], []).append(function_ok)
        counts["turns"] += 1
        counts["functional"] += function_ok
        counts["targeted"] += bool(source)
        answer = body.get("answer", "")
        if source:
            counts["correctSource"] += source_ok and is_response
            counts["canonicalExact"] += answer == policies[source]
            counts["canonicalContained"] += policies[source] in answer
        if is_response:
            for name in case["styleChecks"]:
                rule = rubric[name]
                hit = any(term in answer for term in rule["terms"])
                style[name]["observed"] += 1
                style[name]["met"] += not hit if rule["mode"] == "avoid" else hit
        if function_ok != prediction["functionalPass"]:
            raise ValueError(f"Function mismatch: {key}")
    if seen != set(by_key):
        raise ValueError("Incomplete matrix")
    counts["cases"] = len(actual_cases)
    counts["wholeCases"] = sum(all(v) for v in actual_cases.values())
    stats = read(RUN / "summary.json")["models"][run["models"][0]["id"]]
    fields = {
        "functional": "functionalTurns",
        "wholeCases": "allTurnsPass",
        "correctSource": "policySourceForExpectedAnswers",
        "canonicalExact": "expectedPolicyTextExact",
    }
    for key, field in fields.items():
        if counts[key] != stats["overall"][field]["count"]:
            raise ValueError(f"Overall mismatch: {key}")
    for name, value in style.items():
        criterion = stats["style"][name]["criterion"]
        if (value["met"], value["observed"]) != (
            criterion["count"],
            criterion["total"],
        ):
            raise ValueError(f"Style mismatch: {name}")
    print(
        json.dumps(
            {
                "counts": dict(counts),
                "style": style,
                "predictionsSHA256": run["predictionsSHA256"],
            },
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
