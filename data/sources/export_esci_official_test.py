"""Export the full three-market official ESCI test split and original metadata for its products."""

import argparse
import hashlib
import json
import shutil
from collections import Counter, defaultdict
from pathlib import Path
from tempfile import TemporaryDirectory

import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.parquet as pq

SOURCE = Path("data/sources/esci-us-products-v1.manifest.json")


def sha(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def export(output: Path) -> None:
    manifest = json.loads(SOURCE.read_text(encoding="utf-8"))
    for item in manifest["sources"]:
        if sha(Path(item["path"])) != item["sha256"]:
            raise ValueError("Source hash differs from pinned revision")
    examples, products = [Path(item["path"]) for item in manifest["sources"]]
    if output.exists():
        raise FileExistsError(output)
    output.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=output.parent) as temporary:
        completed = Path(temporary) / "split"
        completed.mkdir()
        selected: dict[str, set[str]] = defaultdict(set)
        counts: Counter[str] = Counter()
        rows = pq.ParquetFile(examples)
        labels = completed / "test-judgments.parquet"
        with pq.ParquetWriter(labels, rows.schema_arrow, compression="zstd") as writer:
            for batch in rows.iter_batches(batch_size=16000):
                kept = batch.filter(pc.equal(batch["split"], "test"))
                if not kept.num_rows:
                    continue
                writer.write_batch(kept)
                for market, asin in zip(
                    kept["product_locale"].to_pylist(),
                    kept["product_id"].to_pylist(),
                    strict=True,
                ):
                    selected[market].add(asin)
                    counts[market] += 1
        needed = {market: ids.copy() for market, ids in selected.items()}
        metadata = pq.ParquetFile(products)
        docs = completed / "test-products.parquet"
        with pq.ParquetWriter(
            docs, metadata.schema_arrow, compression="zstd"
        ) as writer:
            for batch in metadata.iter_batches(batch_size=8000):
                keep = []
                for market, asin in zip(
                    batch["product_locale"].to_pylist(),
                    batch["product_id"].to_pylist(),
                    strict=True,
                ):
                    present = asin in selected[market]
                    if present:
                        needed[market].remove(asin)
                    keep.append(present)
                if any(keep):
                    writer.write_batch(batch.filter(pa.array(keep)))
        if any(needed.values()) or pq.ParquetFile(docs).metadata.num_rows != sum(
            map(len, selected.values())
        ):
            raise ValueError(
                "Source metadata does not cover every test product exactly once"
            )
        if pq.ParquetFile(labels).metadata.num_rows != counts.total():
            raise ValueError("Saved judgment count differs from original")
        for name in ("LICENSE", "NOTICE"):
            shutil.copyfile(examples.parent / name, completed / name)
        identity = {
            "source_revision": manifest["revision"],
            "source": manifest["sources"],
            "split": "all official test judgments, all locales and versions",
            "product_key": ["product_locale", "product_id"],
            "judgments": dict(counts),
            "products": {market: len(ids) for market, ids in selected.items()},
            "artifacts_sha256": {p.name: sha(p) for p in (labels, docs)},
        }
        (completed / "manifest.json").write_text(
            json.dumps(identity, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
        completed.rename(output)
    print(
        f"{counts.total():,} judgments, {sum(map(len, selected.values())):,} products",
        flush=True,
    )


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--output", required=True, type=Path)
    export(cli.parse_args().output)
