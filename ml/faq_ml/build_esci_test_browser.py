"""Build the complete three-market ESCI test database and its static query browser."""

import argparse
import hashlib
import json
import shutil
import sqlite3
from collections import defaultdict
from contextlib import closing
from itertools import groupby
from pathlib import Path

import pyarrow.compute as pc
import pyarrow.parquet as pq

from data.sources.prepare_esci_products import clean

SOURCE = Path("data/sources/esci-us-products-v1.manifest.json")
MARKETS = ("us", "es", "jp")
CHUNK = 48


def write_json(path: Path, value: object) -> None:
    path.write_text(
        json.dumps(value, ensure_ascii=False, separators=(",", ":")), encoding="utf-8"
    )


def build_database(path: Path) -> None:
    source = json.loads(SOURCE.read_text(encoding="utf-8"))
    examples, products = [Path(x["path"]) for x in source["sources"]]
    for file, entry in zip((examples, products), source["sources"], strict=True):
        with file.open("rb") as stream:
            if hashlib.file_digest(stream, "sha256").hexdigest() != entry["sha256"]:
                raise ValueError(f"Source checksum mismatch for {file}")
    if path.exists():
        raise FileExistsError(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(".building")
    with closing(sqlite3.connect(temp)) as db:
        db.execute("PRAGMA cache_size=-65536")
        db.executescript("""
          CREATE TABLE judgments(example_id INTEGER PRIMARY KEY, market TEXT NOT NULL,
            query_id INTEGER NOT NULL, query TEXT NOT NULL, asin TEXT NOT NULL,
            esci_label TEXT NOT NULL CHECK(esci_label IN ('E','S','C','I')),
            small_version INTEGER NOT NULL, large_version INTEGER NOT NULL);
          CREATE TABLE products(market TEXT NOT NULL, asin TEXT NOT NULL,
            title TEXT, brand TEXT, color TEXT, PRIMARY KEY(market,asin)) WITHOUT ROWID;
        """)
        for batch in pq.ParquetFile(examples).iter_batches(batch_size=16000):
            rows = batch.filter(pc.equal(batch["split"], "test")).to_pylist()
            db.executemany(
                "INSERT INTO judgments VALUES (?,?,?,?,?,?,?,?)",
                (
                    (
                        r["example_id"],
                        r["product_locale"],
                        r["query_id"],
                        r["query"],
                        r["product_id"],
                        r["esci_label"],
                        r["small_version"],
                        r["large_version"],
                    )
                    for r in rows
                ),
            )
        db.execute(
            "CREATE UNIQUE INDEX query_candidates ON judgments(market,query_id,asin)"
        )
        needed = defaultdict(set)
        for market, asin in db.execute("SELECT DISTINCT market,asin FROM judgments"):
            needed[market].add(asin)
        if set(needed) != set(MARKETS):
            raise ValueError("Unexpected test markets")
        columns = [
            "product_locale",
            "product_id",
            "product_title",
            "product_brand",
            "product_color",
        ]
        for batch in pq.ParquetFile(products).iter_batches(
            columns=columns, batch_size=12000
        ):
            db.executemany(
                "INSERT INTO products VALUES (?,?,?,?,?)",
                (
                    (
                        r["product_locale"],
                        r["product_id"],
                        clean(r["product_title"]),
                        clean(r["product_brand"]),
                        clean(r["product_color"]),
                    )
                    for r in batch.to_pylist()
                    if r["product_id"] in needed[r["product_locale"]]
                ),
            )
        if db.execute("SELECT COUNT(*) FROM products").fetchone()[0] != sum(
            map(len, needed.values())
        ):
            raise ValueError("Missing product metadata rows")
        if db.execute(
            "SELECT 1 FROM judgments GROUP BY market,query_id HAVING COUNT(DISTINCT query)>1 LIMIT 1"
        ).fetchone():
            raise ValueError("An official query_id maps to multiple query texts")
        db.commit()
    temp.rename(path)


def attach_predictions(db: sqlite3.Connection, experiment: Path) -> None:
    """Check both schemes against source identity before displaying or aggregating scores."""
    for method in ("neural", "bm25"):
        db.execute(
            f"CREATE TEMP TABLE {method}(example_id INTEGER PRIMARY KEY, rank INTEGER NOT NULL)"
        )
        for market in MARKETS:
            folder = experiment if market == "us" else experiment / f"transfer-{market}"
            path = folder / method / "predictions.parquet"
            db.execute("""CREATE TEMP TABLE incoming(id INTEGER PRIMARY KEY, qid INTEGER, asin TEXT,
                       label TEXT, small INTEGER, rank INTEGER NOT NULL CHECK(rank>=1),
                       score REAL NOT NULL CHECK(score BETWEEN -1e308 AND 1e308))""")
            cols = [
                "example_id",
                "query_id",
                "product_id",
                "esci_label",
                "small_version",
                "rank",
                "score",
            ]
            for batch in pq.ParquetFile(path).iter_batches(
                columns=cols, batch_size=16000
            ):
                db.executemany(
                    "INSERT INTO incoming VALUES (?,?,?,?,?,?,?)",
                    zip(*(batch[name].to_pylist() for name in cols), strict=True),
                )
            correct = db.execute(
                """SELECT COUNT(*) FROM incoming i JOIN judgments j
              ON j.example_id=i.id AND j.query_id=i.qid AND j.asin=i.asin AND j.esci_label=i.label
              AND j.small_version=i.small AND j.market=?""",
                (market,),
            ).fetchone()[0]
            actual = db.execute("SELECT COUNT(*) FROM incoming").fetchone()[0]
            needed = db.execute(
                "SELECT COUNT(*) FROM judgments WHERE market=?", (market,)
            ).fetchone()[0]
            invalid_ranks = db.execute("""SELECT 1 FROM (
                       SELECT rank, ROW_NUMBER() OVER(PARTITION BY qid ORDER BY score DESC,asin) AS expected
                       FROM incoming) WHERE rank != expected LIMIT 1""").fetchone()
            if needed != actual or actual != correct or invalid_ranks:
                raise ValueError(
                    f"{market}/{method} predictions disagree with official judgments or ranks"
                )
            db.execute(f"INSERT INTO {method} SELECT id,rank FROM incoming")
            db.execute("DROP TABLE incoming")


def export_site(path: Path, output: Path, experiment: Path) -> None:
    output.mkdir(parents=True, exist_ok=False)
    manifest = {
        "markets": {},
        "source": json.loads(SOURCE.read_text(encoding="utf-8"))["revision"],
    }
    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        attach_predictions(db, experiment)
        for market in MARKETS:
            folder = output / market
            folder.mkdir()
            counts = db.execute(
                "SELECT COUNT(DISTINCT query_id),COUNT(DISTINCT asin),COUNT(*) FROM judgments WHERE market=?",
                (market,),
            ).fetchone()
            manifest["markets"][market] = dict(
                zip(("queries", "products", "pairs"), counts, strict=True)
            )
            rows = db.execute(
                """
              SELECT j.query_id,j.query,j.example_id,j.asin,p.title,p.brand,p.color,j.esci_label,j.small_version,n.rank,b.rank
              FROM judgments j JOIN products p ON p.market=j.market AND p.asin=j.asin
              LEFT JOIN neural n USING(example_id) LEFT JOIN bm25 b USING(example_id)
              WHERE j.market=? ORDER BY j.query_id,j.example_id""",
                (market,),
            )
            index, chunk = [], {}
            for n, (qid, group) in enumerate(groupby(rows, key=lambda r: r[0])):
                items = list(group)
                chunk_id = n // CHUNK
                index.append([qid, items[0][1], len(items), chunk_id])
                chunk[qid] = [row[2:] for row in items]
                if len(chunk) == CHUNK or n + 1 == counts[0]:
                    write_json(folder / f"{chunk_id}.json", chunk)
                    chunk = {}
            if len(index) != counts[0] or sum(row[2] for row in index) != counts[2]:
                raise ValueError(f"Incomplete export for {market}")
            write_json(folder / "queries.json", index)
    for name in ("LICENSE", "NOTICE"):
        base = json.loads(SOURCE.read_text(encoding="utf-8"))["sources"][0]["path"]
        shutil.copyfile(Path(base).parent / name, output / f"{name}.txt")
    write_json(output / "manifest.json", manifest)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("mode", choices=["database", "web"])
    cli.add_argument("--database", type=Path, required=True)
    cli.add_argument("--output", type=Path)
    cli.add_argument(
        "--experiment", type=Path, default=Path("experiments/esci-us-official-full-v1")
    )
    args = cli.parse_args()
    if args.mode == "database":
        build_database(args.database)
    elif args.output:
        export_site(args.database, args.output, args.experiment)
    else:
        cli.error("web requires --output")
