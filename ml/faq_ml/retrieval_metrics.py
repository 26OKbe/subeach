"""Ranking metrics independent from training; every query keeps its prediction list."""

from __future__ import annotations

import math
from typing import Any


def ranking_metrics(predictions: list[dict[str, Any]]) -> dict[str, float]:
    if not predictions:
        raise ValueError("Cannot evaluate an empty split")
    ranks = []
    for row in predictions:
        ranked = [entry["document_id"] for entry in row["top_results"]]
        ranks.append(
            ranked.index(row["positive_id"]) + 1
            if row["positive_id"] in ranked
            else math.inf
        )
    count = len(ranks)
    return {
        **{
            f"recall@{cutoff}": sum(rank <= cutoff for rank in ranks) / count
            for cutoff in [1, 5, 10]
        },
        "mrr@10": sum(1 / rank for rank in ranks if rank <= 10) / count,
        "ndcg@10": sum(1 / math.log2(rank + 1) for rank in ranks if rank <= 10) / count,
    }
