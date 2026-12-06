"""Measure local Java + CPU-worker latency separately from offline retrieval accuracy.

Do not run concurrently with browser integration work. Coordinate the measurement
window first. This script never starts training or changes a model artifact.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import http.client
import json
import math
import os
import platform
import statistics
import time
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

DEFAULT_MODELS = [
    "bm25",
    "bge-frozen-webfaq-probe-s42",
    "bge-finetune-webfaq-probe-s42",
    "scratch-modern-webfaq-probe-s42-lr3e5",
]


def timestamp() -> str:
    return datetime.now(timezone.utc).isoformat()


def sha256(content: bytes) -> str:
    return hashlib.sha256(content).hexdigest()


def percentile(values: list[float], quantile: float) -> float | None:
    """Nearest-rank empirical quantile; no parametric tail assumption."""
    return (
        sorted(values)[max(0, math.ceil(len(values) * quantile) - 1)]
        if values
        else None
    )


def write_json(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".tmp")
    temporary.write_text(
        json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    temporary.replace(path)


def host_metadata() -> dict[str, Any]:
    processor = platform.processor()
    if os.name == "nt":
        import winreg

        with winreg.OpenKey(
            winreg.HKEY_LOCAL_MACHINE, r"HARDWARE\DESCRIPTION\System\CentralProcessor\0"
        ) as key:
            processor = winreg.QueryValueEx(key, "ProcessorNameString")[0].strip()
    return {
        "platform": platform.platform(),
        "python": platform.python_version(),
        "cpu": processor,
        "logicalProcessors": os.cpu_count(),
        "execution": "shared-local-Windows-machine",
        "gpuInference": False,
    }


class Client:
    def __init__(self, origin: str, timeout: float) -> None:
        parsed = urlsplit(origin)
        if (
            parsed.scheme != "http"
            or parsed.hostname not in {"127.0.0.1", "localhost", "::1"}
            or parsed.path not in {"", "/"}
            or parsed.query
            or parsed.fragment
            or parsed.username
        ):
            raise ValueError("Benchmark origin must be a loopback HTTP origin")
        self.hostname, self.port, self.timeout = (
            parsed.hostname,
            parsed.port or 80,
            timeout,
        )
        self.connection = http.client.HTTPConnection(
            self.hostname, self.port, timeout=timeout
        )

    def close(self) -> None:
        self.connection.close()

    def listing(self) -> list[dict[str, Any]]:
        self.connection.request("GET", "/api/v1/models")
        response = self.connection.getresponse()
        content = response.read()
        if response.status != 200:
            raise ValueError(f"Model listing returned HTTP {response.status}")
        return json.loads(content)["items"]

    def sample(
        self, model_id: str, query: dict[str, str], expected_version: str
    ) -> dict[str, Any]:
        body = json.dumps(
            {"message": query["question"], "modelIds": [model_id]}, ensure_ascii=False
        ).encode("utf-8")
        status = 0
        error = ""
        version, action = "", ""
        started_at = timestamp()
        start = time.perf_counter_ns()
        try:
            self.connection.request(
                "POST",
                "/api/v1/compare",
                body,
                {"Content-Type": "application/json; charset=utf-8"},
            )
            response = self.connection.getresponse()
            content = response.read()
            elapsed_ms = (time.perf_counter_ns() - start) / 1_000_000
            status = response.status
            if status != 200:
                raise ValueError(f"HTTP {status}")
            result = json.loads(content)
            if len(result.get("items", [])) != 1:
                raise ValueError("Expected exactly one compare result")
            item = result["items"][0]
            if item.get("modelId") != model_id or item.get("status") != "ok":
                raise ValueError("Model response unavailable or mismatched")
            version = item["response"]["modelVersion"]
            action = item["response"]["action"]
            if version != expected_version:
                raise ValueError("Model version changed during measurement")
        except (
            OSError,
            ValueError,
            KeyError,
            TypeError,
            http.client.HTTPException,
        ) as failure:
            elapsed_ms = (time.perf_counter_ns() - start) / 1_000_000
            error = f"{type(failure).__name__}: {failure}"
            self.connection.close()
            self.connection = http.client.HTTPConnection(
                self.hostname, self.port, timeout=self.timeout
            )
        return {
            "startedAt": started_at,
            "queryId": query["id"],
            "modelId": model_id,
            "modelVersion": version,
            "action": action,
            "durationMs": elapsed_ms,
            "httpStatus": status,
            "success": not error,
            "error": error,
        }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-url", default="http://127.0.0.1:8088")
    parser.add_argument("--knowledge", type=Path, default=Path("data/faq.seed.json"))
    parser.add_argument("--models", nargs="+", default=DEFAULT_MODELS)
    parser.add_argument("--warmup", type=int, default=10)
    parser.add_argument("--samples", type=int, default=500)
    parser.add_argument(
        "--worker-threads",
        type=int,
        default=4,
        help="Declared worker launch setting, not changed by this script",
    )
    parser.add_argument("--timeout", type=float, default=10.0)
    parser.add_argument(
        "--probe",
        action="store_true",
        help="Only one request for the first model; no benchmark output",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=Path("experiments/benchmarks/online-latency.json"),
    )
    args = parser.parse_args()
    if not args.probe and (args.warmup < 10 or args.samples < 100):
        parser.error("Require at least 10 warmups and 100 measured requests per model")
    if len(set(args.models)) != len(args.models):
        parser.error("Model IDs must be unique")
    knowledge_bytes = args.knowledge.read_bytes()
    knowledge = json.loads(knowledge_bytes)
    if any(row.get("sourceType") != "synthetic-demo" for row in knowledge):
        raise ValueError(
            "This latency protocol only accepts the public course-demo questions"
        )
    queries = [{"id": row["id"], "question": row["question"]} for row in knowledge]
    query_bytes = json.dumps(queries, ensure_ascii=False, sort_keys=True).encode(
        "utf-8"
    )
    client = Client(args.base_url, args.timeout)
    try:
        listing = {row["id"]: row for row in client.listing()}
        if any(
            identifier not in listing or listing[identifier]["status"] != "ready"
            for identifier in args.models
        ):
            raise ValueError("All selected models must be ready before measuring")
        if args.probe:
            identifier = args.models[0]
            print(
                json.dumps(
                    {
                        "kind": "single-contract-probe-not-benchmark",
                        **client.sample(
                            identifier, queries[0], listing[identifier]["modelVersion"]
                        ),
                    },
                    ensure_ascii=False,
                )
            )
            return
        started = timestamp()
        run_id = "local-latency-" + datetime.now(timezone.utc).strftime(
            "%Y%m%dT%H%M%S%fZ"
        )
        run_directory = args.output.parent / "online-runs" / run_id
        run_directory.mkdir(parents=True, exist_ok=False)
        write_json(run_directory / "queries.json", queries)
        write_json(run_directory / "models-before.json", list(listing.values()))
        raw_path = run_directory / "samples.csv"
        samples: list[dict[str, Any]] = []
        consecutive_failures = 0
        aborted = False
        with raw_path.open("w", encoding="utf-8", newline="") as stream:
            writer = csv.DictWriter(
                stream,
                fieldnames=[
                    "phase",
                    "sampleIndex",
                    "requestOrder",
                    "startedAt",
                    "queryId",
                    "modelId",
                    "modelVersion",
                    "action",
                    "durationMs",
                    "httpStatus",
                    "success",
                    "error",
                ],
            )
            writer.writeheader()
            order = 0
            for phase, count in [("warmup", args.warmup), ("measured", args.samples)]:
                for number in range(count):
                    # Rotate model order to reduce systematic warmup/thermal order bias.
                    shift = number % len(args.models)
                    model_order = args.models[shift:] + args.models[:shift]
                    for identifier in model_order:
                        row = {
                            "phase": phase,
                            "sampleIndex": number,
                            "requestOrder": order,
                            **client.sample(
                                identifier,
                                queries[number % len(queries)],
                                listing[identifier]["modelVersion"],
                            ),
                        }
                        order += 1
                        writer.writerow(row)
                        samples.append(row)
                        consecutive_failures = (
                            0 if row["success"] else consecutive_failures + 1
                        )
                        if consecutive_failures >= 5:
                            aborted = True
                            break
                    if aborted:
                        break
                    if phase == "measured" and (number + 1) % 100 == 0:
                        stream.flush()
                        print(
                            json.dumps(
                                {
                                    "event": "progress",
                                    "measuredPerModel": number + 1,
                                    "targetPerModel": count,
                                }
                            ),
                            flush=True,
                        )
                stream.flush()
                if aborted:
                    break
        runs = []
        for identifier in args.models:
            selected = [
                row
                for row in samples
                if row["phase"] == "measured" and row["modelId"] == identifier
            ]
            successful = [row["durationMs"] for row in selected if row["success"]]
            errors = [row for row in selected if not row["success"]]
            runs.append(
                {
                    "modelId": identifier,
                    "label": listing[identifier]["label"],
                    "modelVersion": listing[identifier]["modelVersion"],
                    "measuredCount": len(selected),
                    "successfulCount": len(successful),
                    "errorCount": len(errors),
                    "meanMs": statistics.mean(successful) if successful else None,
                    "p50Ms": percentile(successful, 0.5),
                    "p95Ms": percentile(successful, 0.95),
                    "minMs": min(successful) if successful else None,
                    "maxMs": max(successful) if successful else None,
                    "actions": dict(
                        Counter(row["action"] for row in selected if row["success"])
                    ),
                    "warmupErrors": sum(
                        not row["success"]
                        for row in samples
                        if row["phase"] == "warmup" and row["modelId"] == identifier
                    ),
                }
            )
        try:
            after = client.listing()
        except (
            OSError,
            ValueError,
            KeyError,
            TypeError,
            http.client.HTTPException,
        ) as failure:
            after = {"error": f"{type(failure).__name__}: {failure}"}
            aborted = True
        write_json(run_directory / "models-after.json", after)
        result = {
            "status": "aborted"
            if aborted
            else "completed-with-errors"
            if any(run["errorCount"] or run["warmupErrors"] for run in runs)
            else "completed",
            "stage": "local-online-latency",
            "benchmark": {
                "id": run_id,
                "startedAt": started,
                "completedAt": timestamp(),
                "baseUrl": args.base_url,
                "endpoint": "/api/v1/compare",
                "device": "cpu",
                "cpuThreads": args.worker_threads,
                "workerThreadSettingSource": "declared CLI launch setting; benchmark does not reconfigure worker",
                "concurrency": 1,
                "warmupPerModel": args.warmup,
                "measuredPerModel": args.samples,
                "connection": "persistent HTTP/1.1 client; reconnect after errors",
                "queryCount": len(queries),
                "querySource": "course synthetic-demo seed-v1",
                "querySetSha256": sha256(query_bytes),
                "querySetHashEncoding": "UTF-8 JSON with ensure_ascii=False and sort_keys=True (canonical content, not pretty-printed file bytes)",
                "knowledgeSha256": sha256(knowledge_bytes),
                "indexSchema": "online-demo-question-alias-v1",
                "environment": host_metadata(),
                "timerDefinition": "perf_counter_ns immediately before HTTP request through receipt of complete HTTP response body; includes Java orchestration, model-list check and CPU worker; excludes client JSON parsing",
                "quantileMethod": "nearest rank ceil(p*n), successful requests only; failures reported separately",
                "order": "same cyclic 12-question sequence per model, rotated model order per round; no parallel requests",
                "includesBrowserRendering": False,
                "includesColdModelLoad": False,
                "includesCloudNetwork": False,
                "humanReviewWindow": "Run only after parent confirms integration activity paused",
            },
            "runs": runs,
            "rawSamplesCsv": raw_path.as_posix(),
            "rawSamplesSha256": sha256(raw_path.read_bytes()),
            "notice": "共享本机端到端延迟，12条演示FAQ场景；非WebFAQ离线检索测试、非云端性能。模型已预加载，冷启动及浏览器渲染未计入。不能与GPU离线准确率表混为同一任务。",
        }
        write_json(run_directory / "result.json", result)
        write_json(args.output, result)
        print(
            json.dumps(
                {
                    "status": result["status"],
                    "runs": runs,
                    "output": args.output.as_posix(),
                },
                ensure_ascii=False,
            ),
            flush=True,
        )
        if aborted:
            raise SystemExit(1)
    finally:
        client.close()


if __name__ == "__main__":
    main()
