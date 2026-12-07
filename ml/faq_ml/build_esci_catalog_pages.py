"""Publish a paged read-only view of every product in the pinned ESCI metadata."""

import argparse
import hashlib
import json
import sqlite3
from contextlib import closing
from pathlib import Path

import pyarrow.parquet as pq

from data.sources.prepare_esci_products import clean
from .build_esci_test_browser import MARKETS, SOURCE, write_json

PAGE = 240


def build_catalog(path: Path, output: Path, test_database: Path) -> None:
    if path.exists() or output.exists():
        raise FileExistsError("Use a fresh working database and output directory")
    source = json.loads(SOURCE.read_text(encoding="utf-8"))["sources"][1]
    raw = Path(source["path"])
    with raw.open("rb") as f:
        if hashlib.file_digest(f, "sha256").hexdigest() != source["sha256"]:
            raise ValueError("Unexpected product metadata hash")
    columns = [
        "product_locale",
        "product_id",
        "product_title",
        "product_brand",
        "product_color",
    ]
    output.mkdir(parents=True)
    with closing(sqlite3.connect(path)) as db:
        db.execute("PRAGMA cache_size=-98304")
        db.execute("""CREATE TABLE products(market TEXT, asin TEXT, title TEXT, brand TEXT,
                    color TEXT, PRIMARY KEY(market,asin)) WITHOUT ROWID""")
        parquet = pq.ParquetFile(raw)
        for batch in parquet.iter_batches(columns=columns, batch_size=12000):
            db.executemany(
                "INSERT INTO products VALUES(?,?,?,?,?)",
                (
                    (
                        r["product_locale"],
                        r["product_id"],
                        clean(r["product_title"]),
                        clean(r["product_brand"]),
                        clean(r["product_color"]),
                    )
                    for r in batch.to_pylist()
                ),
            )
        db.commit()
    export_catalog_pages(path, output, test_database, parquet.metadata.num_rows)


def export_catalog_pages(
    path: Path, output: Path, test_database: Path, expected: int
) -> None:
    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=rw", uri=True)) as db:
        db.execute("PRAGMA cache_size=-65536")
        if not test_database.is_file():
            raise FileNotFoundError(test_database)
        db.execute(
            "ATTACH DATABASE ? AS test",
            (test_database.resolve().as_uri() + "?mode=ro",),
        )
        db.executescript("""CREATE TABLE coverage(market TEXT, asin TEXT, judgments INTEGER, first_query INTEGER,
                         PRIMARY KEY(market,asin)) WITHOUT ROWID;
                         INSERT INTO coverage SELECT market,asin,COUNT(*),MIN(query_id)
                         FROM test.judgments GROUP BY market,asin;""")
        total, covered = 0, 0
        for market in MARKETS:
            folder = output / market
            folder.mkdir()
            cur = db.execute(
                """
              SELECT p.asin,p.title,p.brand,p.color,COALESCE(c.judgments,0),c.first_query
              FROM products p LEFT JOIN coverage c USING(market,asin) WHERE p.market=? ORDER BY p.asin""",
                (market,),
            )
            pages = []
            while rows := cur.fetchmany(PAGE):
                write_json(folder / f"{len(pages)}.json", rows)
                pages.append([rows[0][0], rows[-1][0], len(rows)])
                covered += sum(r[4] for r in rows)
            n = sum(page[2] for page in pages)
            write_json(folder / "index.json", {"total": n, "pages": pages})
            total += n
            print(f"{market}: {n:,} products in {len(pages):,} pages", flush=True)
        if (
            total != expected
            or covered
            != db.execute("SELECT COUNT(*) FROM test.judgments").fetchone()[0]
        ):
            raise ValueError("Published product coverage differs from official source")
        db.commit()


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--work-db", required=True, type=Path)
    cli.add_argument("--test-db", required=True, type=Path)
    cli.add_argument("--output", required=True, type=Path)
    args = cli.parse_args()
    build_catalog(args.work_db, args.output, args.test_db)
