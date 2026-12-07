"""Resolve display-catalog photos by exact US ASIN. No image files are redistributed."""

import argparse
import hashlib
import io
import json
import re
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.parse import urlsplit

import pyarrow.parquet as pq
import requests
from PIL import Image

ROOT = Path(__file__).resolve().parents[2]
SQID = "crossingminds/shopping-queries-image-dataset"
SQID_REVISION = "d8b4aa89ea8a4238b4c2fa30d6da1fdde4af82ba"
JM = "J-MADRAL/AmazonESCI"
JM_REVISION = "b744b3ab0658405819f766c1e0ce053b16e25496"
METADATA = {
    "product_image_urls.parquet": (
        SQID,
        SQID_REVISION,
        "data/",
        "e6fc69c6870d37448b96fa3f6b0986c53c992a8632199361c773d88cfa92ef47",
    ),
    "supp_product_image_urls.parquet": (
        SQID,
        SQID_REVISION,
        "data/",
        "07c2e237e418b1f5b27f9f9c144bb88051deba9f18dd81364dd180ce8a967c7f",
    ),
    "catalog-ids.txt": (
        JM,
        JM_REVISION,
        "",
        "98cd55cc47712083964049875bc2dd8999c787b0c797c0df344c5fed76672e2c",
    ),
    "catalog-offsets.txt": (
        JM,
        JM_REVISION,
        "",
        "ba2349d825ae07e6edba66cf7b96c84e2ed763b5a4a78604076ff4b3df59f69a",
    ),
}
CATALOG_BYTES = 2585966206
# The ASIN resolver also returns valid HTTP 200 placeholder images for unknown IDs.
PLACEHOLDERS = {
    "cf4724b2f736ed1a0ae6bc28f1ead963d9cd2c1fd87b6ef32e7799fc1c5c8bda",
    "11856424f81b86d275f343352af7df88bae8e34b4a17322ed93c2856d49793f6",
}
CDN = {"m.media-amazon.com", "images-na.ssl-images-amazon.com", "images.amazon.com"}


def metadata_file(cache: Path, name: str) -> Path:
    repo, revision, prefix, checksum = METADATA[name]
    path = cache / name
    if not path.exists():
        response = requests.get(
            f"https://huggingface.co/datasets/{repo}/resolve/{revision}/{prefix}{name}",
            timeout=45,
        )
        response.raise_for_status()
        if hashlib.sha256(response.content).hexdigest() != checksum:
            raise ValueError(f"Invalid metadata digest for {name}")
        path.write_bytes(response.content)
    if hashlib.sha256(path.read_bytes()).hexdigest() != checksum:
        raise ValueError(f"Cached metadata digest mismatch for {name}")
    return path


def read_squid(cache: Path, targets: set[str]) -> dict[str, str]:
    images = {}
    for name in METADATA:
        if name.endswith(".parquet"):
            records = pq.read_table(
                metadata_file(cache, name), columns=["product_id", "image_url"]
            )
            for r in records.to_pylist():
                if r["product_id"] in targets and r["image_url"]:
                    images[r["product_id"]] = r["image_url"]
    return images


def indexed_records(cache: Path, targets: set[str], workers: int) -> dict:
    offsets = {}
    position = 0
    with (
        metadata_file(cache, "catalog-ids.txt").open() as ids,
        metadata_file(cache, "catalog-offsets.txt").open() as sizes,
    ):
        if int(next(sizes)) != 0:
            raise ValueError("Unexpected first catalogue offset")
        for raw_id, raw_size in zip(ids, sizes, strict=True):
            end = position + int(raw_size)
            asin = raw_id.strip()
            if asin in targets:
                offsets[asin] = (position, end - 1)
            position = end
    if position != CATALOG_BYTES:
        raise ValueError("Inconsistent pinned catalogue length")
    file = cache / f"catalog-{JM_REVISION}.json"
    rows = json.loads(file.read_text(encoding="utf-8")) if file.exists() else {}

    def fetch(asin: str):
        first, last = offsets[asin]
        url = f"https://huggingface.co/datasets/{JM}/resolve/{JM_REVISION}/catalog.jsonl?asin={asin}"
        with requests.get(
            url, headers={"Range": f"bytes={first}-{last}"}, stream=True, timeout=20
        ) as response:
            if (
                response.status_code != 206
                or response.headers.get("Content-Range")
                != f"bytes {first}-{last}/{CATALOG_BYTES}"
            ):
                raise ValueError(f"Byte range unavailable for {asin}")
            row = response.json()
            if row["id"] != asin:
                raise ValueError("Catalogue row identity mismatch")
            return asin, {
                "url": row["image"],
                "title": row["title"],
                "range": [first, last],
            }

    with ThreadPoolExecutor(workers) as pool:
        rows.update(pool.map(fetch, sorted(offsets.keys() - rows.keys())))
    file.write_text(json.dumps(rows, ensure_ascii=False), encoding="utf-8")
    return rows


def valid_url(url: str) -> bool:
    u = urlsplit(url)
    return (
        u.scheme == "https"
        and u.netloc in CDN
        and (
            "/images/I/" in u.path
            or re.fullmatch(r"/images/P/[A-Z0-9]{10}\.01\.LZZZZZZZ\.jpg", u.path)
            is not None
        )
    )


def inspect(url: str):
    if not url or not valid_url(url):
        return None
    try:
        with requests.get(
            url, stream=True, allow_redirects=False, timeout=(7, 12)
        ) as response:
            if response.status_code != 200 or not response.headers.get(
                "Content-Type", ""
            ).startswith("image/"):
                return None
            body = bytearray()
            for part in response.iter_content(32768):
                body.extend(part)
                if len(body) > 8_000_000:
                    return None
        sha = hashlib.sha256(body).hexdigest()
        if sha in PLACEHOLDERS:
            return None
        with Image.open(io.BytesIO(body)) as image:
            w, h = image.size
            if min(w, h) < 64 or w * h > 32_000_000:
                return None
            image.load()
            darkest, lightest = image.convert("L").getextrema()
            if darkest == lightest:
                return None
            return {"width": w, "height": h, "sha256": sha}
    except (
        requests.RequestException,
        OSError,
        ValueError,
        Image.DecompressionBombError,
    ):
        return None


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument(
        "--catalog",
        type=Path,
        default=ROOT / "data/processed/esci-us-products-v1/products.demo.jsonl",
    )
    ap.add_argument(
        "--output",
        type=Path,
        default=ROOT / "frontend/public/assets/product-images.json",
    )
    ap.add_argument("--cache", type=Path, default=ROOT / "work/product-image-audit")
    ap.add_argument("--workers", type=int, choices=range(1, 9), default=6)
    args = ap.parse_args()
    args.cache.mkdir(exist_ok=True, parents=True)
    products = {
        r["productId"]: r
        for line in args.catalog.read_text(encoding="utf-8").splitlines()
        if (r := json.loads(line))["locale"] == "us"
    }
    sq = read_squid(args.cache, set(products))
    jm = indexed_records(args.cache, set(products), args.workers)

    def lookup(asin: str):
        candidates = [(sq.get(asin), "SQID")]
        if jm.get(asin, {}).get("title") == products[asin]["title"]:
            candidates.append((jm[asin]["url"], "J-MADRAL"))
        candidates.append(
            (
                f"https://m.media-amazon.com/images/P/{asin}.01.LZZZZZZZ.jpg",
                "Amazon ASIN",
            )
        )
        for url, source in candidates:
            audit = inspect(url)
            if audit:
                return asin, {
                    "url": url,
                    "sourceLabel": source,
                    "sourceUrl": "https://www.amazon.com/dp/" + asin,
                    **audit,
                }
        return asin, None

    with ThreadPoolExecutor(args.workers) as pool:
        results = {
            asin: data for asin, data in pool.map(lookup, sorted(products)) if data
        }
    counts = Counter(v["sha256"] for v in results.values())
    accepted = {a: v for a, v in results.items() if counts[v["sha256"]] == 1}
    manifest = {
        "version": 1,
        "items": {
            products[a]["id"]: {k: v[k] for k in ("url", "sourceLabel", "sourceUrl")}
            for a, v in accepted.items()
        },
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    audit = {
        "catalogEntries": len(products),
        "matched": len(accepted),
        "rows": accepted,
        "duplicateImageIds": [
            a for a, v in results.items() if counts[v["sha256"]] != 1
        ],
        "unmatched": sorted(set(products) - accepted.keys()),
    }
    (args.cache / "matched.json").write_text(
        json.dumps(audit, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(
        json.dumps(
            {
                "matched": len(accepted),
                "sources": Counter(v["sourceLabel"] for v in accepted.values()),
            }
        )
    )


if __name__ == "__main__":
    main()
