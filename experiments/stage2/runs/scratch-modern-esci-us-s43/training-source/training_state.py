"""Atomic training state and checkpoints for recoverable local epoch boundaries."""

from __future__ import annotations

import ctypes
import json
import os
import random
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import torch
from .retrieval_data import digest


def atomic_json(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".pending")
    temporary.write_text(
        json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    temporary.replace(path)


def atomic_checkpoint(path: Path, value: Any) -> None:
    temporary = path.with_suffix(path.suffix + ".pending")
    torch.save(value, temporary)
    temporary.replace(path)


def process_exists(pid: int) -> bool:
    if pid <= 0:
        return False
    if os.name == "nt":
        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel.OpenProcess.argtypes = [ctypes.c_ulong, ctypes.c_int, ctypes.c_ulong]
        kernel.OpenProcess.restype = ctypes.c_void_p
        kernel.GetExitCodeProcess.argtypes = [
            ctypes.c_void_p,
            ctypes.POINTER(ctypes.c_ulong),
        ]
        kernel.CloseHandle.argtypes = [ctypes.c_void_p]
        handle = kernel.OpenProcess(0x1000, False, pid)
        if not handle:
            return False
        try:
            code = ctypes.c_ulong()
            return (
                bool(kernel.GetExitCodeProcess(handle, ctypes.byref(code)))
                and code.value == 259
            )
        finally:
            kernel.CloseHandle(handle)
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True


def update_state(output: Path, status: str, **details: Any) -> None:
    path = output / "run-state.json"
    previous = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    if previous.get("status") == "completed" and status != "completed":
        raise ValueError("Completed training state must not be changed")
    now = datetime.now(timezone.utc).isoformat()
    state = {
        **previous,
        **details,
        "status": status,
        "updated_at": now,
        "pid": os.getpid(),
    }
    atomic_json(path, state)
    with (output / "run-events.jsonl").open("a", encoding="utf-8") as stream:
        stream.write(
            json.dumps({"time": now, "status": status, **details}, ensure_ascii=False)
            + "\n"
        )


def begin_training(config: dict[str, Any], resume: Path | None) -> None:
    output = Path(config["output_dir"])
    if (output / "result.json").exists():
        raise ValueError("Completed run must not be overwritten or resumed")
    state_path = output / "run-state.json"
    previous = (
        json.loads(state_path.read_text(encoding="utf-8"))
        if state_path.exists()
        else {}
    )
    if previous.get("status") == "completed":
        raise ValueError("Completed run state cannot be reopened")
    if previous.get("status") in {"started", "running"} and process_exists(
        previous["pid"]
    ):
        raise ValueError("Another training process still owns this run")
    if resume is None and (output / "config.json").exists():
        raise ValueError(
            "Incomplete run exists; use --resume with its committed checkpoint or a new output directory"
        )
    if resume is not None and (
        not resume.is_file() or resume.resolve().parent != output.resolve()
    ):
        raise ValueError("Resume requires a checkpoint inside this exact run directory")
    output.mkdir(parents=True, exist_ok=True)
    update_state(
        output,
        "started",
        run_id=config["run_id"],
        attempt=previous.get("attempt", 0) + 1,
        started_at=datetime.now(timezone.utc).isoformat(),
        resumed_from=str(resume) if resume else None,
        phase="initialization",
    )


def capture_rng(include_cuda: bool = True) -> dict[str, Any]:
    return {
        "python": random.getstate(),
        "torch_cpu": torch.get_rng_state(),
        "torch_cuda": torch.cuda.get_rng_state_all() if include_cuda else None,
    }


def restore_rng(state: dict[str, Any]) -> None:
    random.setstate(state["python"])
    torch.set_rng_state(state["torch_cpu"].cpu())
    if state["torch_cuda"] is not None:
        torch.cuda.set_rng_state_all([value.cpu() for value in state["torch_cuda"]])


def validate_resume(
    checkpoint: dict[str, Any],
    config: dict[str, Any],
    data_hashes: dict[str, str],
    input_hashes: dict[str, str],
    output: Path,
) -> None:
    if checkpoint.get("checkpoint_schema") != 2:
        raise ValueError(
            "This checkpoint predates recoverable RNG/history/selection state; keep it as historical output"
        )
    if (
        checkpoint["config"] != config
        or checkpoint["data_sha256"] != data_hashes
        or checkpoint["input_encoder_files_sha256"] != input_hashes
    ):
        raise ValueError(
            "Resume configuration, training data or tokenizer/backbone identity changed"
        )
    if (
        not 1 <= checkpoint["epoch"] <= config["epochs"]
        or len(checkpoint["history"]) != checkpoint["epoch"]
    ):
        raise ValueError("Checkpoint is not a complete epoch boundary")
    name = checkpoint["best_checkpoint_file"]
    if (
        Path(name).name != name
        or digest(output / name) != checkpoint["best_checkpoint_sha256"]
    ):
        raise ValueError("Selected checkpoint for the saved epoch boundary changed")
    if not {"python", "torch_cpu", "torch_cuda"} <= checkpoint["rng"].keys():
        raise ValueError("Checkpoint has incomplete random generator state")
