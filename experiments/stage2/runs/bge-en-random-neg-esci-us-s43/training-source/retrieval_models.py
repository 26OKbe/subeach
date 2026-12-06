"""Modern randomly initialized decoder backbone and pretrained BGE dual encoders.

Both return normalized retrieval vectors. Neither class generates language.
"""

from __future__ import annotations

from typing import Any

import torch
from torch import nn
from torch.nn import functional as functional
from transformers import AutoModel, AutoTokenizer, LlamaConfig, LlamaModel
from tokenizers import Tokenizer


class ScratchRetriever(nn.Module):
    def __init__(self, vocabulary: dict[str, int], config: dict[str, Any]) -> None:
        super().__init__()
        self.vocabulary = vocabulary
        self.max_length = config["max_length"]
        self.embedding_dim = config["hidden_size"]
        self.tokenizer = (
            Tokenizer.from_file(config["local_tokenizer"])
            if config.get("tokenizer_type") == "train-only-byte-bpe"
            else None
        )
        if self.tokenizer is not None:
            if [
                self.tokenizer.token_to_id(token)
                for token in ["[PAD]", "[UNK]", "[BOS]", "[EOS]"]
            ] != [0, 1, 2, 3]:
                raise ValueError(
                    "BPE special token IDs must match the scratch architecture"
                )
            self.tokenizer.enable_truncation(max_length=self.max_length - 2)
        self.backbone = LlamaModel(
            LlamaConfig(
                vocab_size=self.tokenizer.get_vocab_size()
                if self.tokenizer is not None
                else len(vocabulary) + 4,
                hidden_size=config["hidden_size"],
                intermediate_size=config["intermediate_size"],
                num_hidden_layers=config["layers"],
                num_attention_heads=config["attention_heads"],
                num_key_value_heads=config["kv_heads"],
                max_position_embeddings=self.max_length,
                pad_token_id=0,
                bos_token_id=2,
                eos_token_id=3,
                attention_dropout=0.0,
                use_cache=False,
                rms_norm_eps=1e-6,
                rope_theta=10000.0,
            )
        )

    def document_signatures(self, texts: list[str]) -> list[tuple[int, ...]]:
        if self.tokenizer is not None:
            return [
                tuple([2] + row.ids + [3])
                for row in self.tokenizer.encode_batch(texts, add_special_tokens=False)
            ]
        return [
            tuple(
                [2]
                + [self.vocabulary.get(char, 1) for char in text[: self.max_length - 2]]
                + [3]
            )
            for text in texts
        ]

    def forward(self, texts: list[str], kind: str = "document") -> torch.Tensor:
        del kind
        sequences = [list(signature) for signature in self.document_signatures(texts)]
        length = max(map(len, sequences))
        device = next(self.parameters()).device
        ids = torch.tensor(
            [row + [0] * (length - len(row)) for row in sequences], device=device
        )
        sequence_lengths = torch.tensor([len(row) for row in sequences], device=device)
        # A literal special-token string may legitimately produce ID0 inside a BPE input.
        mask = (
            torch.arange(length, device=device)[None, :] < sequence_lengths[:, None]
        ).long()
        hidden = self.backbone(
            input_ids=ids, attention_mask=mask, use_cache=False
        ).last_hidden_state
        pooled = hidden[
            torch.arange(len(sequences), device=device), sequence_lengths - 1
        ]
        return functional.normalize(pooled.float(), p=2, dim=1)


class BgeRetriever(nn.Module):
    def __init__(self, config: dict[str, Any]) -> None:
        super().__init__()
        self.max_length = config["max_length"]
        self.query_instruction = config["query_instruction"]
        local = config.get("local_backbone")
        options = {"trust_remote_code": False, "local_files_only": bool(local)}
        if not local:
            options["revision"] = config["revision"]
        self.tokenizer = AutoTokenizer.from_pretrained(
            local or config["model_id"], **options
        )
        self.backbone = AutoModel.from_pretrained(
            local or config["model_id"], use_safetensors=True, **options
        )
        self.embedding_dim = self.backbone.config.hidden_size

    def document_signatures(self, texts: list[str]) -> list[tuple[int, ...]]:
        return [
            tuple(ids)
            for ids in self.tokenizer(
                texts, truncation=True, max_length=self.max_length
            )["input_ids"]
        ]

    def forward(self, texts: list[str], kind: str = "document") -> torch.Tensor:
        if kind == "query":
            texts = [self.query_instruction + text for text in texts]
        tokens = self.tokenizer(
            texts,
            padding=True,
            truncation=True,
            max_length=self.max_length,
            return_tensors="pt",
        )
        tokens = tokens.to(next(self.parameters()).device)
        return functional.normalize(
            self.backbone(**tokens).last_hidden_state[:, 0].float(), p=2, dim=1
        )


def multiple_positive_loss(
    queries: torch.Tensor,
    documents: torch.Tensor,
    positive_ids: list[Any],
    document_ids: list[Any],
    temperature: float,
) -> torch.Tensor:
    logits = queries @ documents.T / temperature
    mask = torch.tensor(
        [
            [positive == candidate for candidate in document_ids]
            for positive in positive_ids
        ],
        device=logits.device,
    )
    return (
        torch.logsumexp(logits, dim=1)
        - torch.logsumexp(logits.masked_fill(~mask, float("-inf")), dim=1)
    ).mean()
