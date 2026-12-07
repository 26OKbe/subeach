"""A learned service intent classifier on frozen BGE and hashed character n-grams."""

from __future__ import annotations

import hashlib
import re
import unicodedata
from functools import lru_cache
from pathlib import Path

import numpy as np
import torch
from torch.nn import functional as F

MODEL_ID = "bge-service-intent-v1"
STAGE = "service-intent-supervised"
EXTRA_LABELS = {"refund-clarify", "handoff", "out-of-scope", "greeting", "thanks"}
SEPARATOR = re.compile(r"[，,。；;！!？?：:]")
NEGATED_REQUEST = re.compile(
    r"^(?:我|这次|我这次)?(?:不是要|不是问|不是在问|并非|并不想问|先不谈|重点不在|不用查)"
)
STYLE_REQUEST = re.compile(
    r"称呼我|称我为|请叫我|别叫我|别喊我|(?:别|不要|不用).{0,10}(?:昵称|称呼)|(?:正式|客气|礼貌)(?:语气|口吻)|用书面语"
)
CONTRAST_CLAUSE = re.compile(
    r"^(?:(?:我们?|其实|实际上|事实上|现在)\s*)*(?:但|不过|只是|而是|可是|反倒|却|只想|只需要|只希望|真正)"
)


def request_focus(text: str, version: int = 1) -> str:
    """Separate the business request from explicit register preferences or a corrected topic."""
    parts = [part.strip() for part in SEPARATOR.split(text) if part.strip()]
    if len(parts) < 2:
        return text
    keep = []
    for i, part in enumerate(parts):
        if STYLE_REQUEST.search(part):
            continue
        if i < len(parts) - 1:
            contrast = parts[i + 1].startswith(
                ("但", "不过", "只是", "而是", "可是", "反倒", "却")
            )
            if version >= 2:
                contrast = bool(CONTRAST_CLAUSE.search(parts[i + 1]))
            if NEGATED_REQUEST.search(part) or (
                contrast and re.search(r"没|无损|完好", part)
            ):
                continue
        keep.append(part)
    return "，".join(keep) if keep and len(keep) < len(parts) else text


@lru_cache(maxsize=8192)
def ngram_index(gram: str, width: int) -> int:
    return (
        int.from_bytes(hashlib.blake2s(gram.encode(), digest_size=4).digest(), "little")
        % width
    )


def char_features(texts: list[str], width: int) -> torch.Tensor:
    features = np.zeros((len(texts), width), dtype=np.float32)
    for row, text in enumerate(texts):
        chars = "".join(
            c for c in unicodedata.normalize("NFKC", text).casefold() if c.isalnum()
        )
        for n in (1, 2, 3):
            for i in range(len(chars) - n + 1):
                features[row, ngram_index(chars[i : i + n], width)] = 1.0
    return torch.from_numpy(features)


def feature_matrix(
    embeddings: torch.Tensor,
    lexical: torch.Tensor,
    mean: torch.Tensor,
    idf: torch.Tensor,
    scale: float,
) -> torch.Tensor:
    semantic = F.normalize(embeddings - mean, dim=1)
    if scale == 0:
        return semantic
    return torch.cat([semantic, scale * F.normalize(lexical * idf, dim=1)], dim=1)


class ServiceRouter:
    def __init__(self, path: Path, sha256: str, faq_ids: list[str]) -> None:
        if hashlib.sha256(path.read_bytes()).hexdigest() != sha256:
            raise ValueError("Service routing head checksum mismatch")
        with np.load(path, allow_pickle=False) as state:
            self.labels = state["labels"].tolist()
            self.use_focus = bool(state["use_focus"]) if "use_focus" in state else False
            self.focus_version = (
                int(state["focus_version"]) if "focus_version" in state else 1
            )
            self.scale = float(state["scale"])
            self.mean = torch.from_numpy(state["mean"])
            self.idf = torch.from_numpy(state["idf"])
            self.weight = torch.from_numpy(state["weight"])
            self.bias = torch.from_numpy(state["bias"])
        if set(self.labels) != (set(faq_ids) | EXTRA_LABELS) or len(self.labels) != len(
            set(self.labels)
        ):
            raise ValueError(
                "Service routing head labels must match the active FAQ catalogue"
            )
        width = self.mean.numel() + (self.idf.numel() if self.scale else 0)
        if tuple(self.weight.shape) != (len(self.labels), width):
            raise ValueError("Service routing head feature dimensions do not match")

    def input_text(self, text: str) -> str:
        return request_focus(text, self.focus_version) if self.use_focus else text

    @torch.inference_mode()
    def predict(self, query_embedding: torch.Tensor, text: str) -> dict:
        x = feature_matrix(
            query_embedding.cpu(),
            char_features([text], self.idf.numel()),
            self.mean,
            self.idf,
            self.scale,
        )
        scores = F.linear(x, self.weight, self.bias)[0]
        if not torch.isfinite(scores).all():
            raise ValueError("Non-finite routing scores")
        best = torch.argsort(scores, descending=True, stable=True)[:2]
        return {
            "label": self.labels[best[0]],
            "score": float(scores[best[0]]),
            "margin": float(scores[best[0]] - scores[best[1]]),
        }
