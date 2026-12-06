# 独立实验集合

`webfaq-stage2.json`、`esci-us-stage1.json`保留原有阶段数据。`esci-us-multiseed.json`由`python ml/faq_ml/summarize_product_seeds.py`在项目根目录生成，使用`experiments/stage2/esci-evaluation-plan-v3.json`的固定11run清单，原配置和指标不被修改。实际本地测试完成后加`--heldout`读取已保存test结果并另写`esci-us-multiseed-test.json`；该参数不会读取sealed原始内容或调用模型。

兼容字段`runs`始终表示各次实际运行，不是方法平均。训练方法的`label`附seed，`modelId`保持原身份；BM25与冻结BGE各一次。其余新增字段均为只读可选信息：

| 字段 | 含义 |
| --- | --- |
| `methodSummary` | 各方法全部已完成seed原值及声明seed列表；只有该方法全部声明seed齐备才填`mean`和`sample_sd_ddof1` |
| `pairedComparisons` | 同seed hard-I−random-I，以及hard-I−共享frozen的nDCG差值；不选最佳seed |
| `pending` | 尚未完成的run及原因，不伪造结果行 |
| `planSha256` | 该次发布使用的实验计划身份 |
| `runs[].resultSha256` | 当前分区的每个结果JSON的身份 |
| `runs[].developmentResultSha256` | 用于检查点选择与训练成本的开发结果身份；测试行也保持原dev选择 |

单次基线的SD为null；尚未凑齐三个训练seed的总体均值和SD也为null。样本SD不是置信区间；query bootstrap若出现在后续独立分析中，不能解释成训练seed CI。开发集合`testEvaluated:false`；独立测试集合`testEvaluated:true`、`dataset.split:local-heldout`并保留`heldoutHash`，不是官方测试榜。测试行的初始/末轮验证、选中epoch与训练成本来自dev结果，排序指标来自test结果，二者不可混用。Scratch若选epoch0，label及`selectedCheckpointKind`明确标注验证回退初始化。
