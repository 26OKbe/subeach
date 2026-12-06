# 模型训练流程只读审查

日期：2026-12-07。对象：E:\Projects\ecommerce-faq 的当前代码、配置、分区 manifest、实验摘要与模型注册表。仅在本文件写入审查意见；未启动训练、未读取封存测试问题／逐条标签、未改应用代码。

## 结论

现有工程已完成两条有实际结果的检索实验：中文 WebFAQ 通用 FAQ 检索、英文 ESCI 商品候选排序。分区哈希、验证集选模、截断冲突过滤和商品多正例处理已有实现。当前证据仍不足以宣称完成“电商回答模型＋教师蒸馏＋置信度决策”的完整训练主线。

最先补齐本轮随机负例对照和测试入口的整套冻结门槛，再讨论扩大训练。下面 6 项中，已证实的状态和代码问题与后续建议分别说明。

## 1. 当前实验范围和正式 FAQ 验收之间仍有缺口

**已证实：**

- `data/sources/webfaq-expanded-v1.manifest.json`：8,192 train／512 validation／12,000 corpus，test=0。它明确是通用中文 FAQ 开发验证，没有来源网站分组与独立人工审核。
- `data/sources/esci-us-products-v1.manifest.json`：4,096 train／256 validation／256 local sealed test，93,886 商品；查询隔离、商品可共享。它是英文商品相关性任务，不是退款政策回答。
- `ml/faq_ml/retrieval_models.py:3` 明确两个模型都只返回检索向量；`ChatService.java:192` 返回知识库保存的答案文本，没有生成式回答模型。
- 中文 BGE 适配的开发集 MRR@10 为 0.729553→0.750531，商品 BGE 的开发集 nDCG@10 为 0.716518→0.738534；两者均 `test_evaluated=false`。证据：`experiments/stage2/runs/bge-finetune-webfaq-expanded-s42/result.json:20` 与 `experiments/stage2/runs/bge-en-finetune-esci-us-s42/result.json:22`。

**建议：** 保留两条独立任务和已有结果。正式客服验收另设带出处／条件／版本的中文政策库与独立可答、需澄清、库内无依据、域外问题；现有 dev 分数不改称 test，也不归并成客服正确率。如果用户希望“模型生成回答”，需新增独立生成模块及证据回答数据，明确与检索器的责任。

## 2. 测试冻结入口没有强制落实“全套五方法＋独立审计”

**已证实的实现缺口：**

- `experiments/stage2/esci-evaluation-plan-v2.json` 预定 5 个方法，要求全套配置、检查点、输入编码和实现身份冻结后再开测。
- `ml/faq_ml/freeze_product_suite.py:12` 可逐一核对预注册配置并生成整套 manifest。
- 但 `ml/faq_ml/product_ranking.py:346` 的 `--evaluate-sealed` 路径仅检查当前 run 的 `result.json` 与 `evaluation-freeze.json`，到第 361 行就读取 sealed 数据。它没有先验证全套 manifest、预注册的 5 项均完成或独立审计通过回执。因此从 CLI 单独冻结一项即可绕开“所有方法完成后再开测”的过程约束。
- 本次读取时，random-negative run 只有初始化／训练审计文件，未见 `result.json` 或 `history.json`；没有找到整套 freeze manifest 或任何单 run freeze 文件。不能据此判断训练失败或停止，只能记为“未见完成证据”。

**建议：** 在读取 sealed 文件之前加整套门槛：计划哈希、所有 5 项配置／检查点／编码器／实现哈希、随机负例采样审计和独立审计回执均有效才允许。保持单次结果不可覆盖。它是代码门槛不足，不是已经发生测试泄漏的证据。

## 3. 难负例已做到词面层，教师蒸馏仍未实现

**已证实：**

- 中文 FAQ：`train_retrieval.py:233` 只取本 batch 的正例文档作为候选，`retrieval_models.py:136` 为多正例 InfoNCE；截断后相同 token 输入合并为正例。未看到显式难负例挖掘阶段。
- 商品：`product_ranking.py:491` 只在当前训练查询的人工 E／I 标签中取样；S／C 和跨查询未标注商品不充当负例，这是正确的边界。
- `product_ranking.py:511` 的 hard 分数是词项交集／长度归一化，第 573 行取前 4 个 I；它是词面难负例，不是神经教师重排或知识蒸馏。
- 本次在训练模块中未找到教师打分产物、KL／排序蒸馏损失或实际蒸馏配置。Qwen 配置 `configs/qwen-lora.initial.json` 自标 `proposed-not-trained`，revision 和 dataset 为空。

**建议：** 先完成当前 hard-vs-random 受控对照；下一版再做“训练分区召回候选→教师离线打分→等价答案／条件冲突筛选→蒸馏训练”。教师不能用测试问法或标签挖负例。商品部分相关标签与未知相关性继续区别处理。报告把当前进展准确称为“词面难负例训练”。

## 4. 现有比较是方案比较，不能单独归因于预训练或网络结构

**已证实：**

- 配置均 seed=42，尚无多训练种子结果。
- WebFAQ：scratch 3 epoch×8,192/16=1,536 optimizer steps；BGE 2 epoch×8,192/16=1,024 steps。配置分别见 `configs/scratch-modern-webfaq-expanded-s42.json:19`、`configs/bge-finetune-webfaq-expanded-s42.json:16`。
- ESCI：scratch 3 epoch、BGE 2 epoch，batch=4，训练审计都为 4,096 eligible query，即 3,072 vs 2,048 steps；tokenizer、池化、结构和参数量也不同。
- 商品 scratch 的开发 nDCG@10 从 0.581808 到 0.589450，BM25 为 0.686540。证据：`experiments/stage2/runs/scratch-modern-esci-us-s42/result.json:11`、第 23 行、`experiments/stage2/runs/bm25-word-esci-us-s42/result.json`。这说明当前从零路线收益小，不能仅据它断言“模型太小”或“从零训练无效”。
- hard-vs-random 两份 BGE 配置除 run identity 和 `negative_sampling` 外一致，是合理消融。正例采样使用独立负例 RNG；`audit_product_sampling.py` 的 hard trace 是根据历史采样器重建，并非当时记录，文档已经说明这一点。

**建议：** 主表允许以实际资源预算比较方案，但同时公开训练步数、样本／token 暴露量、时长和参数。若要论证预训练作用，另设同一 BGE 结构／tokenizer 的随机初始化对照；若要论证蒸馏，控制学生结构与训练预算。固定最终配置后至少做多个种子，查询 bootstrap 不能代替训练种子方差。

## 5. 回答／澄清／拒答目前是工程规则，不能作为校准模型成果

**已证实：**

- `backend/src/main/java/edu/course/faq/chat/ChatService.java:154` 明确是 development guard，第 155 行以 BM25 score<1.0 拒答。
- 第 166 行只对 `refund-status` 加词串判断，第 175 行触发固定追问；这是退款状态的特定规则，不是学得的通用澄清策略。
- `ml/faq_ml/inference_worker.py:117` 与模型注册表均 `calibrated=false`。
- 未见校准集、拟合产物、阈值选择记录、可靠性图或选择性风险评估。

**建议：** 首先构建独立的决策开发／校准集：可答、缺条件、库内无依据、域外，避免只拿易识别离题句训练。冻结检索器后拟合证据充分性／动作判别或校准模型，仅在校准集选阈值；正式测试报告动作 Macro-F1、澄清成功率、错误承诺率及覆盖率—风险。预先决定是否使用独立 calibration 分区，避免小 dev 同时承担过多调参任务。

## 6. 扩大训练前先补商品训练的可靠恢复和运行追踪

**已证实：**

- 中文 `train_retrieval.py:107` 已检查 resume 配置／数据一致，保存 optimizer 与 CPU/CUDA RNG，可在 epoch 边界恢复。
- 商品 `product_ranking.py:616` 虽保存 `last-checkpoint.pt`，但不保存 RNG，`main():669` 只提供 config、freeze、evaluate-sealed，没有 resume。
- 训练结果文件缺失并不能区分“仍运行、失败、取消”；商品当前 random run 正处在这种仅有初始化产物的可观察状态。

**建议：** 大批量训练前补商品 epoch-boundary resume、模型／optimizer／scheduler（如引入）／RNG／历史／最佳 checkpoint 状态，恢复时核验数据与代码身份。保存 run started/running/completed/failed 状态及错误，不通过文件名猜测是否完成。此处是可靠性补齐建议，不应为了此审查中断正在运行的训练。

## 建议与开发对话讨论的顺序

1. 当前 random-negative ablation 是仍在运行还是已中断？给出运行记录／完成文件后再确认全套冻结。
2. 能否把整套冻结与独立审计作为 `--evaluate-sealed` 的程序入口要求，而不只依赖人工流程？
3. 下一阶段主目标是否冻结为“中文政策 FAQ＋条件难负例／蒸馏＋可校准决策”，将英文商品排序单独保留？
4. 请提交一张训练矩阵：数据版本、教师／学生、初始化、负例策略、budget、seed、选择指标、停止条件、校准分区。先审核矩阵再增加训练集和模型。
5. 如新增生成式小模型，明确是另一个实验分支，不把当前 LlamaModel 检索编码器称为已训练的语言生成模型。

本审查没有运行原始封存测试、没有更改预注册方案，也没有对测试分数作任何判断。状态以审查时可见产物为准，目标对话继续运行后应复核。

## 附录：现在解封还是先补关键方法？

**建议先小幅修订预注册，再一次解封；不要此刻关闭，也不要等待所有跨任务扩展。** 至少先加入 3 个训练种子；同一 ESCI 榜上计划比较的教师蒸馏，应在本次解封前完成可行性验证并明确是否纳入。中文 FAQ 校准、中文新政策评测与生成式回答属于不同任务，应另建数据协议与测试，不应让它们无限期阻塞 ESCI。

补充实测资源（结果 JSON）：RTX 4060 Laptop GPU，8,188 MiB 总显存；BGE 商品单 run 总计 749.54 s、纯训练 619.44 s、峰值分配 2,339 MiB；scratch 商品单 run 总计 832.49 s、纯训练 709.75 s、峰值 1,954 MiB。当前 hard、random、scratch 各补 2 个种子，按已有速度顺序约 78 分钟，加上调度与审计会更久。这是估计，不是已执行时间。中文 BGE／scratch 单 run 总计约 3.16／6.13 分钟。相比再引入大型新数据，先补多种子更容易形成可信结论。

补查时 random-negative run 已出现第 1 epoch 的 history，仍未见最终 result；其开发 nDCG@10=0.744285，暂高于 hard run 的已选 0.738534。不能据单轮开发分数下最终结论，但必须保留“词面 hard 未必优于随机”的可能。当前 GPU 利用率 100%，不建议并行开启另一训练或教师探针。

执行优先级：

1. 等现有 random run 正常完成，做正例采样／代码身份审计，修复全套冻结 gate。若遇错误先恢复，不因相对分数低而舍弃方法。
2. 建新的预注册修订，保留 v2 和修订理由；在不接触 sealed 内容的前提下固定 seed 集合（例如 42/43/44）、每方法预算、开发集选模规则和主要对比。BM25 和 frozen 无需为了形式重复确定性训练。
3. 教师蒸馏先用固定的训练查询小样本做离线打分探针：锁 revision、测显存和每候选对吞吐、检查教师标签冲突与可行性。教师不是再开一个并行全参训练。学生、候选／负例集合、训练步数与 supervised 对照保持一致，主要新增变量为蒸馏信号。如果预计要在当前 ESCI 最终榜展示蒸馏优势，就将它及种子纳入后再开 test；若仅用于下一阶段中文 FAQ，ESCI 可在多种子闭环后结束。
4. 同一时点冻结所有本轮模型及选择规则，一次性生成各 run 测试结果。报告每 seed、均值／标准差和预定成对差值；查询 bootstrap 与种子波动分别解释，不选最高 seed 作为代表。
5. 如因明确截止日期必须立即关闭基线阶段，也可以冻结五方法后开测，但报告只能称单种子基线阶段。后续蒸馏使用新的独立评测或外部固定基准，不能一边依据已见 test 表现调整模型一边声称原 test 从未参与决策。

校准不能直接塞入现有 ESCI：manifest 中本地 dev/test 全有 E 候选，目标是候选排序，不是“知识库有无答案”。应单独收集中文政策可答／缺条件／库内无依据／域外标签，冻结检索器后在独立校准分区选决策阈值。当前 256 条 ESCI holdout 也不能代替客服可靠性验收。
