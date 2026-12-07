"""Run the frozen Chinese service scenarios against the real chat HTTP API."""

import argparse
import hashlib
import json
import time
from datetime import datetime, timezone
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_DATA = ROOT / "data/evaluation/faq-service-zh-v1"
DEFAULT_MODELS = ["bm25", "bge-finetune-webfaq-expanded-s42"]
ACTIONS = {"answer", "clarify", "refuse", "handoff"}
PUBLIC_FIELDS = ("action", "answer", "sources", "options", "modelVersion", "knowledgeVersion", "stage", "latencyMs")


def utc() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def load(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def save(path: Path, data: dict) -> None:
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def frozen_inputs(data_dir: Path) -> tuple[dict, list, dict, dict]:
    manifest = load(data_dir / "manifest.json")
    knowledge = manifest["knowledge"]
    kb_path = ROOT / knowledge["path"]
    checks = [(data_dir / name, digest) for name, digest in manifest["files"].items()]
    for path, digest in [*checks, (kb_path, knowledge["sha256"])]:
        if sha(path) != digest:
            raise ValueError(f"冻结输入校验失败 {path.name}")
    cases = [json.loads(line) for line in (data_dir / "cases.jsonl").read_text(encoding="utf-8").splitlines()]
    policies = {entry["id"]: entry for entry in load(kb_path)}
    return manifest, cases, load(data_dir / "rubric.json")["dimensions"], policies


def style_result(text: str, rule: dict) -> dict:
    hits = [term for term in rule["terms"] if term in text]
    mode = rule["mode"]
    return {"mode": mode, "hits": hits, "met": not hits if mode == "avoid" else bool(hits)}


def check_shape(body: dict, session_id: str | None) -> None:
    if not isinstance(body, dict):
        raise ValueError("non_object")
    for field in ("sessionId", "answer", "modelVersion", "knowledgeVersion"):
        if not isinstance(body.get(field), str) or not body[field].strip():
            raise ValueError(f"invalid_{field}")
    if body.get("action") not in ACTIONS:
        raise ValueError("invalid_action")
    for field, key in [("sources", "faqId"), ("options", "id")]:
        if not isinstance(body.get(field), list) or any(
            not isinstance(item, dict) or not isinstance(item.get(key), str) for item in body[field]
        ):
            raise ValueError(f"invalid_{field}")
    if session_id and body["sessionId"] != session_id:
        raise ValueError("session_changed")


def score(response: dict, prediction: dict, rules: dict, policies: dict, version: str) -> None:
    actual_ids = [item["faqId"] for item in response["sources"]]
    target = prediction["expectedSource"]
    source_ok = actual_ids == ([target] if target else [])
    action_ok = response["action"] in prediction["acceptableActions"]
    version_ok = response["modelVersion"] == version
    option_ids = {item["id"] for item in response["options"]}
    options_ok = None
    if prediction["category"] == "multi_turn" and prediction["expectedAction"] == "clarify":
        options_ok = bool(response.get("clarificationId")) and {"requested", "not-requested"} <= option_ids
    text = response["answer"]
    prediction.update(
        response={key: response.get(key) for key in PUBLIC_FIELDS},
        actionPass=action_ok,
        sourcePass=source_ok,
        modelVersionPass=version_ok,
        clarificationPass=options_ok,
        policyTextExact=text == policies[target]["answer"] if target else None,
        functionalPass=bool(action_ok and source_ok and version_ok and options_ok is not False),
        styleChecks={name: style_result(text, rules[name]) for name in prediction["applicableStyle"]},
    )


def run_case(client, endpoint, model, case, rules, policies, stream, delay, timeout):
    session_id, previous = None, {}
    client.cookies.clear()
    for position, turn in enumerate(case["turns"], 1):
        row = {
            "caseId": case["id"], "category": case["category"], "register": case["register"],
            "pairId": case["pairId"], "modelId": model["id"], "turn": position, **turn,
            "acceptableActions": turn.get("acceptableActions", [turn["expectedAction"]]),
            "applicableStyle": case["styleChecks"], "styleChecks": {}, "functionalPass": False,
            "outcome": "blocked", "httpStatus": None, "response": None,
        }
        payload = {"message": turn["message"], "modelId": model["id"]}
        if session_id:
            payload["sessionId"] = session_id
        missing_option = "optionId" in turn and (
            previous.get("action") != "clarify"
            or not previous.get("clarificationId")
            or turn["optionId"] not in {option["id"] for option in previous.get("options", [])}
        )
        if position > 1 and not session_id:
            row["detail"] = "missing_session"
        elif missing_option:
            row["detail"] = "missing_clarification_option"
        else:
            if "optionId" in turn:
                payload.update(clarificationId=previous["clarificationId"], optionId=turn["optionId"])
            previous = {}
            start = time.perf_counter()
            try:
                http = client.post(endpoint + "/chat", json=payload, timeout=timeout, allow_redirects=False)
                row["httpStatus"] = http.status_code
                if http.status_code != 200:
                    raise ValueError(f"http_{http.status_code}")
                body = http.json()
                check_shape(body, session_id)
                previous, session_id = body, body["sessionId"]
                score(body, row, rules, policies, model["modelVersion"])
                row["outcome"] = "response"
            except requests.exceptions.JSONDecodeError:
                row.update(outcome="service_error", detail="invalid_json")
            except requests.RequestException as error:
                row.update(outcome="service_error", detail=type(error).__name__)
            except ValueError as error:
                row.update(outcome="service_error", detail=str(error))
            row["clientLatencyMs"] = round((time.perf_counter() - start) * 1000)
            time.sleep(max(delay, 2.0) if row["httpStatus"] in (429, 503) else delay)
        stream.write(json.dumps(row, ensure_ascii=False) + "\n")
        stream.flush()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--endpoint", required=True, help="Base URL including /api/v1")
    parser.add_argument("--data-dir", type=Path, default=DEFAULT_DATA)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--models", nargs="+", default=DEFAULT_MODELS)
    parser.add_argument("--delay", type=float, default=0.55)
    parser.add_argument("--timeout", type=float, default=15.0)
    args = parser.parse_args()
    if args.delay < 0 or args.timeout <= 0 or len(args.models) != len(set(args.models)):
        parser.error("invalid rate, timeout or duplicate model IDs")
    endpoint = args.endpoint.rstrip("/")
    manifest, cases, rules, policies = frozen_inputs(args.data_dir)
    with requests.Session() as client:
        listing = client.get(endpoint + "/models", timeout=args.timeout)
        listing.raise_for_status()
        ready = {item["id"]: item for item in listing.json()["items"] if item["status"] == "ready"}
        models = [ready[model_id] for model_id in args.models]
        now = utc()
        args.output_dir.mkdir(parents=True, exist_ok=False)
        path = args.output_dir / "predictions.jsonl"
        metadata = {
            "startedUTC": now, "state": "running", "endpoint": endpoint,
            "inputSHA256": manifest["files"], "knowledgeSHA256": manifest["knowledge"]["sha256"],
            "runnerSHA256": sha(Path(__file__)), "requestsVersion": requests.__version__,
            "models": models, "delayAfterRequestSeconds": args.delay, "timeoutSeconds": args.timeout,
            "ordering": "case order; model order alternates by case; new cookie jar and session per case/model",
            "postRetries": 0, "expectedPredictions": manifest["turns"] * len(models),
        }
        save(args.output_dir / "run.json", metadata)
        with path.open("x", encoding="utf-8") as stream:
            for index, case in enumerate(cases):
                for model in (models if index % 2 == 0 else reversed(models)):
                    run_case(client, endpoint, model, case, rules, policies, stream, args.delay, args.timeout)
        metadata.update(state="complete", completedUTC=utc(), predictionsSHA256=sha(path))
        save(args.output_dir / "run.json", metadata)


if __name__ == "__main__":
    main()
