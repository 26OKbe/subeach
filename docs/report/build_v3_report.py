"""Build the v3 research content draft only from completed, audited experiments.

No model inference, sealed query parsing, or invented final rows are performed.
The requested USTC LaTeX template is a separate outstanding typesetting step.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import shutil
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
STEM = "subeach_真实商品三种子实验报告（内容稿）"
PLAN = ROOT / "experiments/stage2/esci-evaluation-plan-v3.json"
LABELS = {
    "bm25-word": "BM25",
    "bge-en-frozen": "BGE 冻结",
    "bge-en-finetune": "BGE 难 I",
    "bge-en-random-neg": "BGE 随机 I",
    "scratch-modern": "Scratch（含初始化回退）",
}
ORDER = [
    "bm25-word",
    "bge-en-frozen",
    "bge-en-finetune",
    "bge-en-random-neg",
    "scratch-modern",
]
AUDITS = {
    split: ROOT / f"work/review/product-v3-{split}-audit.json"
    for split in ("development", "heldout")
}
BROWSER_EVIDENCE = ROOT / "experiments/checks/subeach-cloud-browser.json"
BROWSER_SUMMARY = ROOT / "experiments/checks/subeach-cloud-summary.json"
SCREENSHOTS = [
    ROOT / "outputs/subeach_公网问答与澄清.png",
    ROOT / "outputs/subeach_公网商品对照.png",
]


def read(path: Path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def sha(path: Path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def input_status(video_path: Path | None):
    plan = read(PLAN)
    missing = []
    for row in plan["runs"]:
        cfg = read(ROOT / row["config"])
        for name in (
            "result.json",
            "predictions.json",
            "sealed-test-result.json",
            "sealed-test-predictions.json",
        ):
            path = ROOT / cfg["output_dir"] / name
            if not path.exists():
                missing.append(path.relative_to(ROOT).as_posix())
    for path in [
        *AUDITS.values(),
        ROOT / "docs/report/evidence/teacher-probe-output-audit.json",
        BROWSER_EVIDENCE,
        BROWSER_SUMMARY,
        *SCREENSHOTS,
    ]:
        if not path.exists():
            missing.append(path.relative_to(ROOT).as_posix())
    if video_path is None:
        missing.append("新版subeach视频验证文件：请提供--video-evidence")
    elif not video_path.exists():
        missing.append(str(video_path))
    return plan, missing


def verified_inputs(plan):
    expected = {row["run_id"] for row in plan["runs"]}
    if plan["status"] != "final" or plan["pending_decisions"]:
        raise ValueError("Research scope is not finalized")
    loaded, sources = {}, {PLAN}
    for split, path in AUDITS.items():
        audit = read(path)
        if (
            not audit["passed"]
            or audit["pending"]
            or {row["run_id"] for row in audit["runs"]} != expected
        ):
            raise ValueError(
                "Do not render partial or unverified final experiment rows"
            )
        if audit["plan_sha256"] != sha(PLAN):
            raise ValueError("Audit refers to another experiment plan")
        loaded[split] = audit
        sources.add(path)
    runs = []
    for row in plan["runs"]:
        cfg_path = ROOT / row["config"]
        if sha(cfg_path) != row["config_sha256"]:
            raise ValueError("Configuration differs from the final plan")
        cfg = read(cfg_path)
        directory = ROOT / cfg["output_dir"]
        development = read(directory / "result.json")
        for split, result_file, prediction_file in (
            ("development", "result.json", "predictions.json"),
            ("heldout", "sealed-test-result.json", "sealed-test-predictions.json"),
        ):
            audit = next(
                item
                for item in loaded[split]["runs"]
                if item["run_id"] == row["run_id"]
            )
            if audit["result_sha256"] != sha(directory / result_file) or audit[
                "predictions_sha256"
            ] != sha(directory / prediction_file):
                raise ValueError(
                    "Experiment files changed after independent recomputation"
                )
            sources.update({directory / result_file, directory / prediction_file})
        sources.add(cfg_path)
        runs.append({**row, "config_object": cfg, "development": development})
    return loaded, runs, sources


def metric_cell(summary, metric):
    mean, sd = (
        summary["metrics"][metric]["mean"],
        summary["metrics"][metric]["sample_sd_ddof1"],
    )
    return f"{mean:.4f}" if sd is None else f"{mean:.4f} ± {sd:.4f}"


def summary_table(audit):
    rows = [["方法", "运行数", "nDCG@10", "Exact Hit@1", "Exact MRR@10"]]
    summaries = {row["method"]: row for row in audit["method_summary"]}
    for method in ORDER:
        summary = summaries[method]
        rows.append(
            [
                LABELS[method],
                str(len(summary["observed_seeds"])),
                *(
                    metric_cell(summary, metric)
                    for metric in ("ndcg@10", "exact_hit@1", "exact_mrr@10")
                ),
            ]
        )
    return rows


def individual_table(audit, runs):
    epochs = {row["run_id"]: row["development"]["selected_epoch"] for row in runs}
    rows = [["方法", "seed", "dev选epoch", "nDCG@10", "Exact Hit@1", "Exact MRR@10"]]
    for row in sorted(
        audit["runs"], key=lambda item: (ORDER.index(item["method"]), item["seed"])
    ):
        rows.append(
            [
                LABELS[row["method"]],
                str(row["seed"]),
                str(epochs[row["run_id"]]),
                *(
                    f"{row['metrics'][metric]:.4f}"
                    for metric in ("ndcg@10", "exact_hit@1", "exact_mrr@10")
                ),
            ]
        )
    return rows


def stability_plot(audit, figure_directory, split):
    import matplotlib.pyplot as plt

    figure, ax = plt.subplots(figsize=(9, 3.7), layout="constrained")
    for index, method in enumerate(ORDER):
        summary = next(
            row for row in audit["method_summary"] if row["method"] == method
        )
        values = sorted(
            (row["seed"], row["metrics"]["ndcg@10"])
            for row in audit["runs"]
            if row["method"] == method
        )
        for offset, (seed, value) in enumerate(values):
            ax.scatter(
                index + (offset - (len(values) - 1) / 2) * 0.12,
                value,
                s=38,
                color="#216DB5",
            )
            ax.annotate(
                str(seed),
                (index + (offset - (len(values) - 1) / 2) * 0.12, value),
                xytext=(0, 6),
                textcoords="offset points",
                ha="center",
                fontsize=8,
            )
        mean = summary["metrics"]["ndcg@10"]["mean"]
        sd = summary["metrics"]["ndcg@10"]["sample_sd_ddof1"]
        ax.errorbar(
            index,
            mean,
            yerr=sd or 0,
            fmt="_",
            markersize=18,
            capsize=5,
            color="#269175",
            linewidth=2,
        )
    ax.set_xticks(range(len(ORDER)), [LABELS[method] for method in ORDER])
    ax.set_ylabel("线性 gain nDCG@10")
    ax.set_ylim(0, 1.02)
    ax.grid(axis="y", alpha=0.2)
    path = figure_directory / f"v3-{split}-stability.png"
    figure.savefig(path, dpi=180)
    plt.close(figure)
    return path


def query_ci_plot(comparisons, figure_directory):
    import matplotlib.pyplot as plt

    figure, ax = plt.subplots(figsize=(9, 4), layout="constrained")
    labels = []
    for index, row in enumerate(comparisons):
        low, high = row["paired_query_percentile_95_ci"]
        mean = row["mean_difference"]
        ax.hlines(index, low, high, color="#216DB5", linewidth=1.5)
        ax.plot([low, high], [index, index], "|", color="#216DB5", markersize=8)
        ax.plot(mean, index, "o", color="#216DB5")
        labels.append(
            f"seed {row['seed']} 难 I − "
            + ("冻结" if "frozen" in row["baseline"] else "随机 I")
        )
    ax.set_yticks(range(len(labels)), labels)
    ax.axvline(0, linestyle="--", color="#8996A3")
    ax.set_xlabel("本地测试 nDCG@10 差值；条件于该模型对的 query bootstrap 95% CI")
    ax.grid(axis="x", alpha=0.18)
    path = figure_directory / "v3-heldout-query-confidence.png"
    figure.savefig(path, dpi=180)
    plt.close(figure)
    return path


def training_plot(runs, figure_directory):
    import matplotlib.pyplot as plt

    figure, axes = plt.subplots(2, 3, figsize=(10, 5.8), layout="constrained")
    colors = {42: "#216DB5", 43: "#269175", 44: "#C48A35"}
    for column, method in enumerate(ORDER[2:]):
        for row in (row for row in runs if row["method"] == method):
            result, seed = row["development"], row["seed"]
            history = result["history"]
            axes[0, column].plot(
                [0] + [point["epoch"] for point in history],
                [result["initial_validation"]["ndcg@10"]]
                + [point["validation"]["ndcg@10"] for point in history],
                "o-",
                color=colors[seed],
                label=f"seed{seed}",
                markersize=4,
            )
            axes[1, column].plot(
                [point["epoch"] for point in history],
                [point["mean_train_loss"] for point in history],
                "o-",
                color=colors[seed],
                markersize=4,
            )
        axes[0, column].set_title(LABELS[method])
        axes[0, column].set_ylabel("dev nDCG@10")
        axes[0, column].legend(frameon=False, fontsize=8)
        axes[1, column].set_ylabel("平均训练loss")
        for axis in axes[:, column]:
            axis.set_xlabel("epoch")
            axis.grid(alpha=0.18)
    path = figure_directory / "v3-all-seed-training-curves.png"
    figure.savefig(path, dpi=180)
    plt.close(figure)
    return path


def content(plan, audits, runs, git_url, video_path):
    import stage2_content as previous

    previous.FIG = ROOT / "work/v3-report-figures"
    previous.FIG.mkdir(parents=True, exist_ok=True)
    p, h, table, fig, link = (
        previous.p,
        previous.h,
        previous.table,
        previous.fig,
        previous.link,
    )
    history = previous.collect()
    old_pages = previous.content(history, include_holdout=False)
    development, heldout = audits["development"], audits["heldout"]
    test_means = {
        row["method"]: row["metrics"]["ndcg@10"]["mean"]
        for row in heldout["method_summary"]
    }
    frozen_query_cis = [
        row
        for row in heldout["paired_query_comparisons"]
        if "frozen" in row["baseline"]
    ]
    random_query_cis = [
        row
        for row in heldout["paired_query_comparisons"]
        if "random-neg" in row["baseline"]
    ]
    initialization_fallbacks = [
        row
        for row in runs
        if row["method"] == "scratch-modern"
        and row["development"]["selected_epoch"] == 0
    ]
    fallback_note = "Scratch方案允许按dev回退初始化；完整训练预算仍计入成本。"
    if initialization_fallbacks:
        fallback_note += (
            "；".join(
                f"seed{row['seed']}完整训练{len(row['development']['history'])}轮后选择epoch0"
                f"（dev nDCG={row['development']['selected_validation']['ndcg@10']:.6f}，"
                f"末轮={row['development']['history'][-1]['validation']['ndcg@10']:.6f}）"
                for row in initialization_fallbacks
            )
            + "。该行表示随机初始化权重，不是训练提升。"
        )
    teacher = read(ROOT / "docs/report/evidence/teacher-probe-output-audit.json")
    video = read(video_path)
    browser = read(BROWSER_EVIDENCE)
    if browser["status"] != "passed":
        raise ValueError("Browser regression evidence did not pass")
    browser_summary = read(BROWSER_SUMMARY)
    if browser_summary["status"] != "passed":
        raise ValueError("Public summary view verification did not pass")
    summary_snapshot = next(
        row
        for row in browser_summary["snapshots"]
        if row["width"] == 1440 and row["dataset"] == "esci-us-multiseed"
    )
    test_snapshot = next(
        row
        for row in browser_summary["snapshots"]
        if row["width"] == 1440 and row["dataset"] == "esci-us-multiseed-test"
    )
    if (
        video["status"] != "passed"
        or video.get("error") is not None
        or not 10 <= video["durationSeconds"] <= 120
        or not (ROOT / video["artifact"]).is_file()
    ):
        raise ValueError(
            "A validated 10-second to 2-minute demo is required for its completion claim"
        )
    seal_note = "本轮11个预定运行均完成本地256-query保留测试；按dev选择检查点，测试结果独立列出，未按测试分数调整方法或删除运行。该分区来自ESCI官方train，不是官方test。"
    # Reuse the checked data/model prose while retaining seed42 tables as history.
    retained = []
    for title, blocks in old_pages:
        if title in {"真实商品与扩量训练实验", "9 原评分标准对应证据"}:
            continue
        rewritten = []
        for kind, value in blocks:
            if kind in {"p", "small", "h"}:
                if "本地256条holdout尚未评估" in value:
                    value = seal_note
                value = value.replace(
                    "本轮 seed=42。",
                    "此设置表列seed42；其余两seed保留相同架构、输入与训练预算。",
                )
                value = value.replace(
                    "本稿只有一个训练种子，dev承担选epoch；新增42/43/44多种子用于稳定性分析",
                    "seed42阶段表单独保留；本轮42/43/44三种子均已完成，dev承担选epoch，稳定性见主表",
                )
                value = value.replace(
                    "后续等级排序与教师蒸馏应单独实验。",
                    "后续等级排序与教师蒸馏应单独实验；本轮教师仅完成可行性探针。",
                )
                value = value.replace(
                    "最终 holdout 只在方法与检查点冻结后一次评估。",
                    "本轮holdout已在固定方法与检查点后单独评估；下一阶段另行制定任务协议。",
                )
                value = value.replace(
                    "本稿未纳入Qwen教师训练成绩",
                    "本稿仅纳入Qwen训练分区可行性探针，未训练蒸馏学生",
                )
            rewritten.append((kind, value))
        if title.startswith("6 真实商品"):
            title = "商品seed42开发阶段结果（历史对照）"
        elif title.startswith("7 优化"):
            title = "seed42优化记录与方法局限"
        elif title.startswith("4 实验"):
            title = "训练设置与输入公平性"
        retained.append((title, rewritten))
    cover = (
        "subeach 真实商品三种子实验报告",
        [
            p("电商FAQ课程项目；研究内容稿，尚未套用用户指定USTC LaTeX模板。"),
            p(
                "本报告汇总真实商品候选排序的11个预定运行：三个训练方法各seed42/43/44，外加BM25和冻结BGE。中文WebFAQ扩量结果另列，不跨任务平均分数。"
            ),
            p(seal_note),
            p(
                "测试隔离时间线：早期数据审计曾读取封存文件行，仅提取ID与来源组核查分区；当时没有模型评分，也未用封存标签调参。方法和检查点由训练/开发结果确定后才运行本轮模型测试。",
                True,
            ),
            table(
                [
                    ["任务", "训练/开发/本地测试", "固定评价对象"],
                    ["中文WebFAQ", "8192 / 512 / 无", "12000条答案全库检索"],
                    [
                        "英文ESCI",
                        "4096 / 256 / 256",
                        "各query完整已判候选；93886商品快照",
                    ],
                ],
                [100, 170, 220],
            ),
            h("主要结果口径"),
            p(
                f"本地测试nDCG@10：难I均值{test_means['bge-en-finetune']:.4f}，冻结{test_means['bge-en-frozen']:.4f}，"
                f"随机I均值{test_means['bge-en-random-neg']:.4f}。难I−冻结的{sum(row['interval_crosses_zero'] for row in frozen_query_cis)}/3个条件query区间包含0；开发集上的难I提升未在本地测试形成稳定证据。全部负结果保留。"
            ),
            p(
                "主表报告全部三个seed的均值±样本标准差（ddof=1），并附每次运行；BM25和冻结BGE各计算一次，不编造跨seed方差。相同seed的难I/随机I为优化消融；Scratch与BGE结构不同，不把全部差值归因为预训练。"
            ),
            p(
                f"教师仅完成128条train查询/2812候选对的资源与标签一致性探针；未训练蒸馏学生。真实demo已验证{video['durationSeconds']:.2f}秒。"
            ),
            p(
                "生成时间：" + datetime.now(timezone(timedelta(hours=8))).isoformat(),
                True,
            ),
        ],
    )
    main_pages = []
    for split, audit, title in (
        ("development", development, "开发集：三种子主表"),
        ("heldout", heldout, "本地保留测试：三种子主表"),
    ):
        contrasts = {
            row["contrast"].split(" minus ")[1]: row["mean_difference"]
            for row in audit["paired_seed_summary"]
        }
        denominators = audit["runs"][0]["metrics"]
        main_pages += [
            (
                title,
                [
                    table(summary_table(audit), [95, 45, 115, 115, 120]),
                    fig(
                        stability_plot(audit, previous.FIG, split),
                        "蓝点为各seed真实结果；绿线与误差线为均值和样本SD，不是95%置信区间。",
                    ),
                    p("开发集用于epoch选择。" if split == "development" else seal_note),
                    p(fallback_note),
                    p(
                        f"nDCG覆盖{denominators['query_count']}条query，线性gain E/S/C/I=1/.1/.01/0。"
                        f"Exact指标覆盖{denominators['eligible_exact_queries']}条有E的query，排除{denominators['without_exact_queries']}条无E query；Hit@1不等于多正例Recall。所有方法使用相同query及完整候选，分数不代表网页自由输入正确率。"
                    ),
                    p(
                        f"本分区三seed平均差值：难I−随机I={contrasts['bge-en-random-neg']:+.5f}，"
                        f"难I−冻结={contrasts['bge-en-frozen']:+.5f}。难I收益依据实际方向及后页区间分析，不能预设更难负例必然更好。"
                    ),
                ],
            ),
            (
                title.replace("主表", "全部逐seed结果"),
                [
                    table(individual_table(audit, runs), [105, 40, 65, 90, 90, 100]),
                    p(
                        "列出的epoch始终由开发集选择，未依测试表现重新选择。三个seed全部保留；随机数序列沿用固定seed+epoch采样，报告这三次运行的观察波动，不声称严格独立抽样的总体置信区间。"
                    ),
                    p(
                        "epoch0明确指未更新的初始化检查点，不能当作训练后模型；运行成本包括已完成但未获选择的所有轮次。"
                    ),
                ],
            ),
        ]
    ci_rows = [["seed", "难I对比", "差值", "query 95% CI", "包含0"]]
    for row in heldout["paired_query_comparisons"]:
        low, high = row["paired_query_percentile_95_ci"]
        ci_rows.append(
            [
                str(row["seed"]),
                "冻结" if "frozen" in row["baseline"] else "随机I",
                f"{row['mean_difference']:+.5f}",
                f"[{low:+.5f}, {high:+.5f}]",
                "是" if row["interval_crosses_zero"] else "否",
            ]
        )
    ci_page = (
        "配对差值与不确定性",
        [
            fig(
                query_ci_plot(heldout["paired_query_comparisons"], previous.FIG),
                "每个区间条件于指定seed的模型对；5000次query成对有放回抽样，固定seed20261207。",
            ),
            table(ci_rows, [45, 75, 85, 210, 75]),
            p(
                "这些查询区间不替代训练seed稳定性，六个预定区间为描述性结果，未作多重比较校正。包含0时不能确认该样本中的方向；不因不显著结果改测试或删方法。"
            ),
            p(
                "本次难I−随机I的区间："
                + "；".join(
                    f"seed{row['seed']}"
                    + (
                        "包含0"
                        if row["interval_crosses_zero"]
                        else "整体低于0"
                        if row["paired_query_percentile_95_ci"][1] < 0
                        else "整体高于0"
                    )
                    for row in random_query_cis
                )
                + "。这支持保留随机I对照的必要性；现有证据不支持宣称词面难I普遍更优。"
            ),
            p(
                "同seed差值的跨seed均值与样本SD："
                + "；".join(
                    ("难I−随机I" if "random-neg" in row["contrast"] else "难I−冻结")
                    + f"={row['mean_difference']:+.5f}±{row['sample_sd_ddof1']:.5f}"
                    for row in heldout["paired_seed_summary"]
                )
            ),
        ],
    )
    probe_rows = [["设置", "对/秒", "峰值MiB", "时段秒", "train E>I均值"]]
    for row in teacher["probes"]:
        probe_rows.append(
            [
                f"batch{row['batch_size']} /384",
                f"{row['pairs_per_second']:.2f}",
                f"{row['peak_gpu_allocated_mib']:.1f}",
                f"{row['gpu_slot_wall_seconds']:.2f}",
                f"{row['mean_query_pairwise_E_over_I']:.4f}",
            ]
        )
    probe_page = (
        "教师可行性与下一阶段研究",
        [
            table(probe_rows, [110, 80, 95, 85, 120]),
            p(
                "两次均为同一128条train查询的2812个已判候选对，Qwen3-Reranker-0.6B固定revision。查询截断0，商品对截断36.56%；yes−no logit差用于排序，不是校准的答案正确概率。batch8本次没有提高吞吐。"
            ),
            p(
                "61803个E/I训练对按batch2吞吐外推约31.57分钟，三seed蒸馏学生另估35–40分钟，总额外约70分钟；这是估计而非已完成训练时间。教师能放入本机显存，本轮取舍是先完成11路稳定性闭环。"
            ),
            p(
                "教师只作训练分区可行性证据，不进入本轮确认性模型榜；没有把teacher资源探针写成蒸馏收益。下一阶段拟用中文T2Ranking，先核验语料、划分和中文教师，再对相同学生、候选与编码预算比较人工等级监督和人工监督+KL；当前没有T2训练成果。"
            ),
            p(
                link(
                    "Qwen3-Reranker官方说明",
                    "https://huggingface.co/Qwen/Qwen3-Reranker-0.6B",
                )
                + "；"
                + link(
                    "T2Ranking官方数据",
                    "https://huggingface.co/datasets/THUIR/T2Ranking",
                ),
                True,
            ),
        ],
    )
    deployment = read(ROOT / "docs/report/evidence/public-https-summary.json")
    rubric = (
        "平台演示与七项评分证据",
        [
            p(
                link("公开HTTPS演示入口", deployment["url"])
                + "；云端受内存约束，每任务加载一个微调模型并保留BM25。完整研究对照在本机与离线榜单，不能声称云端同时加载全部模型。部署请求计时是功能探针，不是统一延迟benchmark。"
            ),
            p(
                f"subeach实际演示视频{video['durationSeconds']:.2f}秒，{video['width']}×{video['height']}，时长来自所附验证文件。画面包括HTTPS问答/澄清、真实待办提醒、两域模型对照、商品来源与seed42开发实验；没有最终test分数。"
            ),
            p(
                f"独立浏览器回归{len(browser['checks'])}项通过。其中HTML503错误仅为浏览器测试注入，随后重试连接真实后端且未重复插入用户消息；它未制造服务器故障，也不属于主录屏里的场景。"
            ),
            table(
                [
                    ["评分项", "证据与边界"],
                    ["1 选题", "FAQ与商品排序双任务，清楚区分业务政策与检索分数"],
                    [
                        "2 数据集与预处理",
                        "官方来源/许可/revision/SHA；query分组隔离与warm-product说明",
                    ],
                    [
                        "3 模型选择与实现",
                        "BM25、现代随机小模型、同revision的BGE冻结/微调；网络图与输入说明",
                    ],
                    [
                        "4 优化过程",
                        "随机I/难I同预算消融、开发选epoch、三seed完整历史与恢复边界",
                    ],
                    [
                        "5 对比与量化",
                        "11run开发/本地测试分表、mean±sampleSD、全部逐seed与条件query CI",
                    ],
                    [
                        "6 视频demo",
                        f"已验证{video['durationSeconds']:.2f}秒实际录屏；公开HTTPS功能探针",
                    ],
                    [
                        "7 创新点",
                        "多正例保护、已判负例对照、轻量领域适配的应用验证；不把未做蒸馏/校准或已有结构称原创",
                    ],
                ],
                [110, 380],
            ),
            p(
                link("代码仓库", git_url)
                if git_url
                else "远程Git仓库仍未创建，最终课程提交需补真实URL；不填伪造地址。",
                True,
            ),
            p(
                "用户指定USTC在线LaTeX模板尚无可读取源码，本稿保留内容和图表，最终PDF仍需按实际模板编译。",
                True,
            ),
        ],
    )
    optimization_page = (
        "全部种子训练轨迹",
        [
            fig(
                training_plot(runs, previous.FIG),
                "每个运行的所有epoch均保留；开发曲线含初始化点，loss没有虚构epoch0。",
            ),
            p(
                "每次运行按开发nDCG@10选择检查点，下降的最后轮次同样保留。难I与随机I使用相同更新预算及同seed正例采样轨迹，负例来源不同；Scratch与BGE的架构、预训练与分词均不同，比较不能单独归因为预训练。"
            ),
            p(fallback_note),
        ],
    )
    cost_rows = [["方法", "seed", "完成轮数", "选中epoch", "训练秒", "峰值MiB"]]
    for row in sorted(
        runs, key=lambda item: (ORDER.index(item["method"]), item["seed"])
    ):
        result = row["development"]
        if not result.get("history"):
            continue
        cost_rows.append(
            [
                LABELS[row["method"]],
                str(row["seed"]),
                str(len(result["history"])),
                str(result["selected_epoch"]),
                f"{sum(point['training_seconds'] for point in result['history']):.1f}",
                f"{result['peak_gpu_allocated_mib']:.1f}",
            ]
        )
    cost_page = (
        "运行成本与可复现边界",
        [
            table(cost_rows, [140, 45, 65, 70, 85, 85]),
            p(
                "训练秒为所有实际epoch的training_seconds之和，包含没有入选的轮次；不包含数据准备、初始化、验证、测试或前后端服务。峰值为各进程记录的GPU已分配内存，不等于整卡占用。两项一次性基线不虚构训练成本。"
            ),
            p(fallback_note),
            p(
                "新增恢复机制在完整epoch边界提交模型、优化器、RNG和历史；真实小型CPU runner中断恢复测试通过。它不证明所有GPU路径逐位确定，也不保证任意mid-step零损失恢复。"
            ),
            p(
                "固定seed与输入文件不保证非确定性GPU attention逐位一致。源码、配置、数据和已选权重的哈希作为实验记录；早期运行未保存启动源码快照，此项历史缺口不以事后快照补造。"
            ),
        ],
    )
    interface_page = (
        "subeach公网实际界面",
        [
            fig(
                SCREENSHOTS[0],
                "HTTPS实际问答与缺条件澄清；示例政策明确标为演示。",
                width=5.2,
            ),
            fig(
                SCREENSHOTS[1],
                "同题对照BM25与英语BGE；500条演示商品与固定候选实验协议分别解释。",
                width=5.2,
            ),
        ],
    )
    summary_interface_page = (
        "公网实验看板与验证范围",
        [
            fig(
                ROOT / summary_snapshot["screenshot"],
                f"实际公网开发集合：截图时{summary_snapshot['runs']}个运行、{summary_snapshot['methods']}个方法；界面读取真实API，未使用响应夹具。",
                width=5.0,
            ),
            fig(
                ROOT / test_snapshot["screenshot"],
                f"实际公网本地测试集合：{test_snapshot['runs']}个运行、{test_snapshot['methods']}个方法，和开发集独立展示。",
                width=5.0,
            ),
            p(
                "桌面1440px与手机390px均实际检查方法均值/样本SD、逐run与初始化回退标签，没有观察到横向溢出或页面脚本错误。截图反映其验证时刻，离线最终test成绩仍以本报告独立主表为准。"
            ),
            p(
                "43秒视频记录此前r2版本的seed42开发演示；r3增加多种子汇总，另有本页真实截图与浏览器证据。未把界面回归视作新的模型泛化实验或云端性能benchmark。"
            ),
        ],
    )
    retained[-1][1].append(
        p(
            "本报告可提交生成源码：docs/report/build_v3_report.py；独立指标复算：docs/report/audit_product_results.py；依赖锁：docs/report/requirements.lock.txt。",
            True,
        )
    )
    pages = [
        cover,
        *retained[:4],
        *main_pages,
        ci_page,
        optimization_page,
        cost_page,
        *retained[4:-1],
        probe_page,
        interface_page,
        summary_interface_page,
        rubric,
        retained[-1],
    ]
    return [
        (title if index == 0 else f"{index} " + re.sub(r"^\d+\s+", "", title), blocks)
        for index, (title, blocks) in enumerate(pages)
    ]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check-inputs", action="store_true")
    parser.add_argument("--output-dir", type=Path, default=ROOT / "outputs")
    parser.add_argument("--delivery-dir", type=Path)
    parser.add_argument("--git-url")
    parser.add_argument(
        "--video-evidence",
        type=Path,
        help="已验证的新版subeach实际录屏JSON；旧知答视频不代替新版",
    )
    args = parser.parse_args()
    video_path = ROOT / args.video_evidence if args.video_evidence else None
    plan, missing = input_status(video_path)
    if args.check_inputs:
        print(
            json.dumps(
                {
                    "ready": not missing,
                    "planned_runs": len(plan["runs"]),
                    "missing_files": missing,
                    "report_generated": False,
                },
                ensure_ascii=False,
                indent=2,
            )
        )
        return
    if missing:
        raise RuntimeError(
            "Final report requires actual completed/audited outputs; no report generated: "
            + ", ".join(missing)
        )
    audits, runs, sources = verified_inputs(plan)
    import report_layout as layout
    import stage2_content

    args.output_dir.mkdir(parents=True, exist_ok=True)
    layout.STEM, layout.OUT = STEM, args.output_dir
    pages = content(plan, audits, runs, args.git_url, video_path)
    artifacts = [layout.word_document(pages), layout.pdf_document(pages)]
    sources.update(
        {
            Path(__file__),
            Path(layout.__file__),
            Path(stage2_content.__file__),
            ROOT / "docs/report/evidence/teacher-probe-output-audit.json",
            video_path,
            ROOT / read(video_path)["artifact"],
            ROOT / "docs/report/evidence/public-https-summary.json",
            ROOT / "docs/report/requirements.lock.txt",
            ROOT / "docs/report/evidence/source-manifest.json",
            ROOT / "docs/report/dependency-evidence.json",
            BROWSER_EVIDENCE,
            BROWSER_SUMMARY,
            *(ROOT / row["screenshot"] for row in read(BROWSER_SUMMARY)["snapshots"]),
            *SCREENSHOTS,
        }
    )
    sources.update(
        ROOT / "docs/report/evidence" / name
        for name in (
            "esci-data-audit.json",
            "bge-english-audit.json",
            "product-bpe-audit.json",
            "webfaq-expanded-audit.json",
        )
    )
    sources.update(
        ROOT / "data/processed" / name / "manifest.json"
        for name in ("esci-us-products-v1", "webfaq-expanded-v1")
    )
    for task in stage2_content.collect().values():
        for item in task.values():
            sources.add(item["path"])
            sources.add(item["path"].parent / "predictions.json")
    provenance = {
        "title": STEM,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "scope": "eleven-run-ESCI-development-and-local-heldout-with-separate-WebFAQ-history",
        "ustc_template_applied": False,
        "logical_pages": len(pages),
        "plan_sha256": sha(PLAN),
        "source_sha256": {
            path.relative_to(ROOT).as_posix(): sha(path) for path in sorted(sources)
        },
        "artifact_sha256": {path.name: sha(path) for path in artifacts},
    }
    path = args.output_dir / (STEM + ".provenance.json")
    path.write_text(
        json.dumps(provenance, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    artifacts.append(path)
    if args.delivery_dir:
        args.delivery_dir.mkdir(parents=True, exist_ok=True)
        for path in artifacts:
            shutil.copy2(path, args.delivery_dir / path.name)
    print(
        json.dumps(
            {
                "artifacts": [str(path) for path in artifacts],
                "logical_pages": len(pages),
            },
            ensure_ascii=False,
        )
    )


if __name__ == "__main__":
    main()
