"""Render the actual PDF with native Poppler; inspect DOCX structure only.

The produced contact sheets must still be visually inspected. No Word UI or
Office automation is invoked, and PDF layout does not certify DOCX pagination.
"""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import xml.etree.ElementTree as ET
import zipfile

from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[2]
STEM = "subeach_真实商品三种子实验报告（内容稿）"


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--poppler-bin", type=Path, required=True)
    parser.add_argument("--stem", default=STEM)
    parser.add_argument("--artifacts", type=Path, default=ROOT / "outputs")
    parser.add_argument(
        "--render-dir", type=Path, default=ROOT / "work/v3-report-render"
    )
    args = parser.parse_args()
    pdf = args.artifacts / f"{args.stem}.pdf"
    docx = args.artifacts / f"{args.stem}.docx"
    provenance = json.loads(
        (args.artifacts / f"{args.stem}.provenance.json").read_text(encoding="utf-8")
    )
    for artifact in (pdf, docx):
        if sha(artifact) != provenance["artifact_sha256"][artifact.name]:
            raise ValueError("Artifact no longer matches build provenance")
    args.render_dir.mkdir(parents=True, exist_ok=True)
    text_file = args.render_dir / "pdf-text.xhtml"
    text_binary = args.poppler_bin / "pdftotext.exe"
    if not text_binary.exists():
        text_binary = args.poppler_bin / "pdftotext"
    if text_binary.exists():
        subprocess.run(
            [str(text_binary), "-bbox-layout", str(pdf), str(text_file)],
            check=True,
            capture_output=True,
        )
        text_engine = "Poppler pdftotext"
    else:
        # The supplied Windows runtime contains pdftoppm/pdfinfo only. Reuse its
        # already installed optional reader; do not install an inference stack.
        import pymupdf

        document = pymupdf.open(pdf)
        root = ET.Element("html", {"xmlns": "http://www.w3.org/1999/xhtml"})
        for page in document:
            page_xml = ET.SubElement(
                root,
                "page",
                {"width": str(page.rect.width), "height": str(page.rect.height)},
            )
            for word in page.get_text("words"):
                ET.SubElement(
                    page_xml,
                    "word",
                    dict(zip(("xMin", "yMin", "xMax", "yMax"), map(str, word[:4]))),
                ).text = word[4]
        ET.ElementTree(root).write(text_file, encoding="utf-8", xml_declaration=True)
        document.close()
        text_engine = "Existing optional PyMuPDF; native pdftotext unavailable"
    for executable, arguments in (
        ("pdftoppm", ["-r", "110", "-png", str(pdf), str(args.render_dir / "page")]),
    ):
        binary = args.poppler_bin / (executable + ".exe")
        if not binary.exists():
            binary = args.poppler_bin / executable
        subprocess.run([str(binary), *arguments], check=True, capture_output=True)
    namespace = {"x": "http://www.w3.org/1999/xhtml"}
    pages = ET.parse(text_file).findall(".//x:page", namespace)
    page_rows, full_text = [], []
    for index, page in enumerate(pages, 1):
        words = page.findall(".//x:word", namespace)
        text = " ".join(word.text or "" for word in words)
        full_text.append(text)
        width, height = float(page.attrib["width"]), float(page.attrib["height"])
        outside = [
            word.text
            for word in words
            if float(word.attrib["xMin"]) < 0
            or float(word.attrib["yMin"]) < 0
            or float(word.attrib["xMax"]) > width
            or float(word.attrib["yMax"]) > height
        ]
        page_rows.append(
            {
                "page": index,
                "words": len(words),
                "text_prefix": text[:120],
                "words_outside_page": outside,
            }
        )
    with zipfile.ZipFile(docx) as archive:
        zip_error = archive.testzip()
        document_xml = ET.fromstring(archive.read("word/document.xml"))
        docx_text = "".join(document_xml.itertext())
        docx_checks = {
            "valid_zip": zip_error is None,
            "brand_present": "subeach" in docx_text,
            "local_test_section": "本地保留测试" in docx_text,
            "three_seed_method": "样本标准差" in docx_text,
            "initialization_fallback_disclosed": "初始化回退" in docx_text,
            "conditional_query_interval": "query bootstrap" in docx_text,
            "ustc_template_not_applied_disclosed": "尚未套用" in docx_text,
            "visual_pagination_verified": False,
        }
    images = sorted(
        args.render_dir.glob("page-*.png"),
        key=lambda item: int(item.stem.split("-")[-1]),
    )
    if len(images) != len(pages):
        raise ValueError(
            "Rendered image count differs from PDF page count; use a clean render directory"
        )
    sheets = []
    for first in range(0, len(images), 8):
        sheet = Image.new("RGB", (4 * 360, 2 * 545), "#e5eaf0")
        draw = ImageDraw.Draw(sheet)
        for slot, path in enumerate(images[first : first + 8]):
            with Image.open(path) as source:
                image = source.convert("RGB")
                image.thumbnail((350, 510))
                x, y = (slot % 4) * 360 + 5, (slot // 4) * 545 + 25
                sheet.paste(image, (x, y))
                draw.text((x, y - 18), f"Page {first + slot + 1}", fill="black")
        path = args.render_dir / f"contact-sheet-{first // 8 + 1:02d}.png"
        sheet.save(path)
        sheets.append(path.as_posix())
    result = {
        "pdf_pages": len(pages),
        "text_extraction_engine": text_engine,
        "expected_logical_pages": provenance["logical_pages"],
        "pdf_page_count_matches": len(pages) == provenance["logical_pages"],
        "pages": page_rows,
        "docx_checks": docx_checks,
        "contact_sheets": sheets,
        "artifact_sha256": {path.name: sha(path) for path in (pdf, docx)},
        "pdf_visual_review": "pending independent inspection of rendered pages",
        "docx_validation_scope": "ZIP/XML/content structure only; no available headless Office renderer, no Windows UI automation",
        "no_model_or_evaluation_invoked": True,
    }
    output = args.render_dir / "checks.json"
    output.write_text(
        json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(
        json.dumps(
            {
                "pdf_pages": len(pages),
                "logical_pages": provenance["logical_pages"],
                "checks": output.as_posix(),
                "contact_sheets": sheets,
            },
            ensure_ascii=False,
        )
    )


if __name__ == "__main__":
    main()
