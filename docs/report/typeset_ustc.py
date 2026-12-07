"""Apply the downloaded USTC project layout to the verified subeach results."""

import argparse
import html
import re
import shutil
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

import build_v3_report as research

ROOT = research.ROOT
GIT = "https://github.com/26OKbe/subeach"
MAIN = "智能机器人习题解答.tex"
QA = ROOT / "experiments/faq-service-zh-v1"
ASSETS = "images/ustc_logo.png"


def literal(text):
    specials = {
        "\\": r"\textbackslash{}",
        "{": r"\{",
        "}": r"\}",
        "#": r"\#",
        "$": r"\$",
        "%": r"\%",
        "&": r"\&",
        "_": r"\_",
        "~": r"\textasciitilde{}",
        "^": r"\textasciicircum{}",
        "−": r"\ensuremath{-}",
        "≈": r"\ensuremath{\approx}",
        "→": r"\ensuremath{\rightarrow}",
        "≥": r"\ensuremath{\geq}",
        "≤": r"\ensuremath{\leq}",
        "×": r"\ensuremath{\times}",
        "±": r"\ensuremath{\pm}",
        "ρ": r"\ensuremath{\rho}",
    }
    pieces = re.split(
        r"([A-Za-z0-9][\w./:@=-]{15,})", html.unescape(str(text)), flags=re.ASCII
    )
    return "".join(
        (r"\nolinkurl{" + s + "}") if i % 2 else "".join(specials.get(c, c) for c in s)
        for i, s in enumerate(pieces)
    )


def paragraph(text):
    text = str(text).replace("<br/>", " ").replace("<br>", " ")
    pos, parts = 0, []
    for m in re.finditer(r'<a href="([^"]+)">([^<]*)</a>', text):
        parts.extend(
            (
                literal(text[pos : m.start()]),
                r"\href{" + m[1].replace("%", r"\%") + "}{" + literal(m[2]) + "}",
            )
        )
        pos = m.end()
    parts.append(literal(text[pos:]))
    return "".join(parts)


def tabular(rows, weights):
    n = len(rows[0])
    weights = weights or [1] * n
    # p columns occupy the full text width after tabular column padding.
    cols = "".join(
        r">{\raggedright\arraybackslash}p{\dimexpr "
        + f"{w / sum(weights):.5f}"
        + r"\linewidth-"
        + f"{2 * n * w / sum(weights):.5f}"
        + r"\tabcolsep\relax}"
        for w in weights
    )
    parts = [
        r"\par\smallskip",
        r"\begingroup\fontsize{9pt}{12pt}\selectfont\setlength{\tabcolsep}{3pt}",
        r"\noindent\begin{tabular}{" + cols + "}",
        r"\toprule",
    ]
    for i, row in enumerate(rows):
        parts.append(" & ".join(paragraph(cell) for cell in row) + r" \\")
        if i == 0:
            parts.append(r"\midrule")
    parts += [r"\bottomrule\end{tabular}\par\endgroup\smallskip"]
    return "\n".join(parts)


def faq_pages():
    guide = (QA / "README.md").read_text(encoding="utf-8")
    chapters = []
    for key, title in (
        ("业务效果", "中文客服场景与业务效果"),
        ("敬辞与客服用语", "敬辞、称谓偏好与客服用语"),
    ):
        section = guide.split(f"## {key}\n", 1)[1].split("## ", 1)[0]
        rows, blocks = [], []
        for line in section.strip().splitlines():
            if line.startswith("|") and "---" not in line:
                rows.append([c.strip() for c in line.strip("|").split("|")])
            elif line and not line.startswith(("|", "![")):
                blocks.append(("p", line.replace(chr(96), "")))
        blocks.insert(0, ("table", (rows, [57, 21.5, 21.5])))
        chapters.append((title, blocks))
    chapters[0][1].insert(
        0,
        (
            "p",
            "AI 根据课程演示政策、业务意图和语体编写82个独立会话、88个计划轮次。公网接口实测前冻结预期动作、政策出处与措辞词表。12组同意图三联问涵盖中性、敬辞和口语，另含退款追问、人工诉求、域外请求与边界样例。每套模型重建独立会话；多轮续答沿用实际返回的选项。",
        ),
    )
    chapters[1][1].append(
        (
            "p",
            "AI 对13个场景的26条实际答复做定性复核。核读显示，用户要求称“您”并询问电子发票时，两系统均给出开票入口，却都没有采用指定称谓。公司抬头填错的场景中，BM25答复联系商家，BGE回复修改收货地址。该回归集覆盖特定风险，未开展独立人工评分。词表命中不衡量真实顾客满意度。",
        )
    )
    chapters.append(
        (
            "中文客服评测图与复现",
            [
                (
                    "fig",
                    (
                        QA / "production-01/benchmark.png",
                        "公网两套系统逐项命中数与样本分母。动作、来源与措辞分别评分。",
                        6.55,
                    ),
                ),
                (
                    "p",
                    "预设用例、分项期望、完整逐轮预测与失败清单均纳入代码仓库。重新发布模型后可以保留本集做回归；若根据这些失败样本修改实现，应另外采集独立样例评估泛化。",
                ),
                (
                    "p",
                    f'<a href="{GIT}/tree/master/experiments/faq-service-zh-v1">评测报告、逐轮结果与复现命令</a>',
                ),
            ],
        )
    )
    return chapters


def layout_from_archive(archive, out):
    with ZipFile(archive) as z:
        original = z.read(MAIN).decode("utf-8-sig")
        logo = out / ASSETS
        logo.parent.mkdir(exist_ok=True, parents=True)
        logo.write_bytes(z.read(ASSETS))
    template = original[
        original.index(r"\documentclass") : original.index(r"\begin{abstract}")
    ]
    template = "\n".join(
        line for line in template.splitlines() if not line.lstrip().startswith("%")
    )
    for command in ("studentname", "studentid", "department"):
        pattern = re.escape(r"\newcommand{" + "\\" + command + "}") + r"\{[^\n]+\}"
        template, count = re.subn(
            pattern,
            lambda _: r"\newcommand{" + "\\" + command + r"}{\underline{\hspace{3cm}}}",
            template,
        )
        if count != 1:
            raise ValueError(f"Unrecognized template field {command}")
    changes = {
        "2026 年 11 月 1 日": "2026 年 12 月 7 日",
        "2026 智能机器人习题解答": "subeach 电商客服问答系统",
        "智能机器人}": "subeach}",
        "习题解答}": "电商客服问答系统}",
        r"坐标变换、运动学与动力学\\[0.4em]路径与轨迹规划": r"检索问答与真实商品排序\\[0.4em]深度学习实验报告",
        "SymPy / NumPy / Matplotlib": "WebFAQ / ESCI / 中文客服场景评测",
    }
    for a, b in changes.items():
        if a not in template:
            raise ValueError(f"Unexpected template revision at {a}")
        template = template.replace(a, b)
    return template


def build(archive, out):
    out.mkdir(parents=True, exist_ok=True)
    layout = layout_from_archive(archive, out)
    video = ROOT / "experiments/checks/subeach-video.json"
    plan = research.read(research.PLAN)
    audits, runs, _ = research.verified_inputs(plan)
    pages = research.content(plan, audits, runs, GIT, video)
    cover = pages[0][1]
    pages[0] = (
        "研究问题、任务与主要发现",
        [b for b in cover if not str(b[1]).startswith("电商FAQ课程项目；研究内容稿")],
    )
    pages[0][1].insert(
        0,
        (
            "p",
            "subeach 根据已发布政策回答电商问题、请求用户补充退款状态，或提示人工渠道。平台还允许在真实商品候选上比较排序模型。本文分别测量中文问答检索、英文商品排序，以及中文业务对话的动作、政策依据和措辞。",
        ),
    )
    pages[0][1].insert(1, ("p", "代码与实验记录：" + f'<a href="{GIT}">{GIT}</a>'))
    pages[13:13] = faq_pages()
    terms = [
        layout,
        r"\begin{abstract}",
        "本实验围绕购物咨询的三个问题展开：能否找到恰当的政策答案、能否排好真实商品、能否在口语与敬辞变化时维持正确答复。"
        "中文 WebFAQ 用于答案检索，英文 ESCI 用于商品相关性排序，另设计中文客服场景评测已部署系统。"
        "商品实验比较五种方法和十一次独立运行。两套部署系统在88个计划轮次分别通过60轮与71轮；明确称谓偏好和情绪承接仍有缺口。",
        r"\end{abstract}",
        r"\begingroup\small\tableofcontents\endgroup",
        r"\clearpage",
    ]
    images = []
    for i, (name, blocks) in enumerate(pages):
        if i:
            terms.append(r"\clearpage")
        terms.append(r"\section{" + literal(re.sub(r"^\d+\s+", "", name)) + "}")
        for k, v in blocks:
            if k in ("p", "small", "h"):
                if "LaTeX模板尚无" in v:
                    continue
                v = v.replace("正式 PDF 仍须按用户提供的实际 LaTeX 模板编译。", "")
                t = paragraph(v)
                terms.append(
                    r"\subsection*{" + t + "}" if k == "h" else t + r"\par\smallskip"
                )
            elif k == "table":
                terms.append(tabular(*v))
            elif k == "fig":
                src, caption, width = v
                image = f"subeach-fig-{len(images) + 1:02d}.png"
                shutil.copyfile(src, out / image)
                images.append(image)
                maxheight = ".32" if sum(b[0] == "fig" for b in blocks) > 1 else ".48"
                terms.extend(
                    [
                        r"\begin{figure}[H]\centering",
                        r"\includegraphics[width="
                        + f"{min(width / 6.65, 1):.3f}"
                        + r"\linewidth,height="
                        + maxheight
                        + r"\textheight,keepaspectratio]{"
                        + image
                        + "}",
                        r"\caption{" + literal(caption) + "}",
                        r"\end{figure}",
                    ]
                )
            else:
                raise ValueError(k)
    terms.append(r"\end{document}")
    (out / MAIN).write_text("\n\n".join(terms) + "\n", encoding="utf-8")
    return [MAIN, *images, ASSETS]


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--template", required=True, type=Path)
    parser.add_argument("--output-dir", required=True, type=Path)
    parser.add_argument("--zip", dest="package", type=Path)
    args = parser.parse_args()
    files = build(args.template, args.output_dir)
    if args.package:
        with ZipFile(args.package, "w", ZIP_DEFLATED) as z:
            for f in files:
                z.write(args.output_dir / f, f)
