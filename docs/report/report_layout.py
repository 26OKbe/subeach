"""Shared Word/PDF rendering for verified research reports; not the USTC template."""

from __future__ import annotations
import os
import re
from pathlib import Path
from xml.sax.saxutils import escape
from docx import Document
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Inches, Pt, RGBColor
from docx.enum.table import WD_TABLE_ALIGNMENT, WD_CELL_VERTICAL_ALIGNMENT
from PIL import Image
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import (
    SimpleDocTemplate,
    Paragraph,
    Spacer,
    Image as RLImage,
    Table,
    TableStyle,
    PageBreak,
)

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "outputs"
STEM = "真实商品三种子实验报告（内容稿）"
BLUE, NAVY, TEXT, MUTED = "#216DB5", "#173B63", "#283748", "#68798B"
FONT = os.environ.get(
    "FAQ_REPORT_FONT",
    str(Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts/msyh.ttc"),
)
BOLD = os.environ.get(
    "FAQ_REPORT_FONT_BOLD",
    str(Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts/msyhbd.ttc"),
)


def p(text, small=False):
    return ("small" if small else "p", text)


def h(text):
    return ("h", text)


def table(rows, widths=None):
    return ("table", (rows, widths))


def fig(path, caption, width=6.65):
    return ("fig", (path, caption, width))


def link(label, url):
    return f'<a href="{url}">{escape(label)}</a>'


def plain_markup(text):
    return re.sub(r"<[^>]+>", "", text)


def add_docx_text(paragraph, text):
    cursor = 0
    for match in re.finditer(r'<a href="([^"]+)">(.*?)</a>', text):
        if match.start() > cursor:
            paragraph.add_run(text[cursor : match.start()])
        url, label = match.groups()
        rel = paragraph.part.relate_to(
            url,
            "http://schemas.openxmlformats.org/officeDocument/2006/relationships/hyperlink",
            is_external=True,
        )
        element = OxmlElement("w:hyperlink")
        element.set(qn("r:id"), rel)
        run = OxmlElement("w:r")
        props = OxmlElement("w:rPr")
        color = OxmlElement("w:color")
        color.set(qn("w:val"), "216DB5")
        props.append(color)
        under = OxmlElement("w:u")
        under.set(qn("w:val"), "single")
        props.append(under)
        run.append(props)
        value = OxmlElement("w:t")
        value.text = label
        run.append(value)
        element.append(run)
        paragraph._p.append(element)
        cursor = match.end()
    if cursor < len(text):
        paragraph.add_run(text[cursor:])


def word_document(pages):
    doc = Document()
    section = doc.sections[0]
    section.page_width = Inches(8.2677)
    section.page_height = Inches(11.6929)
    section.top_margin = Inches(0.70)
    section.bottom_margin = Inches(0.65)
    section.left_margin = section.right_margin = Inches(0.72)
    section.header_distance = Inches(0.30)
    section.footer_distance = Inches(0.30)
    for name, size in (
        ("Normal", 10),
        ("Title", 20),
        ("Heading 1", 18),
        ("Heading 2", 11.5),
        ("Caption", 8),
    ):
        sty = doc.styles[name]
        sty.font.name = "Microsoft YaHei"
        sty._element.get_or_add_rPr().rFonts.set(qn("w:eastAsia"), "微软雅黑")
        sty.font.size = Pt(size)
        sty.paragraph_format.space_after = Pt(6)
        sty.paragraph_format.line_spacing = 1.12
    doc.styles["Normal"].font.color.rgb = RGBColor.from_string("283748")
    doc.styles["Heading 1"].font.color.rgb = RGBColor.from_string("173B63")
    doc.styles["Heading 2"].font.color.rgb = RGBColor.from_string("216DB5")
    header = section.header.paragraphs[0]
    header.text = "subeach / 深度学习课程项目                         阶段性研究与实验说明"
    header.style = "Caption"
    foot = section.footer.paragraphs[0]
    foot.alignment = 2
    foot.add_run("实验内容稿，待最终 USTC 模板套版  ")
    fld = OxmlElement("w:fldSimple")
    fld.set(qn("w:instr"), "PAGE")
    foot._p.append(fld)
    for page_number, (title, blocks) in enumerate(pages):
        if page_number:
            doc.add_page_break()
        doc.add_heading(title, 0 if page_number == 0 else 1)
        for kind, value in blocks:
            if kind in ("p", "small", "h"):
                para = doc.add_paragraph(
                    style="Heading 2"
                    if kind == "h"
                    else "Caption"
                    if kind == "small"
                    else "Normal"
                )
                add_docx_text(para, value)
            elif kind == "fig":
                path, caption, width = value
                doc.add_picture(str(path), width=Inches(width))
                doc.add_paragraph(caption, style="Caption")
            elif kind == "table":
                rows, widths = value
                t = doc.add_table(rows=0, cols=len(rows[0]))
                t.alignment = WD_TABLE_ALIGNMENT.CENTER
                t.autofit = False
                if widths:
                    scale = 490 / sum(widths)
                    widths = [w * scale for w in widths]
                    for i, w in enumerate(widths):
                        t.columns[i].width = Pt(w)
                for rownum, row in enumerate(rows):
                    cells = t.add_row().cells
                    for i, text in enumerate(row):
                        if widths:
                            cells[i].width = Pt(widths[i])
                        cells[i].vertical_alignment = WD_CELL_VERTICAL_ALIGNMENT.CENTER
                        para = cells[i].paragraphs[0]
                        para.style = "Caption"
                        para.paragraph_format.space_after = Pt(4)
                        para.paragraph_format.space_before = Pt(4)
                        para.paragraph_format.line_spacing = 1.05
                        add_docx_text(para, str(text))
                        for run in para.runs:
                            run.font.size = Pt(8.5)
                            run.bold = rownum == 0
                        tcpr = cells[i]._tc.get_or_add_tcPr()
                        shd = OxmlElement("w:shd")
                        shd.set(
                            qn("w:fill"),
                            "EAF2FA"
                            if rownum == 0
                            else "F7F9FB"
                            if rownum % 2 == 0
                            else "FFFFFF",
                        )
                        tcpr.append(shd)
                    trpr = t.rows[-1]._tr.get_or_add_trPr()
                    keep = OxmlElement("w:cantSplit")
                    trpr.append(keep)
                    if rownum == 0:
                        repeat = OxmlElement("w:tblHeader")
                        trpr.append(repeat)
                doc.add_paragraph().paragraph_format.space_after = Pt(1)
    doc.core_properties.title = STEM
    doc.core_properties.subject = "真实商品多种子实验与中文FAQ阶段研究"
    doc.core_properties.author = "subeach课程项目"
    path = OUT / f"{STEM}.docx"
    doc.save(path)
    return path


def pdf_document(pages):
    pdfmetrics.registerFont(TTFont("CJK", FONT, subfontIndex=0))
    pdfmetrics.registerFont(TTFont("CJK-Bold", BOLD, subfontIndex=0))
    pdfmetrics.registerFontFamily(
        "CJK", normal="CJK", bold="CJK-Bold", italic="CJK", boldItalic="CJK-Bold"
    )
    styles = {
        "p": ParagraphStyle(
            "body",
            fontName="CJK",
            fontSize=9.6,
            leading=15.6,
            spaceAfter=7,
            textColor=colors.HexColor(TEXT),
            wordWrap="CJK",
        ),
        "small": ParagraphStyle(
            "small",
            fontName="CJK",
            fontSize=8.2,
            leading=12.5,
            spaceAfter=6,
            textColor=colors.HexColor(MUTED),
            wordWrap="CJK",
        ),
        "h": ParagraphStyle(
            "sub",
            fontName="CJK-Bold",
            fontSize=11.6,
            leading=17,
            spaceBefore=5,
            spaceAfter=7,
            textColor=colors.HexColor(BLUE),
            wordWrap="CJK",
        ),
        "title": ParagraphStyle(
            "title",
            fontName="CJK-Bold",
            fontSize=19,
            leading=27,
            spaceAfter=14,
            textColor=colors.HexColor(NAVY),
            wordWrap="CJK",
        ),
        "cell": ParagraphStyle(
            "cell",
            fontName="CJK",
            fontSize=8.4,
            leading=12.8,
            spaceAfter=0,
            textColor=colors.HexColor(TEXT),
            wordWrap="CJK",
        ),
        "head": ParagraphStyle(
            "head",
            fontName="CJK-Bold",
            fontSize=8.5,
            leading=12.8,
            spaceAfter=0,
            textColor=colors.HexColor(NAVY),
            wordWrap="CJK",
        ),
    }
    usable = 490

    def markup(text):
        # Only author-created <a> markup is accepted; data fields are escaped at cell boundaries.
        return str(text).replace("&", "&amp;")

    story = []
    for index, (title, blocks) in enumerate(pages):
        if index:
            story.append(PageBreak())
        story.append(Paragraph(escape(title), styles["title"]))
        for kind, value in blocks:
            if kind in ("p", "small", "h"):
                story.append(Paragraph(markup(value), styles[kind]))
            elif kind == "fig":
                path, caption, width = value
                image = Image.open(path)
                w = min(width * 72, usable)
                height = w * image.height / image.width
                story.extend(
                    [
                        RLImage(str(path), width=w, height=height),
                        Paragraph(escape(caption), styles["small"]),
                    ]
                )
            elif kind == "table":
                rows, widths = value
                widths = widths or [usable / len(rows[0])] * len(rows[0])
                ratio = usable / sum(widths)
                widths = [w * ratio for w in widths]
                cells = [
                    [
                        Paragraph(
                            escape(str(text)),
                            styles["head"] if rownum == 0 else styles["cell"],
                        )
                        for text in row
                    ]
                    for rownum, row in enumerate(rows)
                ]
                t = Table(cells, colWidths=widths, repeatRows=1, hAlign="LEFT")
                t.setStyle(
                    TableStyle(
                        [
                            ("VALIGN", (0, 0), (-1, -1), "TOP"),
                            ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#EAF2FA")),
                            (
                                "ROWBACKGROUNDS",
                                (0, 1),
                                (-1, -1),
                                [colors.white, colors.HexColor("#F7F9FB")],
                            ),
                            (
                                "LINEBELOW",
                                (0, 0),
                                (-1, 0),
                                0.6,
                                colors.HexColor("#B5C9DD"),
                            ),
                            ("LEFTPADDING", (0, 0), (-1, -1), 7),
                            ("RIGHTPADDING", (0, 0), (-1, -1), 7),
                            ("TOPPADDING", (0, 0), (-1, -1), 7),
                            ("BOTTOMPADDING", (0, 0), (-1, -1), 7),
                        ]
                    )
                )
                story.extend([t, Spacer(1, 8)])
    path = OUT / f"{STEM}.pdf"
    pdf = SimpleDocTemplate(
        str(path),
        pagesize=A4,
        rightMargin=52,
        leftMargin=52,
        topMargin=52,
        bottomMargin=43,
        title=STEM,
        author="subeach课程项目",
    )

    def furniture(canvas, doc):
        canvas.saveState()
        canvas.setFont("CJK", 8)
        canvas.setFillColor(colors.HexColor(MUTED))
        canvas.drawString(52, A4[1] - 27, "subeach / 深度学习课程项目")
        canvas.drawRightString(A4[0] - 52, A4[1] - 27, "阶段性研究与实验说明")
        canvas.setStrokeColor(colors.HexColor("#DCE4EC"))
        canvas.line(52, A4[1] - 34, A4[0] - 52, A4[1] - 34)
        canvas.drawString(52, 23, "实验内容稿，待最终 USTC 模板套版")
        canvas.drawRightString(A4[0] - 52, 23, f"{doc.page}")
        canvas.restoreState()

    pdf.build(story, onFirstPage=furniture, onLaterPages=furniture)
    return path
