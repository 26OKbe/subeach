"""Create the Chinese FAQ service results figure from an offline summary."""

import argparse
import json
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import Patch
from matplotlib.ticker import PercentFormatter


def measures(model: dict) -> tuple[list[dict], list[dict]]:
    overall, style = model["overall"], model["style"]
    business = [
        overall["functionalTurns"], overall["policySourceForExpectedAnswers"],
        model["pairedRegister"]["allThreePass"], model["byCategory"]["multi_turn"]["allTurnsPass"],
        model["byCategory"]["boundary"]["allTurnsPass"],
    ]
    language = [
        style[key]["criterion"]
        for key in ("courtesy_marker", "requested_address", "acknowledgement", "greeting", "thanks_reply")
    ]
    return business, language


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run_dir", type=Path)
    parser.add_argument("--font", default="Microsoft YaHei", help="Installed Chinese typeface")
    args = parser.parse_args()
    summary = json.loads((args.run_dir / "summary.json").read_text(encoding="utf-8"))
    models = ["bm25", "bge-finetune-webfaq-expanded-s42"]
    values = [measures(summary["models"][model]) for model in models]
    plt.rcParams.update({"font.family": args.font, "font.size": 11, "axes.unicode_minus": False})
    fig, axes = plt.subplots(1, 2, figsize=(11.8, 4.95))
    fig.subplots_adjust(left=0.16, right=0.98, bottom=0.16, top=0.71, wspace=0.55)
    colors = ["#33648d", "#007668"]
    titles = ["业务与对话", "答复措辞"]
    labels = [
        ["逐轮功能通过", "政策来源正确", "三种语体均正确", "多轮会话全对", "业务边界识别"],
        ["出现礼貌用词", "满足指定尊称", "出现情绪承接语", "回应问候", "回应致谢"],
    ]
    for panel, ax in enumerate(axes):
        for index, color in enumerate(colors):
            for slot, result in enumerate(values[index][panel]):
                count, total = result["count"], result["total"]
                value = 100 * count / total
                y = slot + (index - 0.5) * 0.32
                ax.barh(y, value, height=0.26, color=color, zorder=3)
                ax.text(value + 1.8, y, f"{count}/{total}", va="center", fontsize=9, color=color)
        ax.set_yticks(range(len(labels[panel])), labels[panel])
        ax.set_ylim(len(labels[panel]) - 0.55, -0.55)
        ax.set_xlim(-0.4, 120)
        ax.set_xticks([0, 25, 50, 75, 100])
        ax.xaxis.set_major_formatter(PercentFormatter(100, decimals=0))
        ax.tick_params(axis="both", length=0, pad=4)
        ax.grid(axis="x", color="#dce2e7", linewidth=0.7, zorder=0)
        for spine in ax.spines.values():
            spine.set_visible(False)
        ax.set_title(titles[panel], loc="left", fontsize=14, fontweight="bold", pad=12)
    fig.text(0.055, 0.925, "中文客服场景实测", fontsize=20, fontweight="bold")
    fig.text(0.055, 0.85, "每系统 82 个会话、88 轮；标注为命中数 / 适用数。", fontsize=11)
    fig.legend(
        [Patch(color=c) for c in colors],
        ["BM25 系统", "BGE 微调系统（含词项约束）"],
        loc="upper right", bbox_to_anchor=(0.98, 0.98), frameon=False, ncol=2,
    )
    fig.text(0.055, 0.045, "措辞按冻结词表匹配。不同维度分母不同，情绪和称呼观察均属小样本。", fontsize=10)
    fig.savefig(args.run_dir / "benchmark.png", dpi=200, facecolor="white")
    plt.close(fig)


if __name__ == "__main__":
    main()
