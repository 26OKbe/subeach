"""Build a browsing catalog from real training-candidate products and pinned SQID images."""

import argparse
import hashlib
import json
import re
import shutil
from collections import Counter, defaultdict
from pathlib import Path

from prepare_esci_products import make_demo
from prepare_product_images import ROOT, inspect, read_squid

# These are local navigation labels. Each pattern denotes a recognizable item type.
TYPES = {
    "kitchen": (
        "厨房烹饪",
        [
            "frying pan",
            "saucepan",
            "cutting board",
            "mixing bowl",
            "kitchen knife",
            "baking sheet",
            "measuring cup",
            "oven mitt",
            "food processor",
            "rice cooker",
            "tea kettle",
            "coffee grinder",
            "toaster",
        ],
    ),
    "garden": (
        "园艺庭院",
        [
            "planter",
            "plant pot",
            "pruning shears",
            "garden hose",
            "watering can",
            "garden gloves",
            "garden trowel",
            "raised garden bed",
            "flower pot",
            "potting soil",
            "garden shovel",
            "grow bag",
            "bird feeder",
        ],
    ),
    "pet": (
        "宠物用品",
        [
            "dog leash",
            "dog collar",
            "cat litter",
            "dog bed",
            "cat tree",
            "dog treats",
            "dog toy",
            "cat toy",
            "dog harness",
            "cat food",
            "dog food",
            "pet carrier",
            "dog bowl",
            "dog crate",
            "dog shampoo",
        ],
    ),
    "outdoors": (
        "运动户外",
        [
            "camping tent",
            "sleeping bag",
            "camping chair",
            "hiking poles",
            "trekking poles",
            "camping lantern",
            "yoga mat",
            "jump rope",
            "basketball",
            "tennis racket",
            "swim goggles",
            "bike helmet",
            "golf balls",
            "hiking boots",
            "fishing reel",
        ],
    ),
    "office": (
        "文具办公",
        [
            "sticky notes",
            "ballpoint pen",
            "gel pen",
            "highlighter",
            "pencil case",
            "pencil sharpener",
            "notebook",
            "paper clip",
            "stapler",
            "whiteboard",
            "binder clips",
            "file folder",
            "marker pen",
            "mechanical pencil",
        ],
    ),
    "home": (
        "家居生活",
        [
            "bath towel",
            "shower curtain",
            "throw blanket",
            "duvet cover",
            "pillowcase",
            "table lamp",
            "laundry basket",
            "wall clock",
            "bath mat",
            "picture frame",
            "bed sheet",
            "bath rug",
            "candlestick",
            "storage basket",
        ],
    ),
    "bags": (
        "箱包出行",
        [
            "suitcase",
            "backpack",
            "luggage",
            "duffel bag",
            "duffle bag",
            "tote bag",
            "messenger bag",
            "crossbody bag",
            "shoulder bag",
            "travel bag",
            "laptop bag",
            "briefcase",
            "wallet",
        ],
    ),
    "apparel": (
        "服饰穿戴",
        [
            "hoodie",
            "sweatshirt",
            "t-shirt",
            "t shirt",
            "pajama",
            "leggings",
            "cardigan",
            "pullover",
            "jogger",
            "sweater",
            "polo shirt",
            "blouse",
            "denim jacket",
            "socks",
            "swimsuit",
        ],
    ),
    "care": (
        "洗护个护",
        [
            "shampoo",
            "conditioner",
            "body wash",
            "body lotion",
            "face cream",
            "hand cream",
            "toothbrush",
            "toothpaste",
            "hair dryer",
            "lip balm",
            "sunscreen",
            "facial cleanser",
            "deodorant",
            "moisturizer",
            "nail polish",
        ],
    ),
    "toys": (
        "玩具游戏",
        [
            "jigsaw puzzle",
            "building blocks",
            "board game",
            "play dough",
            "plush toy",
            "action figure",
            "toy car",
            "stuffed animal",
            "dollhouse",
            "teddy bear",
            "train set",
            "water gun",
            "remote control car",
            "toy train",
        ],
    ),
    "electronics": (
        "数码电子",
        [
            "earbud",
            "headphone",
            "mouse",
            "keyboard",
            "charger",
            "usb cable",
            "webcam",
            "headset",
        ],
    ),
    "drinks": (
        "食品饮料",
        [
            "pepsi",
            "coca-cola",
            "coffee beans",
            "k-cup",
            "sparkling water",
            "green tea",
            "protein bar",
            "peanut butter",
            "fruit juice",
        ],
    ),
}
EXPANDED = list(TYPES)[:10]
PATTERNS = {
    cat: [
        (name, re.compile(r"\b" + re.escape(name) + r"(?:s|es)?\b", re.I))
        for name in names
    ]
    for cat, (_, names) in TYPES.items()
}
EXCLUDE_SELECTION = re.compile(
    r"\b(replacement|compatible with|repair kit|accessor(?:y|ies) for|party supplies|kindle edition|guide to|uncensored|explicit|firearm|gun holster)\b",
    re.I,
)
OFF_TOPIC = re.compile(
    r"\b(resin molds?|photography props?|newborn props?|air condition(?:er|ing)|skin stapler|tactical pen|head protector|sunscreen sleeves?|real littles|doll travel|doll clothes|arcade game)\b",
    re.I,
)
BASE_SHA = "030bf1d556a374309df65e0ff4e7a14c52783d69d1de858e2591889ddd4786b9"


def classify(title: str):
    if OFF_TOPIC.search(title):
        return "other", ""
    if re.search(r"\bplanters\b.*\b(nuts|cashews|peanuts)\b", title, re.I):
        return "drinks", "nuts"
    if re.search(r"\bhighlighter\b.*\b(makeup|bronzer|palette)\b", title, re.I):
        return "care", "face makeup"
    candidates = []
    for category, patterns in PATTERNS.items():
        for name, pattern in patterns:
            hit = pattern.search(title[:120])
            if hit:
                candidates.append((hit.start(), -len(name), category, name))
    if not candidates:
        return "other", ""
    _, _, category, item_type = min(candidates)
    return category, item_type


def rank(asin: str) -> str:
    return hashlib.sha256(("subeach-category-v1|" + asin).encode()).hexdigest()


def read_lines(path: Path):
    with path.open(encoding="utf-8") as stream:
        for line in stream:
            yield json.loads(line)


def build(args):
    dataset = ROOT / "data/processed/esci-us-products-v1"
    baseline = dataset / "products.demo.jsonl"
    original_bytes = baseline.read_bytes()
    if hashlib.sha256(original_bytes).hexdigest() != BASE_SHA:
        raise ValueError("Base display catalog changed")
    base = {p["id"]: p for p in read_lines(baseline)}
    train = {
        cid
        for q in read_lines(dataset / "queries.jsonl")
        if q["split"] == "train"
        for cid in q["candidate_ids"]
    }
    products = {
        p["id"]: p for p in read_lines(dataset / "corpus.jsonl") if p["id"] in train
    }
    if not (set(base) <= train and len(products) == 84818):
        raise ValueError("Unexpected training candidates")
    cache = ROOT / "work/product-image-audit"
    cache.mkdir(parents=True, exist_ok=True)
    sqid = read_squid(cache, {p["productId"] for p in products.values()})
    selected_file = Path(__file__).with_name("expanded-catalog-selection.json")
    if args.propose:
        if args.propose.resolve() == selected_file.resolve():
            raise ValueError("Use a new file for a proposed selection.")
        # Round robin across item types and distinct brands to keep samples varied.
        grouped = defaultdict(lambda: defaultdict(list))
        for cid, p in products.items():
            text = p["title"]
            if (
                cid in base
                or not p["brand"]
                or p["productId"] not in sqid
                or EXCLUDE_SELECTION.search(text)
            ):
                continue
            category, item_type = classify(text)
            if category in EXPANDED:
                grouped[category][item_type].append(cid)
        selected = {}
        for cat in EXPANDED:
            seen_brands = set()
            buckets = {k: iter(sorted(v, key=rank)) for k, v in grouped[cat].items()}
            while len([c for c in selected.values() if c == cat]) < 15:
                start = len(selected)
                for kind in sorted(buckets):
                    for cid in buckets[kind]:
                        p = products[cid]
                        brand = p["brand"].casefold().strip()
                        if brand in seen_brands:
                            continue
                        if inspect(sqid[p["productId"]]):
                            selected[cid] = cat
                            seen_brands.add(brand)
                            break
                    if sum(v == cat for v in selected.values()) == 15:
                        break
                if len(selected) == start:
                    raise ValueError("Insufficient distinct products for " + cat)
        args.propose.parent.mkdir(exist_ok=True, parents=True)
        args.propose.write_text(json.dumps(selected, indent=2) + "\n", encoding="utf-8")
        return
    selected = json.loads(selected_file.read_text(encoding="utf-8"))
    if set(selected) & set(base) or Counter(selected.values()) != Counter(
        {k: 15 for k in EXPANDED}
    ):
        raise ValueError("Unexpected selection")
    expanded = make_demo(products, set(selected), 20261207)
    for p in expanded:
        if (
            p["id"] not in train
            or selected[p["id"]] != classify(p["title"])[0]
            or p["text"] != p["retrievalText"]
        ):
            raise ValueError("Catalog provenance differs")
    args.out.mkdir(exist_ok=True, parents=True)
    rows = "".join(json.dumps(p, ensure_ascii=False) + "\n" for p in expanded).encode(
        "utf-8"
    )
    (args.out / "products.demo.jsonl").write_bytes(original_bytes + rows)
    for name in ["LICENSE", "NOTICE"]:
        shutil.copyfile(dataset / name, args.out / name)
    args.navigation.parent.mkdir(exist_ok=True, parents=True)
    # The original catalog includes ambiguous short titles; its manual review uses
    # product names, brands and available descriptions, with uncertain items left as other.
    base_labels = json.loads(
        Path(__file__)
        .with_name("base-catalog-categories.json")
        .read_text(encoding="utf-8")
    )
    labels = {key: value[0] for key, value in TYPES.items()} | {
        "media": "图书影音",
        "tools": "工具汽配",
        "health": "健康护理",
        "baby": "母婴用品",
        "music": "乐器音响",
        "accessories": "首饰配饰",
        "craft": "美术手工",
        "party": "派对用品",
        "other": "其他商品",
    }
    if (
        base_labels.keys() != base.keys()
        or not set(base_labels.values()) <= labels.keys()
    ):
        raise ValueError("Incomplete original catalog category index")
    by_id = base_labels | selected
    # Extend the frozen first release without losing its verified historical images.
    images = json.loads(args.base_images.read_text(encoding="utf-8"))
    images["items"] = {
        cid: data for cid, data in images["items"].items() if cid in base
    }
    for product in expanded:
        asin = product["productId"]
        images["items"][product["id"]] = {
            "url": sqid[asin],
            "sourceLabel": "SQID",
            "sourceUrl": "https://www.amazon.com/dp/" + asin,
        }
    args.images.write_text(
        json.dumps(images, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
        newline="\r\n",
    )
    preferred = {
        "kitchen": "us:B008J8MJIQ",
        "garden": "us:B08TC7TFZ9",
        "pet": "us:B0000AH3RR",
        "outdoors": "us:B0874GPJ98",
        "office": "us:B07DHHYLRT",
        "home": "us:B00CM5SVO8",
        "bags": "us:B07KM2WKSK",
        "apparel": "us:B016YKL5QW",
        "care": "us:B01F6XZ6BS",
        "toys": "us:B00D8STBHY",
        "electronics": "us:B003ELYQJI",
        "drinks": "us:B079T2CM5V",
        "other": "us:B07TLL1H7F",
    }
    categories = []
    for key, label in labels.items():
        eligible = [
            cid for cid, cat in by_id.items() if cat == key and cid in images["items"]
        ]
        if not eligible:
            raise ValueError("No pictured representative for " + key)
        featured = preferred.get(key)
        if featured not in eligible:
            featured = next((cid for cid in selected if cid in eligible), eligible[0])
        categories.append({"id": key, "label": label, "featuredId": featured})
    nav = {"version": 1, "categories": categories, "items": dict(sorted(by_id.items()))}
    navigation = json.dumps(nav, ensure_ascii=False, indent=2) + "\n"
    args.navigation.write_text(navigation, encoding="utf-8", newline="\r\n")
    (args.out / "product-categories.json").write_text(
        navigation, encoding="utf-8", newline="\r\n"
    )
    print(
        json.dumps(
            {
                "count": len(by_id),
                "categories": Counter(by_id.values()),
                "sha256": hashlib.sha256(original_bytes + rows).hexdigest(),
                "images": len(images["items"]),
            }
        )
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--propose",
        type=Path,
        help="Write an alternative selection for review instead of rebuilding the frozen catalog.",
    )
    parser.add_argument("--out", type=Path, default=ROOT / "data/catalog/expanded-v1")
    parser.add_argument(
        "--navigation",
        type=Path,
        default=ROOT / "frontend/public/assets/product-categories.json",
    )
    parser.add_argument(
        "--base-images",
        type=Path,
        default=ROOT / "frontend/public/assets/product-images.json",
        help="The original 500-product release image manifest",
    )
    parser.add_argument(
        "--images",
        type=Path,
        default=ROOT / "frontend/public/assets/product-images.json",
        help="Output image manifest for the expanded catalog",
    )
    build(parser.parse_args())
