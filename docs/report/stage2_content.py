"""New stage report from frozen expanded FAQ and real-product development results.

Keeps the earlier stage report intact. Run after every expected result is complete.
Plots use Matplotlib; Word/PDF share the same content tree and source hashes.
"""

from __future__ import annotations

import hashlib
import json
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
os.environ["MPLCONFIGDIR"] = str(ROOT / "work/cache/matplotlib")
import matplotlib  # noqa: E402

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib import font_manager  # noqa: E402
from matplotlib.patches import FancyBboxPatch  # noqa: E402
import report_layout as layout  # noqa: E402

STEM = "真实商品与扩量训练实验（阶段报告）"
FIG = ROOT / "work/product-report-figures"
OUT = ROOT / "outputs"
FONT = font_manager.FontProperties(fname=layout.FONT)
plt.rcParams.update(
    {
        "font.family": FONT.get_name(),
        "font.size": 10,
        "axes.unicode_minus": False,
        "axes.spines.top": False,
        "axes.spines.right": False,
        "savefig.facecolor": "white",
    }
)
p, h, table, fig, link = layout.p, layout.h, layout.table, layout.fig, layout.link
METHODS = [
    ("bm25", "BM25"),
    ("scratch", "Scratch"),
    ("frozen", "BGE 冻结"),
    ("finetune", "BGE 难 I 微调"),
    ("random-neg", "BGE 随机 I"),
]
COLORS = ["#57718C", "#C48A35", "#598EBF", "#269175"]


def read(path: Path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def sha(path: Path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def rows(path: Path):
    with path.open(encoding="utf-8-sig") as stream:
        return [json.loads(line) for line in stream if line.strip()]


def collect():
    runs = {"faq": {}, "product": {}}
    paths = [ROOT / "experiments/stage2/bm25-char-webfaq-expanded/result.json"]
    for cfgpath in sorted((ROOT / "configs").glob("*.json")):
        cfg = read(cfgpath)
        dataset = cfg.get("dataset") or ""
        if (
            dataset.endswith(("webfaq-expanded-v1", "esci-us-products-v1"))
            and cfg.get("seed") == 42
        ):
            if not any(key in cfg.get("run_id", "") for key, _ in METHODS):
                continue
            paths.append(ROOT / cfg["output_dir"] / "result.json")
    missing = [str(path.relative_to(ROOT)) for path in paths if not path.exists()]
    if missing:
        raise RuntimeError("Awaiting actual completed results: " + ", ".join(missing))
    for path in paths:
        run = read(path)
        category = "product" if "esci" in run["run_id"] else "faq"
        key = next(key for key, _ in METHODS if key in run["run_id"])
        if key in runs[category]:
            raise RuntimeError(
                "Do not silently collapse multiple runs into one method row"
            )
        cfgpath = path.parent / "config.json"
        runs[category][key] = {
            "result": run,
            "path": path,
            "config": read(cfgpath) if cfgpath.exists() else {},
        }
    if any(
        not {"bm25", "scratch", "frozen", "finetune"} <= set(items)
        for items in runs.values()
    ):
        raise RuntimeError("Four shared-protocol methods required for each dataset")
    return runs


def methods_for(runs):
    return [
        (key, label if key != "finetune" or "random-neg" in runs else "BGE 微调")
        for key, label in METHODS
        if key in runs
    ]


def fmt(value, digits=4):
    return "—" if value is None else f"{value:.{digits}f}"


def selected_epoch(run):
    if "selected_epoch" in run:
        return run["selected_epoch"]
    return max(
        (row["epoch"] for row in run.get("history", []) if row.get("selected")),
        default=0,
    )


def score_table(runs, product=False):
    headers = [
        "方法",
        "参数(M)",
        "选中 epoch",
        "Exact Hit@1" if product else "Hit@1",
        "nDCG@10" if product else "MRR@10",
        "Exact MRR@10" if product else "nDCG@10",
    ]
    data = [headers]
    for key, label in methods_for(runs):
        run = runs[key]["result"]
        metrics = run["selected_validation"]
        data.append(
            [
                label,
                fmt(run.get("parameters", 0) / 1e6, 2)
                if run.get("parameters")
                else "无神经权重",
                "不适用" if key == "bm25" else str(selected_epoch(run)),
                fmt(metrics["exact_hit@1" if product else "recall@1"]),
                fmt(metrics["ndcg@10" if product else "mrr@10"]),
                fmt(metrics["exact_mrr@10" if product else "ndcg@10"]),
            ]
        )
    return data


def bar_chart(runs, product):
    figure, ax = plt.subplots(figsize=(9, 3.7), layout="constrained")
    metric_keys = ("exact_hit@1", "ndcg@10") if product else ("recall@1", "mrr@10")
    for offset, (metric, legend) in enumerate(
        zip(
            metric_keys,
            ("Exact Hit@1", "graded nDCG@10") if product else ("Hit@1", "MRR@10"),
        )
    ):
        values = [
            runs[key]["result"]["selected_validation"][metric]
            for key, _ in methods_for(runs)
        ]
        bars = ax.bar(
            [i + (offset - 0.5) * 0.34 for i in range(len(values))],
            values,
            width=0.32,
            label=legend,
            color="#216DB5" if offset == 0 else "#269175",
        )
        ax.bar_label(bars, fmt="%.3f", padding=3, fontsize=8)
    ax.set_xticks(range(len(runs)), [label for _, label in methods_for(runs)])
    ax.set_ylim(0, 1.04)
    ax.set_ylabel("开发集指标（0–1）")
    ax.grid(axis="y", alpha=0.18)
    ax.set_axisbelow(True)
    ax.legend(loc="upper right", frameon=False)
    path = FIG / ("product-benchmark.png" if product else "faq-expanded-benchmark.png")
    figure.savefig(path, dpi=180)
    plt.close(figure)
    return path


def learning_chart(runs):
    figure, axes = plt.subplots(1, 2, figsize=(10, 3.4), layout="constrained")
    for ax, (category, metric, title) in zip(
        axes,
        [
            ("faq", "mrr@10", "WebFAQ：MRR@10"),
            ("product", "ndcg@10", "ESCI：graded nDCG@10"),
        ],
    ):
        for key, color in (
            ("scratch", "#C48A35"),
            ("finetune", "#269175"),
            ("random-neg", "#7856A4"),
        ):
            if key not in runs[category]:
                continue
            run = runs[category][key]["result"]
            points = [(0, run["initial_validation"][metric])] + [
                (row["epoch"], row["validation"][metric])
                for row in run.get("history", [])
            ]
            ax.plot(
                [x for x, _ in points],
                [y for _, y in points],
                "o-",
                color=color,
                label="Scratch"
                if key == "scratch"
                else "BGE 随机 I"
                if key == "random-neg"
                else "BGE 微调",
            )
        ax.set_title(title)
        ax.set_xlabel("epoch；0 为训练前")
        ax.set_ylabel("开发集指标")
        ax.grid(alpha=0.2)
        ax.legend(frameon=False)
    path = FIG / "development-learning-curves.png"
    figure.savefig(path, dpi=180)
    plt.close(figure)
    return path


def distribution_chart(audit):
    figure, axes = plt.subplots(1, 2, figsize=(9, 3.4), layout="constrained")
    for ax, split, title in zip(
        axes, ("train", "validation"), ("训练标签", "开发标签")
    ):
        counts = audit["split_stats"][split]["label_counts"]
        bars = ax.bar(
            list("ESCI"),
            [counts[label] for label in "ESCI"],
            color=["#269175", "#598EBF", "#C48A35", "#9DA8B4"],
        )
        ax.bar_label(bars, padding=3, fontsize=8)
        ax.set_title(title)
        ax.set_ylabel("已标注 query-product 对")
        ax.margins(y=0.16)
    path = FIG / "esci-label-distribution.png"
    figure.savefig(path, dpi=180)
    plt.close(figure)
    return path


def architecture_chart():
    figure, ax = plt.subplots(figsize=(10, 4.1))
    ax.set_xlim(0, 10)
    ax.set_ylim(0, 4)
    ax.axis("off")
    boxes = [
        (0.1, 2.8, 1.8, 0.8, "英文搜索词 q\nquery 指令仅 BGE"),
        (0.1, 1.4, 1.8, 0.8, "真实商品 d\n标题/属性/描述"),
        (
            2.6,
            1.35,
            3.65,
            2.25,
            "共享编码骨干\nScratch：随机 6 层 Llama-style\n训练专用 ByteLevel-BPE 8000 词\nRoPE / RMSNorm / SwiGLU / GQA\n或：BGE-small-en 12 层 / 384维\nCLS（BGE）或末有效 token（Scratch）\nL2 归一化",
        ),
        (
            7.05,
            1.85,
            2.75,
            1.15,
            "点积相似度\n只重排当前查询的已标注候选\n不等同生成答案",
        ),
        (
            2.6,
            0.1,
            7.2,
            0.8,
            "训练：采样 E 正例 / 已标注 I 负例；S/C/未知项不充当 I\n评测：完整 E/S/C/I 候选；线性 gain 1 / .1 / .01 / 0",
        ),
    ]
    for x, y, w, height, text in boxes:
        ax.add_patch(
            FancyBboxPatch(
                (x, y),
                w,
                height,
                boxstyle="round,pad=.02",
                facecolor="#F0F6FC",
                edgecolor="#A9BED2",
            )
        )
        ax.text(x + w / 2, y + height / 2, text, ha="center", va="center", fontsize=9)
    for start, end in (
        ((1.93, 3.2), (2.57, 3.2)),
        ((1.93, 1.8), (2.57, 1.8)),
        ((6.28, 2.45), (7.02, 2.45)),
        ((8.4, 1.82), (8.4, 0.93)),
    ):
        ax.annotate(
            "",
            xy=end,
            xytext=start,
            arrowprops={"arrowstyle": "->", "color": "#216DB5", "lw": 1.6},
        )
    figure.tight_layout()
    path = FIG / "product-training-architecture.png"
    figure.savefig(path, dpi=180)
    plt.close(figure)
    return path


def confidence_chart(comparisons):
    figure, ax = plt.subplots(figsize=(9, 2.7), layout="constrained")
    for index, item in enumerate(comparisons):
        mean = item["mean_difference"]
        low, high = item["paired_query_percentile_95_ci"]
        ax.errorbar(
            mean,
            index,
            xerr=[[mean - low], [high - mean]],
            fmt="o",
            capsize=6,
            color="#216DB5",
            markersize=7,
        )
        ax.annotate(
            f"{mean:+.4f} [{low:+.5f}, {high:+.5f}]",
            (mean, index),
            xytext=(0, 15),
            textcoords="offset points",
            ha="center",
            fontsize=9,
        )
    ax.axvline(0, color="#8B99A8", linestyle="--", linewidth=1)
    ax.set_yticks(range(len(comparisons)), ["难 I FT − 冻结", "难 I FT − 随机 I FT"])
    ax.set_xlabel("本地 holdout nDCG@10 差值及 paired-query bootstrap 95% CI")
    ax.set_ylim(-0.55, len(comparisons) - 0.45)
    ax.grid(axis="x", alpha=0.18)
    path = FIG / "holdout-paired-confidence-intervals.png"
    figure.savefig(path, dpi=180)
    plt.close(figure)
    return path


def error_rows(runs):
    dataset = ROOT / "data/processed/esci-us-products-v1"
    dev = {
        row["id"]: row
        for row in rows(dataset / "queries.jsonl")
        if row["split"] == "validation"
    }
    product = {row["id"]: row for row in rows(dataset / "corpus.jsonl")}
    bm = {
        row["query_id"]: row
        for row in read(runs["bm25"]["path"].parent / "predictions.json")
    }
    ft = {
        row["query_id"]: row
        for row in read(runs["finetune"]["path"].parent / "predictions.json")
    }
    selections = {}
    for qid in sorted(dev):
        bdoc, fdoc = (
            bm[qid]["top_results"][0]["document_id"],
            ft[qid]["top_results"][0]["document_id"],
        )
        blabel, flabel = (
            bm[qid]["relevance_labels"][bdoc],
            ft[qid]["relevance_labels"][fdoc],
        )
        kind = (
            "微调命中、BM25 未命中 E"
            if blabel != "E" and flabel == "E"
            else "BM25 命中、微调未命中 E"
            if blabel == "E" and flabel != "E"
            else "两者首条都不是 E"
            if blabel != "E" and flabel != "E"
            else None
        )
        if kind and kind not in selections:
            selections[kind] = [
                kind,
                dev[qid]["query"][:75],
                f"BM25={blabel}；FT={flabel}",
                product[fdoc]["title"][:110],
            ]
        if len(selections) == 3:
            break
    return [["开发集现象", "真实查询", "发布标签", "FT 首条商品标题"]] + list(
        selections.values()
    )


def content(runs, include_holdout=True):
    faq = read(ROOT / "data/processed/webfaq-expanded-v1/manifest.json")
    esci = read(ROOT / "data/processed/esci-us-products-v1/manifest.json")
    audit = read(ROOT / "docs/report/evidence/esci-data-audit.json")
    bge = read(ROOT / "docs/report/evidence/bge-english-audit.json")
    heldout = (
        read(ROOT / "work/review/product-holdout-audit.json")
        if include_holdout
        else {"runs": [], "comparisons": []}
    )
    test_by_id = {item["run_id"]: item["metrics"] for item in heldout["runs"]}
    ci_notes = []
    for comparison in heldout["comparisons"]:
        contrast = (
            "难 I FT 对冻结"
            if "frozen" in comparison["baseline"]
            else "难 I FT 对随机 I FT"
        )
        low, high = comparison["paired_query_percentile_95_ci"]
        conclusion = (
            "区间跨 0，当前样本不能确认正向差异"
            if low <= 0 <= high
            else "区间整体为正，当前查询样本支持正向差异"
            if low > 0
            else "区间整体为负，当前查询样本支持负向差异"
        )
        ci_notes.append(
            f"{contrast}：差值 {comparison['mean_difference']:+.4f}，95% CI [{low:+.5f}, {high:+.5f}]；{conclusion}。"
        )
    faq_frozen = runs["faq"]["frozen"]["result"]["selected_validation"]["mrr@10"]
    faq_ft = runs["faq"]["finetune"]["result"]["selected_validation"]["mrr@10"]
    product_frozen = runs["product"]["frozen"]["result"]["selected_validation"][
        "ndcg@10"
    ]
    product_ft = runs["product"]["finetune"]["result"]["selected_validation"]["ndcg@10"]
    product_scratch = runs["product"]["scratch"]["result"]
    timestamp = datetime.now(timezone(timedelta(hours=8))).strftime(
        "%Y-%m-%d %H:%M UTC+8"
    )
    actual_hw = runs["faq"]["finetune"]["result"].get("hardware", {})
    seal_note = (
        "本地 256 条 holdout 已按固定实验设置评估，结果单独成章；未用于训练、epoch选择或事后改参。它不是ESCI官方测试集。"
        if include_holdout
        else "本地256条holdout尚未评估。本轮先补42/43/44多种子，并通过限时训练分区资源探针确定教师是否纳入；当前不提前填测试成绩。它来自官方train的独立分区，不是ESCI官方test。"
    )
    test_table = [
        [
            "模型",
            "nDCG@10",
            "完整 nDCG",
            "Exact Hit@1",
            "Exact Recall@5",
            "Exact MRR@10",
        ]
    ]
    for key, label in methods_for(runs["product"]) if include_holdout else []:
        metrics = test_by_id[runs["product"][key]["result"]["run_id"]]
        test_table.append(
            [
                label,
                fmt(metrics["ndcg@10"]),
                fmt(metrics["ndcg_full"]),
                fmt(metrics["exact_hit@1"]),
                fmt(metrics["exact_recall@5"]),
                fmt(metrics["exact_mrr@10"]),
            ]
        )
    settings = [["任务 / 模型", "batch / 长度", "lr / epoch", "实际选中", "参数(M)"]]
    for category in ("faq", "product"):
        for key, label in [
            (key, label) for key, label in methods_for(runs[category]) if key != "bm25"
        ]:
            item = runs[category][key]
            cfg, run = item["config"], item["result"]
            settings.append(
                [
                    ("FAQ " if category == "faq" else "商品 ") + label,
                    f"{cfg.get('batch_size')} / {cfg.get('max_length')}",
                    f"{cfg.get('learning_rate')} / {cfg.get('epochs')}",
                    str(selected_epoch(run)),
                    fmt(run.get("parameters", 0) / 1e6, 2),
                ]
            )
    resource_notes = []
    for key, label in methods_for(runs["product"]):
        if key in {"scratch", "finetune", "random-neg"}:
            result = runs["product"][key]["result"]
            resource_notes.append(
                f"{label} {result['elapsed_seconds'] / 60:.1f}分钟 / {result['peak_gpu_allocated_mib']:.0f}MiB"
            )
    pages = [
        (
            "真实商品与扩量训练实验",
            [
                p("电商 FAQ / 商品检索问答课程项目 · 第二阶段研究报告"),
                p("生成时间：" + timestamp, True),
                h("本轮完成内容"),
                p(
                    "引入 Amazon ESCI 的真实商品快照与人工相关性标注，完成查询隔离的数据处理、训练/开发划分和独立审计；同步扩充中文 WebFAQ 训练，使用 BM25、随机初始化现代小模型、冻结 BGE 和 BGE 微调进行同协议对比。"
                ),
                table(
                    [
                        ["实验", "训练", "开发", "候选/商品", "评测含义"],
                        ["中文通用 FAQ", "8192", "512", "12000 答案", "全库检索"],
                        [
                            "英文真实商品",
                            "4096",
                            "256",
                            f"{audit['corpus_documents']} 商品快照",
                            "各 query 已标注候选重排",
                        ],
                    ],
                    [100, 55, 55, 130, 130],
                ),
                h("成绩边界"),
                p(
                    "全部表格和曲线读取实际 result/predictions 文件。两套任务、语言和候选协议不同，分别列榜。"
                    + (
                        "开发验证与保留测试分别报告。"
                        if include_holdout
                        else "本稿只汇报seed42的9个已完成开发对照；多种子与教师部分仍属后续研究，不能将其写成成果。"
                    )
                    + seal_note
                ),
                p(
                    f"中文 BGE 微调开发 MRR@10：{faq_frozen:.4f} → {faq_ft:.4f}；英文商品 BGE 微调开发 nDCG@10：{product_frozen:.4f} → {product_ft:.4f}。这些是单种子开发结果，不能直接宣称最终测试提升。"
                ),
                p(
                    "本文保留失败与未提升结果。本轮文档是新增阶段稿，不覆盖旧报告；用户指定 USTC 在线 LaTeX 模板尚未取得可读取内容，不能冒称已按其套版。",
                    True,
                ),
            ],
        ),
        (
            "1 数据来源、许可与目标",
            [
                table(
                    [
                        ["来源", "真实内容", "许可/版本", "项目使用"],
                        [
                            "WebFAQ",
                            "网站发布的 FAQ 问答；不是订单客服日志",
                            "CC-BY-4.0 集合；保留原站条款",
                            "只用官方 train 的新分量",
                        ],
                        [
                            "Amazon ESCI",
                            "真实搜索词、商品标题/品牌/颜色/描述、人工 E/S/C/I",
                            "Apache-2.0；保留 LICENSE/NOTICE",
                            "US English / small_version / train",
                        ],
                        [
                            "C-MTEB EcomRetrieval",
                            "中文电商检索外部基准候选",
                            "上游数据许可尚待充分核实",
                            "本轮不混入训练或冒用 test",
                        ],
                    ],
                    [85, 160, 120, 115],
                ),
                p(
                    "ESCI 是商品搜索相关性监督，不是可直接背诵的售后答案。缺失价格、库存、退换货政策时，系统应明确缺少信息；不得从商品描述推断商家政策。"
                ),
                fig(
                    distribution_chart(audit),
                    "人工发布标签分布。E=Exact，S=Substitute，C=Complement，I=Irrelevant。",
                ),
                p("ESCI revision：" + esci["revision"], True),
                p("WebFAQ revision：" + faq["revision"], True),
                p(
                    link("ESCI 官方数据", "https://github.com/amazon-science/esci-data")
                    + "；"
                    + link(
                        "WebFAQ 数据卡",
                        "https://huggingface.co/datasets/PaDaS-Lab/webfaq-retrieval",
                    ),
                    True,
                ),
            ],
        ),
        (
            "2 预处理、分区与独立审计",
            [
                h("中文扩量集"),
                p(
                    "标准化问题/答案构成重复连通分量；独立重建官方 train 关系后确认，与旧 3000 候选 probe 分量交集为 0。每分量选一个代表；新集 8192 train、512 dev、12000 candidate。输入/输出哈希全部核验，未读取官方 test。"
                ),
                h("真实商品集"),
                p(
                    "HTML 清洗与空白规范化，保留数字、型号和属性。按标准化 query 分组，train/dev/local holdout 三者组交集为 0。商品允许跨分区：train/dev 共享 527 个商品、557 个标准化标题，因此称 warm-product 新查询评估；不是未见商品冷启动。"
                ),
                p(
                    f"先选择dev与holdout，再从剩余同时含E/I的查询取4096条训练；dev/holdout不按E/I训练条件筛选。抽样预留池中{esci['counts']['train_without_e_and_i_filtered_in_reserve']}组因缺E或I不进入训练池，{esci['counts']['identical_input_conflict_groups']}组因相同商品输入却冲突标注被排除；这影响样本分布，不能称全量随机ESCI评测。"
                ),
                table(
                    [
                        ["核验项目", "train", "dev"],
                        ["query 数", "4096", "256"],
                        [
                            "候选 min / mean / max",
                            "8 / 22.3208 / 109",
                            "8 / 19.5664 / 48",
                        ],
                        ["多 Exact 查询", "3765", "236"],
                        ["候选超过 40 的查询", "142", "6"],
                        ["与发布候选/标签不一致", "0", "0"],
                    ],
                    [220, 135, 135],
                ),
                p(
                    "实际发布文件中存在超过 40 个候选的原 query；dev 中 6 条超 40 都没有合并多个 query_id。因此保留完整候选，不能强截 40，也不能把论文概述当作本文件硬上限。"
                ),
                p(
                    "目录共 478 组相同标准化标题、1072 条商品；它们不一定是完全相同规格。缺品牌 4989、颜色 30831、描述 45390 条，界面和报告均不补造属性。"
                ),
                p(
                    seal_note
                    + " 独立审计只核验其哈希和 ID/group 元数据，没有向训练提供测试标签。",
                    True,
                ),
            ],
        ),
        (
            "3 网络结构与现代小模型路线",
            [
                fig(
                    architecture_chart(),
                    "商品检索训练示意。双路共享编码器，输出检索向量，不直接生成语言。",
                ),
                p(
                    "从零训练：6 层、hidden512、FFN1408、8 个 query heads / 2 个 KV heads，采用 RoPE、RMSNorm、SwiGLU、GQA；所有权重随机初始化。商品模型使用 train-only ByteLevel-BPE8000，实际21,010,944参数；中文FAQ保留训练字符词表。它沿用现代 LLM 的结构与分词路线，但目标是轻量检索，不是从零预训练通用聊天大模型。"
                ),
                p(
                    f"英语 BGE：12层、hidden384、FF1536、12heads，{bge['parameter_count']:,}参数；BertTokenizerFast、CLS101池化、L2归一化，query侧加官方英文指令。中文 BGE 则为4层、hidden512、FF2048、8heads，共23,953,920参数，两者不可混写。冻结/微调输入合同一致，英语CPU探针15项通过。"
                ),
                p(
                    "BM25 是无神经训练的词面基线，保留它可以区分词面重合与语义表示的收益。不同结构/词表的 scratch 与 BGE 差值是路线对比，不能全部归因于预训练；单独研究预训练作用需要同结构随机初始化对照。"
                ),
            ],
        ),
        (
            "4 实验设置与公平性",
            [
                p(
                    "硬件："
                    + "; ".join(
                        f"{key}={actual_hw[key]}"
                        for key in ("device", "torch", "cuda_version", "python")
                        if key in actual_hw
                    )
                ),
                table(settings, [140, 85, 105, 70, 70]),
                p(
                    "本轮 seed=42。各模型共享对应任务的 query、候选 ID、标签与字段；frozen 与 FT 的 BGE revision 相同。最大序列长度均为 192，但训练BPE与BGE WordPiece 的切词不同，不能宣称读取完全相同的字符范围。Torch 的 memory-efficient attention 有非确定性警告，固定 seed 不代表逐位可复现。"
                ),
                p(
                    "WebFAQ scratch 的 train-only 词表为5050字符；正例答案截断率train10.85%、dev12.70%。开发候选去重后4993个商品，BPE截断59.64%、BGE截断54.24%，查询均不截断。BM25使用全文，输入预算不同；长描述尾部规格可能丢失，这一限制保留在结论中。"
                ),
                p(
                    "训练更新数和 epoch 预算不同，未声称严格等计算量。WebFAQ 以 dev MRR@10 选 epoch；商品以 dev 线性 gain nDCG@10 选 epoch，包含 epoch0，退化时允许选择原始起点。"
                ),
                p(
                    "商品训练与开发评测耗时 / 峰值已分配显存："
                    + "；".join(resource_notes)
                    + "。计时不含数据下载与BPE构建，不代表在线单请求延迟。",
                    True,
                ),
            ],
        ),
        (
            "5 中文 FAQ 扩量结果",
            [
                fig(
                    bar_chart(runs["faq"], False),
                    "512 开发问题、同一 12000 条 answer-only 候选；所有方法保存逐查询预测。",
                ),
                table(score_table(runs["faq"]), [100, 70, 65, 75, 80, 80]),
                p(
                    f"同一新数据集内，BGE 微调相对冻结 MRR@10 改变 {faq_ft - faq_frozen:+.4f}。Scratch 从随机起点训练后有进步，但必须同时参考 BM25 和 BGE，不能仅用训练 loss 下降证明泛化。"
                ),
                p(
                    "旧 probe 的查询/候选与本轮不同，所以不能把两个数据集的分数差直接解释为扩量带来的因果提升。新训练的收益应以同集 epoch0→训练后以及固定对照说明。"
                ),
            ],
        ),
        (
            "6 真实商品排序结果",
            [
                fig(
                    bar_chart(runs["product"], True),
                    "256 开发 query，各自完整发布候选。E/S/C/I gain=1/.1/.01/0，线性 DCG。",
                ),
                table(score_table(runs["product"], True), [100, 70, 65, 75, 80, 80]),
                p(
                    "Exact Hit@1 是首条是否属于任意 E；Exact Recall@1 的分母是此 query 全部 E，多正例时两者不同。nDCG 按查询宏平均，理想排序从完整候选标签计算；不对 gain 再做 2^gain−1。"
                ),
                p(
                    f"同一英文编码器微调相对冻结 nDCG@10 改变 {product_ft - product_frozen:+.4f}。若训练后未超过 epoch0，必须如实说明选中的是预训练起点。该表是本地开发子集，不能与官方完整测试榜单直接比较。"
                ),
                p(
                    f"商品Scratch的nDCG@10从随机初始化{product_scratch['initial_validation']['ndcg@10']:.4f}到训练后{product_scratch['selected_validation']['ndcg@10']:.4f}，改变{product_scratch['selected_validation']['ndcg@10'] - product_scratch['initial_validation']['ndcg@10']:+.4f}；结合BM25和BGE差距分析，不能仅凭现代结构或loss下降宣称已获得强语义能力。"
                ),
            ],
        ),
        (
            "7 本地独立保留测试",
            [
                p(seal_note),
                table(test_table, [100, 75, 75, 80, 85, 80]),
                fig(
                    confidence_chart(heldout["comparisons"]),
                    "5000 次成对 query bootstrap，seed20261207；点为实际均值差，线段为 percentile 95% CI。",
                )
                if include_holdout
                else p("尚无测试指标，不绘制测试图。"),
                p(" ".join(ci_notes)),
                p(
                    "主指标预先固定为线性 gain nDCG@10。所有五个方法都报告，没有按测试结果删模型；相同 query/候选/标签的完整排名由独立脚本重算，与保存指标一致。"
                ),
                p(
                    "区间包含 0 时，该批查询对正差值的证据不足。区间只估计查询采样不确定性；训练 seed 仅 42，不能代替多种子稳定性。两个预定对比是难 I FT−frozen、难 I FT−随机 I FT，未用测试选择新的超参数。"
                ),
            ],
        ),
        (
            "8 优化过程与可解释的失败",
            [
                fig(
                    learning_chart(runs),
                    "所有 epoch 与初始化点都保留，曲线读取 history；不删除下降轮次。",
                ),
                p(
                    "商品训练只从当前查询已标注 E/I 中采样，最多 4E+4I；E 多正例进入分子，I 进入对比分母，S/C/未知跨查询项屏蔽。词面难负例是在已标注 I 内选择，不能把未知商品自动当作 I。截断后 E/I 输入相同的冲突负例先排除。"
                ),
                p(
                    "这个损失针对 E-vs-I，尚未直接学习 S/C 的完整等级次序。另设 BGE 随机已标注 I 对照，与词面难 I 使用相同模型、种子和训练预算；表格展示实际结果，不能预设难负例一定更好。后续等级排序与教师蒸馏应单独实验。"
                ),
                p(
                    "商品Scratch训练前发现原字符预算会截断88.34%的dev商品，遂改train-only BPE8000；v2测试前计划保留v1哈希与修订原因，未按holdout结果改模型。随机I使用独立随机数流，保持与难I对照的E正例采样序列一致。"
                ),
                p(
                    "本稿只有一个训练种子，dev承担选epoch；新增42/43/44多种子用于稳定性分析，独立中文客服测试仍需另建。报告每seed、均值与样本标准差，不选最高seed；query bootstrap只刻画查询抽样，不能当训练seed置信区间。"
                ),
            ],
        ),
        (
            "9 真实错误案例与目标效果",
            [
                table(error_rows(runs["product"]), [110, 105, 70, 205]),
                p(
                    "以上从已保存开发预测按 query ID 稳定选取不同现象的首个案例，标签完全取自发布数据。它们用于展示互补与失败，不作为总体性能的替代；若某类现象不存在，不制造案例。"
                ),
                h("应达到的功能效果"),
                p(
                    "给定明确商品需求，返回更满足属性条件的商品并显示真实来源；对未知规格、价格、库存、售后条件不补造。模型切换展示真实差异。商品搜索指标只评价排序，客服回答、缺条件澄清和拒答仍需独立审核问题集。"
                ),
                p(
                    "网页演示索引从训练查询的候选商品中按固定种子均匀抽取的500条商品，接受自由输入；离线benchmark只重排每个查询的已标注完整候选表。两者候选和问题不同，表中成绩不能解释成网页任意输入的正确率。"
                ),
                h("后续研究重点"),
                p(
                    "保留品牌/尺寸/兼容性/否定词等关键条件，比较已标注随机 I 与难 I；在训练候选上使用教师重排生成软排序，再蒸馏到学生。所有选择依赖 dev，最终 holdout 只在方法与检查点冻结后一次评估。"
                ),
            ],
        ),
        (
            "10 原评分标准对应证据",
            [
                table(
                    [
                        ["评分项", "本轮可提交证据", "仍需补齐"],
                        [
                            "选题",
                            "真实商品搜索 + FAQ 双任务，边界明确",
                            "最终业务范围与正式模板",
                        ],
                        [
                            "数据集与预处理",
                            "官方版本/许可、哈希、组隔离、完整候选审计",
                            "中文领域审核集与语义近重复复核",
                        ],
                        [
                            "模型选择与实现",
                            "随机现代结构、BGE 冻结/FT、BM25",
                            "同结构预训练控制对照",
                        ],
                        [
                            "优化过程",
                            "真实每轮 loss/dev 曲线，随机 I / 难 I 消融",
                            "等级目标和教师蒸馏",
                        ],
                        [
                            "对比与量化",
                            "独立榜单、本地holdout与paired CI，预测可重算",
                            "多训练种子/独立中文客服测试",
                        ],
                        [
                            "视频 demo",
                            "真实数据、模型切换和 benchmark 可供录屏",
                            "10秒–2分钟最终实录及部署验收",
                        ],
                        [
                            "创新点",
                            "多正例保护、已标注 I 难负例、轻量领域适配流程",
                            "蒸馏/校准未完成，不提前宣称原创有效",
                        ],
                    ],
                    [85, 230, 175],
                ),
                p(
                    "当前训练目标是可追溯商品相关性与 FAQ 检索。RoPE、RMSNorm、GQA、BGE 等已有方法不作为原创算法申报；创新论证需以实际实现、对比和消融支撑。"
                ),
                p(
                    "远程 Git 仓库尚未创建，最终报告需补真实 Git URL。本报告不编造仓库、部署地址或最终视频完成状态。",
                    True,
                ),
            ],
        ),
        (
            "11 复现、来源与测试使用记录",
            [
                p(
                    "代码、数据、缓存、模型与训练均在 E 盘工程。复现入口：data/sources/prepare_webfaq_expanded.py；data/sources/prepare_esci_products.py；ml/faq_ml/train_retrieval.py；ml/faq_ml/product_ranking.py。各次运行参数来自 configs，权重/预测/result 位于 artifacts 或 experiments/stage2。"
                ),
                p(
                    "独立审计：docs/report/中的audit_expanded.py、audit_esci.py、audit_bge_english.py、audit_product_bpe.py及audit_product_results.py。报告与网页应读取同一批冻结结果；本稿附provenance JSON记录来源与交付物SHA256。"
                ),
                p(
                    seal_note
                    + " 解封前固定数据哈希、方法清单、所有配置、checkpoint 哈希、输入模板、指标脚本和种子。测试错误不能再用于当前最终模型选择。"
                ),
                h("可参考研究"),
                p(
                    link(
                        "Shopping Queries Dataset / ESCI（2022）",
                        "https://arxiv.org/abs/2206.06588",
                    )
                    + "：真实商品多等级相关性与候选排序任务。"
                ),
                p(
                    link(
                        "BGE 英语模型官方卡",
                        "https://huggingface.co/BAAI/bge-small-en-v1.5",
                    )
                    + "：模型语言、指令、CLS 与归一化使用。"
                ),
                p(
                    link("Qwen3 Embedding（2025）", "https://arxiv.org/abs/2506.05176")
                    + "：现代基础模型用于编码与重排的参考路线；本稿未纳入Qwen教师训练成绩，也未复现其预训练规模。"
                ),
                p(
                    link(
                        "The Llama 3 Herd of Models（2024）",
                        "https://arxiv.org/abs/2407.21783",
                    )
                    + "：现代decoder结构与训练体系参考；本项目缩小骨干并改为相关性训练。"
                ),
                p(
                    link(
                        "RocketQA（NAACL 2021）",
                        "https://aclanthology.org/2021.naacl-main.466/",
                    )
                    + "：难负例、未标注正例与双编码器训练问题的研究依据；本项目只使用已标注I，未完整复现其方法。"
                ),
                p(
                    link(
                        "Multi-CPR（SIGIR 2022）",
                        "https://github.com/Alibaba-NLP/Multi-CPR",
                    )
                    + "：中文电商检索外部数据路线，许可与测试隔离需进一步核验。"
                ),
                p(
                    link(
                        "C-MTEB 官方任务",
                        "https://github.com/FlagOpen/FlagEmbedding/tree/master/research/C_MTEB",
                    )
                    + "：EcomRetrieval 为外部中文检索候选，不能把 test 当 train。"
                ),
                p(
                    "论文给出的分数、架构和后续方法只用于设计参考，不是本项目已完成效果。正式 PDF 仍须按用户提供的实际 LaTeX 模板编译。",
                    True,
                ),
            ],
        ),
    ]
    if not include_holdout:
        pages = [page for page in pages if page[0] != "7 本地独立保留测试"]
        revised = []
        for title, blocks in pages:
            leading = title.split(" ", 1)
            if leading[0].isdigit() and int(leading[0]) > 7:
                title = str(int(leading[0]) - 1) + " " + leading[1]
            if "原评分标准" in title:
                blocks = [
                    table(
                        [
                            ["评分项", "当前证据", "下一步"],
                            [
                                "选题与数据",
                                "真实ESCI与WebFAQ来源/许可/分区/哈希审计",
                                "中文政策独立数据",
                            ],
                            [
                                "模型实现",
                                "BM25、随机现代BPE小模型、BGE冻结/微调",
                                "教师探针后确定蒸馏范围",
                            ],
                            [
                                "优化与对比",
                                "9个单种子dev对照、随机I/难I消融、真实曲线",
                                "三seed稳定性与本地holdout",
                            ],
                            [
                                "视频与平台",
                                "真实商品、模型切换、实际benchmark可录屏",
                                "最终10秒–2分钟实录与公网验收",
                            ],
                            [
                                "创新点",
                                "多E保护、已标注I训练、轻量领域适配",
                                "不把未做的蒸馏/校准或未显著收益当成果",
                            ],
                        ],
                        [100, 220, 170],
                    ),
                    p(
                        "随机I开发nDCG高于词面难I；目前不宣称难I更优。现代结构属于已有技术，本项目应用改进的收益仍需消融和多种子检验。"
                    ),
                    p(
                        "远程Git URL与用户实际USTC模板仍需补齐，本稿不是最终课程提交稿。",
                        True,
                    ),
                ]
                deployment_evidence = (
                    ROOT / "docs/report/evidence/public-https-summary.json"
                )
                if deployment_evidence.exists():
                    deployment = read(deployment_evidence)
                    if deployment.get("status") == "public-https-verified":
                        blocks += [
                            h("开发版部署记录"),
                            p(
                                link("公开 HTTPS 演示入口", deployment["url"])
                                + "已通过证书、页面资源与API功能探针。云端受内存约束仅加载FAQ与商品各一个微调模型，其他研究对照保留在本机与实验榜单；这些请求耗时属于功能探针，不作为模型延迟benchmark。"
                            ),
                            p(
                                "历史部署聚合证据：docs/report/evidence/public-https-summary.json；新版浏览器与实录另有实际记录。",
                                True,
                            ),
                        ]
            revised.append((title, blocks))
        pages = revised
    return pages
