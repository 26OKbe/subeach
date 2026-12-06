# 扩量训练与真实商品实验：独立评测协议与审查

审查日期：2026-12-07。审查任务只读数据准备、训练实现和运行产物；独立脚本及结果写入 `work/review/`。本文件先于本轮 ESCI 结果制定协议，后续实际核验写在末尾，不能把计划当作完成。当前网页和模型 worker 保持运行；本任务没有部署云端。

**最新研究修订**：正式v3已确定为11个ESCI运行：hard-I、random-I、scratch各42/43/44三种子，加BM25与frozen各一次；教师两次train-only探针已完成，本轮不纳入确认性模型榜，蒸馏留作下一阶段中文任务。当前继续完成新增6个训练运行，尚无本地holdout评测。监督与主任务把较重的suite/receipt流程收缩为单run关键数据、配置、tokenizer、checkpoint核验及测试防覆盖；审查清单只是证据。下文v2五方法流程与v3待决草案是历史记录，不能作为当前强制审批依据。

## 1. 任务边界与数据选择

| 实验 | 数据与用途 | 固定评估对象 | 不能推导的结论 |
| --- | --- | --- | --- |
| WebFAQ expanded v1 | 发布的中文通用 FAQ 问答对；官方 train 的新子集 | 512 个本地开发问题对同一 12,000 条 answer-only 全库排序 | 不是电商专用、真实订单客服日志、独立测试或旧 probe 同库提升 |
| ESCI US local v1 | Amazon 发布的真实英文搜索词、商品信息和人工 E/S/C/I 相关性；官方 small_version/train 再划分 | 每个查询固定的全部已标注候选，进行候选重排 | 不是全商品库召回准确率、中文客服正确率或官方排行榜成绩 |
| C-MTEB EcomRetrieval | 中文商品检索的外部基准候选 | 若采用，保持官方测试问题、qrels 和候选库 | 不能取其 test 微调再称外部泛化，也不能把商品检索当成退换货问答 |

ESCI 官方仓库声明 Apache-2.0；记录 revision `7916cdf6ab75a462e77f20ab40428a10923998d5`、LICENSE/NOTICE 和下载文件哈希，保留来源与署名。商品文本是发布数据快照，不代表实时价格、库存或店铺售后政策。只使用发布数据，不自行抓取客户私人对话。[官方仓库](https://github.com/amazon-science/esci-data)

ESCI 的 E 表示满足查询主要规格，S 表示功能替代，C 表示配套商品，I 表示无关或违反关键条件。论文任务给定每个查询的候选表，相关性 gain 为 E=1、S=0.1、C=0.01、I=0；输入不是完整目录的穷尽相关性标注。项目采用 nDCG@10，另报完整候选列表 nDCG，不能混淆截断指标。[数据集论文，第 3.1 节](https://arxiv.org/html/2206.06588v1#S3.SS1)

C-MTEB 官方清单把 EcomRetrieval 归于 Alibaba 商品搜索，测试查询为 1,000 条；上游 Multi-CPR 提供电商/视频/医疗的训练和开发材料。所查 HF 数据卡内容很少，上游仓库首页未列明确 LICENSE，**尚未充分核验数据使用许可**，因此本轮不把它默认为可再分发训练集。它可作为下一轮确认许可与预训练重叠风险后的中文外部测试候选。[C-MTEB 清单](https://github.com/FlagOpen/FlagEmbedding/tree/master/research/C_MTEB)、[Multi-CPR 官方仓库](https://github.com/Alibaba-NLP/Multi-CPR)、[EcomRetrieval 数据卡](https://huggingface.co/datasets/C-MTEB/EcomRetrieval)

## 2. 数据冻结和隔离

### WebFAQ

- 已有 probe 数据和结果保留；新集使用不同目录、数据 ID、run ID 和注册表。
- 只使用官方 train queries/qrels；按标准化问题/答案的连通分量去重，排除旧 probe 的全部 3,000 个分量。
- 目标 8,192 train、512 validation、12,000 candidate；新集没有 test。seed 为 20261208。
- scratch 重新随机初始化，词表仅来自新 train 问题与 train 正例答案；不能迁移旧字符词表索引下的权重。BGE frozen/FT 使用相同预训练模型 revision。
- 重复组只代表词面精确关系，不宣称按网站、会话或语义同义簇隔离。

### ESCI

- 来源仅 official `split=train`、`small_version=1`、`product_locale=us`。商品连接键使用 `(product_locale, product_id)`；不可只按 ASIN 跨语言连接。
- 首轮采用 **query-disjoint、warm-product**：标准化相同 query 不能跨 train/dev/test；商品可跨分区，这是新问题查询已知商品的设定。报告重复商品和相同标题数量，不能声称 cold-product 泛化。
- 商品规格数字、单位、型号、否定词和变体不能在清洗中删除。标准化标题只用于审计，不把不同容量/颜色/型号自动视为同商品。当前无权威 parent-ASIN 变体关系时，不能宣称所有商品变体完全隔离。
- 固定目标 4,096 train、256 dev；建议另外 256 个 query 组作为本地封存 test，独立文件，不交给训练加载器。若实际只生成 train/dev，结果一律标记开发验证，不能改名 test。
- 每个 query 保留完整 E/S/C/I 候选集合与发布标签；多条 E 使用 `positive_ids`。不把未标注 query-product 组合推定为 I。
- 为 E-vs-I 训练选择有 E 且有 I 的查询时，必须记录筛除数量/条件；这会改变训练分布。验证若含无 E 查询，其 graded nDCG 仍有效；Exact 指标单独报告可评价查询数。若数据准备也过滤验证，则明确为 E-positive 子集，不能暗示代表全部 ESCI。
- 数据哈希与配置冻结后再训练；上游官方 test 不参与抽样、词表、负例挖掘、模型选择或阈值调整。独立审计可检查本地封存文件哈希、ID 与分区元数据，但不能向训练流程提供测试标签。

## 3. 共同比较口径

| 方法 | 训练先验与作用 | 必须一致的条件 |
| --- | --- | --- |
| BM25 | 无梯度训练，词面基线 | 同 query/candidate/字段；英文使用词级 token 化；冻结 k1/b 或只在 dev 选择 |
| Scratch modern Transformer | 随机初始化，RoPE/RMSNorm/SwiGLU/GQA 双编码器；保留 epoch 0 | 同数据、字段、最大长度、评估表；训练词表、实际参数量和 token 截断率独立记录 |
| BGE frozen | 同语言预训练编码器，无梯度更新 | 英文 ESCI 应采用英文或多语模型，不用中文模型充当同等英文强基线 |
| BGE domain FT | 从 frozen 的同一个预训练 revision 全参数微调 | 同 tokenizer、池化、L2、query 指令、候选输入；选 epoch 规则提前固定 |

架构和词表不同的 scratch 与 BGE 是工程路线比较，差异不能全部归因于预训练。需要研究单独预训练因素时，再加同 BGE 结构的随机初始化对照。中文 BGE 在英文商品上的迁移结果若保留，只能另列诊断。

WebFAQ 当前预算：scratch seed42、batch16、max_length192、lr3e-5、3 epoch；BGE FT 同 batch/长度、lr2e-5、2 epoch。训练更新数并不相同，必须报告 query exposures、optimizer steps、wall time、峰值显存、真实参数量；不能声称严格等计算预算。首轮不做结果导向的无限调参。若失败，保留原 run 后用新 run ID 做 dev 优化，优化次数计入报告。

正式比较配置冻结后建议 seeds 42/43/44，报告均值、标准差与每种子结果；当前单种子只能作开发性结果。按 query 做 paired bootstrap 可量化开发样本不确定性，但不能替代未见测试或训练多种子。

## 4. 训练损失与假负例

WebFAQ 继续使用 train 内批内对比；实际截断 token 序列相同的答案作多正例 mask，记录截断与重复输入审计。

ESCI 第一轮建议查询内多正例对比：`loss(q) = logsumexp(score(E ∪ I)/T) − logsumexp(score(E)/T)`。E、I 均必须来自当前 query 的发布标注。S/C 和未标注项不进入此二分类对比分母；该目标只优化 E-vs-I，不声称学会 S/C 细粒度排序。若抽样 I，固定规则、数量和 seed，并记录每条查询可用 I 数量。

批中另一个查询的正例商品，可能是当前查询的 E/S/C 或未标注项；仅按 `positive_id` 相等或输入相等屏蔽不足以保证安全。若实现批内矩阵，应逐行按当前 query qrels 构造有效 E/I mask，unknown 必须屏蔽。多 E 分子不能只保留第一条；文档 token 相同但标注冲突时，应审计并排除不可区分的负例。

后续可比较等级排序目标或教师蒸馏，但这些是单独的新实验。商品属性条件负例、多正例与等级标注保护、蒸馏和置信度策略的组合可以作为应用改进；需要消融证明，不能把 RoPE 等现成结构包装为原创算法。

## 5. 指标冻结

### 商品候选重排

同 query 的所有模型获得完全相同的已标注候选 ID，原始标签和输入字段。首先按 score 降序、doc ID 升序稳定排序。主指标为 macro query-average `graded_ndcg@10`，另报 `graded_ndcg_full`：

`DCG@k = Σ gain(label_rank_i) / log2(i+1)`，`nDCG@k = DCG@k / IDCG@k`；gain 直接使用 `{E:1, S:0.1, C:0.01, I:0}`，**不再对 gain 使用 `2^gain−1`**。IDCG 从完整候选标签排序后取 k，不能只用检索到的相关项当分母。

辅助指标：`Hit_E@k` 为是否命中任何 E；`Recall_E@k = 命中的不同E数 / 候选中的全部E数`；`MRR_E@10` 为第一条 E 的倒数排名。多 E 时 Recall 与 Hit 不相等。无 E 的查询计数独立报告，辅助 Exact 指标不得隐式除零或不说明地剔除。没有任何 non-I 的异常 query 应在准备阶段显式报错或单列，不能被当作满分。

记录每个分区候选数 min/mean/median/max、E/S/C/I 数量、多 E 比例、无 E 查询数、候选商品总数/缺失字段、截断率。保存 query ID、完整候选排名与预测分数，独立脚本应能够重算指标。候选不足 k 时，按实际长度截断，不能补假商品。

全库检索可另作探索，但对未知标签只能注明 unjudged，不能把所有未标注商品一律判错后宣传“全库准确率”。候选重排与 WebFAQ 全库检索分别成表，不合并一个排名。

### FAQ

相同 12,000 候选、相同 512 dev queries；MRR@10 作为 epoch 选择指标，Hit/Recall@1/5/10 与二值 nDCG@10 辅助。发布单正例意味着当前 Hit=Recall，但不证明其他答案绝不相关。WebFAQ 与商品数据不能互相替代客服回答/澄清/拒答评测。

## 6. 测试解封规则与评分材料

本地 dev 可用于 epoch、学习率和阈值选择。最终测试解封前应保存：数据输入/输出哈希、固定方法清单、种子与所有 run ID、checkpoint 哈希、输入模板、指标脚本版本、候选协议与阈值；测试只用于一次最终比较。看过测试错误后继续修改的模型需要新的未见测试或明确承认测试已被开发使用。不能因成绩不佳重抽测试或删失败模型。

按原评分标准：选题以可核验的电商检索问答为主；数据部分展示真实来源/标签/隔离证据；实现部分展示 scratch 和预训练微调结构；优化部分同时保存失败与改进；对比部分给同协议指标/曲线/错误案例；demo 展示真实商品快照、模型切换与真实 benchmark；创新点只写已实现且有消融支持的应用改进。当前商品检索训练不能单独证明售后问答、订单处理或大模型生成能力。

## 7. 实际审计结果

以下均来自本审查任务实际运行的独立脚本，不依赖训练日志口头描述。尚未运行任何官方或本地封存测试的模型评分。

### 7.1 WebFAQ 扩量数据

`work/review/audit_expanded.py` 输出 `work/review/webfaq-expanded-audit.json`：

| 检查 | 实际结果 |
| --- | --- |
| train / validation / corpus | 8,192 / 512 / 12,000 |
| 原始与处理文件 SHA256 | 全部与 manifest 一致 |
| 官方 train 问答关系 | 所有训练/验证 pair 可追溯；官方 test 未读取 |
| train/dev ID、group、标准化问题/正例交集 | 全为 0 |
| 与旧 probe 重复分量交集 | 独立重建官方 train 连通分量后为 0 |
| train/dev 问题二元字符 Jaccard ≥0.75 | 0 对；不是语义无泄漏证明 |
| train-only 字符词表 | 5,050 字符，另 4 个特殊 ID |
| max_length192 答案截断 | train 889/8192（10.85%）；dev 65/512（12.70%） |
| dev 未知字符率 | 问题 0.213%；正例答案 0.134% |
| 相同截断候选输入 | 0 组 |

corpus SHA256：`58c73361c6a962d23933a794e3f1c4fbe22f328474fcf8f8f56ef2f4472ed602`；queries SHA256：`ede960ce76f98016e03a9a23c88d535a019c8a02b1f1779c5e756a573aa330bc`。

### 7.2 ESCI 数据与分区

`work/review/audit_esci.py` 输出 `work/review/esci-data-audit.json`。它独立读取原始 parquet 的 US/small/train 谓词并逐项重建所选 query 的 E/S/C/I 候选，未计算封存测试分数；封存文件只核验哈希与 ID/group 元数据。

| 检查 | 实际结果 |
| --- | --- |
| train / dev / sealed local test | 4,096 / 256 / 256 |
| 商品快照总数 / demo 商品 | 93,886 / 500 |
| 原始、输出、额外文件哈希 | 全部匹配 |
| 训练/验证 schema 异常或与发布标签不一致 | 0 / 0 |
| train/dev、train/seal、dev/seal query group 交集 | 0 / 0 / 0 |
| train/dev 共享商品 / 标准化标题 | 527 / 557；符合 warm-product 设定 |
| train 候选 min / mean / median / max | 8 / 22.3208 / 16 / 109 |
| dev 候选 min / mean / median / max | 8 / 19.5664 / 16 / 48 |
| train / dev 候选数 >40 的 query 组 | 142 / 6 |
| train / dev 合并多个原 query_id 的组 | 1 / 0 |
| train / dev 多 E 查询 | 3,765 / 236 |
| train / dev 无 E 查询 | 0 / 0；评测代码仍支持无 E 情况 |
| 商品同标准化标题 | 478 组，1,072 条商品；不等于同规格变体 |
| 缺品牌 / 颜色 / 描述 | 4,989 / 30,831 / 45,390 |

**候选数的发布文件事实优先于概述**：实际 dev 的 6 个 >40 候选查询都只有一个原 query_id，候选数超 40 并非本地合并引起。保留全部发布候选，不硬截到 40；不能把论文所述上限直接写成当前文件的校验事实。

| 标签 | train | dev |
| --- | ---: | ---: |
| E | 36,905 | 2,161 |
| S | 25,778 | 1,743 |
| C | 3,845 | 213 |
| I | 24,898 | 892 |

corpus SHA256：`35cb49801b7e5b75b7a1ec67df6ac4201b649eb291dfd9bb87b40409b67548f0`；queries SHA256：`7b839b48985190d94885f295b2213da2aef70069e9c55fcd82c61a5f86e67215`。

### 7.3 指标与训练源码

已只读检查 `ml/faq_ml/product_ranking.py`：每 query 的 sampled E/I mask 不会把另一个 query 的未标注商品当负例；多 E 列表保留，训练实际最多采样 4 个 E 和 4 个 I，这是第 4 节全集分子的采样近似。词面难负例也仅从当前 query 已标注 I 中选。训练词表只读 train 查询和 train 已标注商品，不使用 dev/test 查询。

`work/review/audit_product_metrics.py` 使用手算的多 E、无 E、E 位于第 11 名和 BM25 同分案例，10 项断言全部通过。验证了线性 gain、top10 与全列表区别、Exact 指标分母和按 doc ID 稳定排序；不是测试集实验结果。

首次源码检查还发现：封存文件哈希在 manifest 的 `additional_sha256`，初版 loader 却从 `output_sha256` 读取；封存入口还缺少配置/数据/检查点冻结身份校验。两项已通知训练子任务修复，最终状态以之后复核为准；普通 train/dev 流程不受该封存入口问题影响。

### 7.4 英语编码器与封存前修复

`work/review/audit_bge_english.py` 的 CPU 探针已实际通过 15 项核验：英语模型 revision `5c38ec7c405ec4b44b94cc5a9bb96e735b38267a`，下载清单文件哈希一致；frozen/FT 的模型、tokenizer、query 指令、最大长度和候选协议一致。实际 `BertTokenizerFast`、CLS token ID 101、CLS 池化、两路 L2、输出 384 维，共 33,360,000 参数。没有误用中文 BGE 的 512 维；该探针未访问测试数据、未占 GPU。

层数也不能混用：实际导出 `artifacts/bge-frozen-webfaq-expanded-s42/backbone/config.json` 与官方配置都为中文 BGE **4层/hidden512/FF2048/8heads**（23,953,920参数）；英语 BGE 为 **12层/hidden384/FF1536/12heads**；Scratch 才是6层/hidden512。训练协作消息中一次“中文6层”的口误已核查纠正，配置和原始结果没有因此变更。[中文官方配置](https://huggingface.co/BAAI/bge-small-zh-v1.5/raw/main/config.json)、[英语官方配置](https://huggingface.co/BAAI/bge-small-en-v1.5/raw/main/config.json)

封存入口哈希键和 config/data/checkpoint/implementation 身份验证已复核修正。另提醒训练子任务将 scratch 的 `vocabulary.json` 与 BGE 的 tokenizer 文件哈希纳入冻结，避免权重不变但输入编码改变。UI 的 500 条商品抽样后来更新为训练商品中的确定性随机样本；训练 corpus、query 与 sealed 文件哈希不变，UI demo 元数据不能改变训练实验身份。

### 7.5 历史 v2：五路单种子测试与置信区间计划

本节记录早先的五路计划，尚未据此打开测试；后续三种子与教师范围决定见7.7。它不是当前强制审批门槛。

在任何本地 holdout 模型结果生成前，主任务确认本轮最终比较清单如下；所有配置、检查点和评测代码冻结后，才一次性解封 256 条 local holdout。它来自官方 train 的独立 query 分区，**不是 ESCI 官方 test**。WebFAQ 仍没有本轮 test。

1. `bm25-word-esci-us-s42`
2. `bge-en-frozen-esci-us-s42`
3. `bge-en-finetune-esci-us-s42`：词面难 I
4. `bge-en-random-neg-esci-us-s42`：随机已标注 I，其他预算相同
5. `scratch-modern-esci-us-s42`

在同一批 holdout query 上，预定报告两个差值：难 I FT − frozen，以及难 I FT − 随机 I FT，指标为线性 gain nDCG@10。`work/review/audit_product_holdout.py` 使用固定 seed 20261207、5,000 次按 query 成对有放回 bootstrap，给出 percentile 95% 区间。区间包含 0 时明确报告本地样本下证据不足；不因结果改变模型或选择新的方法。CI 只估计查询采样不确定性，不代替多训练种子；本轮训练 seed 仅 42。

本地分区审计只核查本项目新增训练的数据隔离；没有逐条审计上游 BGE 预训练语料，不能进一步声称所有 holdout 内容对预训练模型也从未出现。frozen 与 FT 使用相同上游权重，适配对照的解释应保持在此前提内。

`work/review/audit_product_freeze.py` 只检查冻结元数据、文件和检查点哈希，不读取测试标签或分数；holdout 审计脚本必须等全部五个已冻结 run 的 test result/predictions 存在才进入评分重算。不得因某模型表现差而停止记录它的最终测试。

### 7.6 商品 Scratch 的测试前 BPE 修订

本轮在商品 Scratch 启动前审查发现：同为 max_length192，原字符方案会截断 4,411/4,993（88.34%）的 dev 商品，英语 BGE WordPiece 则为 2,708/4,993（54.24%）。主任务据此要求在 Scratch 尚未训练、holdout 尚未解封时改成 train-only ByteLevel-BPE8000，保留网络、训练样本、epoch、lr 和 seed。旧 WebFAQ 字符模型及结果不变。

修订存于 `experiments/stage2/esci-evaluation-plan-v2.json`，旧计划独立副本为 `work/review/esci-evaluation-plan-before-tokenizer-amendment.json`，旧 SHA256 `1b3fa825f54d9231e2aa739030b9de91d00947d999a2ddfd3ac9e2acb8c26754`。这属于测试前实现改进，不能描述成原字符模型的同设置结果。

`work/review/audit_product_bpe.py` 已实际完成 CPU 审计：

| 检查 | 实际结果 |
| --- | --- |
| BPE 训练文本来源 | 4,096 train queries + 84,818 个 train 已标注候选商品；来源代码与元数据一致 |
| 词表、特殊 ID | 8,000；PAD/UNK/BOS/EOS=0/1/2/3 |
| 长度和池化 | 正文最多190 BPE tokens，加BOS/EOS总192；按序列长度构造mask，末有效token池化 |
| 输出与实际参数量 | 512维、L2；21,010,944参数 |
| BPE dev 商品截断 | 2,978/4,993=59.64%；比字符方案减轻，但仍不等同BGE的54.24% |
| BPE train 商品截断估计 | 固定抽样1024条，596条=58.20%；不是全量统计 |
| 查询截断 / 所查未知token | 0 / 0 |
| 字面 `[PAD]` 边界 | CPU独立手算mask/池化结果一致；已修复按token ID 判断padding导致的潜在错位 |

tokenizer SHA256 为 `9adad9580c1f75395560e822e0e06bc6a261128ea825f5060384a0fe47ca905a`。独立报告 `work/review/product-bpe-audit.json` 的9项检查均通过。前述字符商品截断统计保留为修订动机，不能填入最终BPE模型的输入统计。

词面难 I 与随机 I 的负例采样使用独立随机数流，使两者的查询顺序和 E 正例采样不因抽负例消耗随机数而改变。早期 BGE 运行未保存启动时完整源码快照，不能事后补称已有；最终冻结哈希明确代表最终评测实现，并保留后续兼容扩展说明。

### 7.7 三种子扩展与审查流程收缩

监督讨论后保留所有seed42结果，增加hard-I、random-I、scratch的seed43/44，共11个基础商品run（BM25与frozen各一次）。正式计划为`experiments/stage2/esci-evaluation-plan-v3.json`，记录11份配置SHA，状态final仅表示研究设置确定，不表示训练与测试全部完成。教师取舍见7.9；旧v3待决草案另存`work/review/v3-matrix-draft-before-teacher-decision.json`。三种子用于衡量训练稳定性，不是解封的仪式性条件。

每方法报告各seed、算术均值及样本标准差（ddof=1）；对hard-I−random-I按相同seed配对，对hard-I−frozen使用同一冻结基线。不得选最高seed隐去其余结果。按query成对bootstrap只反映给定模型的查询抽样不确定性，不能改名为训练种子置信区间；3个seed的样本标准差也不等于95%区间。

监督方与主任务随后主动收缩原先suite全集+独立receipt的要求：矩阵、哈希、独立审查用于证据记录，不构成额外人工批准流程。实际保护集中在单run关键数据/配置/tokenizer/checkpoint身份、仅用dev选模型、test结果防覆盖与执行记录。未出现测试泄漏；旧问题仅相对于先前自定v2流程，不宜扩大为普遍科学缺陷。历史严格审查原型`ml/faq_ml/audit_evaluation_suite.py`未投入运行、未发任何receipt，保留为历史，不得称开测必需。

当前测试暂未评估，等待固定矩阵的新增训练结束；不是在等待审查者审批。新训练与评测状态以后续实际文件为准。采样沿用原先`seed+epoch`规则，邻接seed不同epoch可能共享查询顺序；保持已运行协议，不事后改种子。报告的是这三个固定训练seed的观察波动，不声称样本标准差是总体置信区间。

隔离时间线的“未开测”指没有模型测试评分、没有根据保留测试调参，不指文件字节从未被结构检查读取。早期`audit_esci.py`曾读取sealed行并用正则提取ID/来源组核对跨区重叠，没有将问题或相关性标签用于训练/选择。后续v3开发审计不打开sealed文件；未来只在全部已保存测试输出完成后作一次独立结果复算。

### 7.8 Qwen3教师资源探针的独立输入审计

主任务在固定revision `e61197ed45024b0ed8a2d74b80b4d909f1255473` 的Qwen3-Reranker-0.6B上运行训练分区探针：128个query，seed20261207，全部已标注候选，batch2/max_length384，GPU内存上限0.42、CPU4线程、20分钟软时间上限。标签仅在输出后用于E/I一致性统计，不加入提示词。此时尚无学生蒸馏成果。

独立CPU脚本`work/review/audit_teacher_probe.py`复现抽样和分词，11项检查全部通过：128条全为train、2812个已判候选对、2800个去重商品；输入查询没有截断，商品对有1028/2812（36.56%）截断；提示模板共64token，商品剩余预算308–319token，全部输入不超过384。数据与配置SHA一致，没有读取sealed文件。

打分使用最后一个有效位置的`logit(yes)-logit(no)`；yes/no分别为9693/2152，均为单token。该差值经sigmoid等价于二类yes-softmax并保持排序，与[Qwen官方使用说明](https://huggingface.co/Qwen/Qwen3-Reranker-0.6B)一致；它不是客服回答正确率或校准置信度。商品指令为本地固定任务指令，未声称原样复现官方benchmark。

实际吞吐可用于估计同一batch/长度/硬件的离线打分时间，不能推导学生训练成本。时间在batch之间检查，含加载和预热，不是强制结束进程的精确deadline。若截在query中途，E/I统计只是已观测候选对的部分结果，需要和完整query数量一起解释；不能拿不完整样本宣称教师整体质量。

### 7.9 两次教师探针结果与最终范围取舍

两次探针均完成相同128条训练query的全部2812个标注候选对。`work/review/audit_teacher_outputs.py`独立重算查询抽样、标签/候选完整性、分数有效性、E/I一致性与吞吐，每次11项检查通过；没有运行模型或读取sealed数据。

| 设置 | 实际打分速度（对/秒） | 峰值已分配显存（MiB） | 进程资源时段（秒） | 查询平均E高于I比例（并列计0.5） |
| --- | ---: | ---: | ---: | ---: |
| batch2 / max384 | 32.6324 | 1170.11 | 101.032 | 0.779848 |
| batch8 / max384 | 31.2719 | 1241.49 | 108.218 | 0.779805 |

batch8没有带来实测吞吐提升。两次logit差的平均绝对值0.01008、最大0.0625，符合不同FP16批处理可能产生数值差异的边界，不声称逐位相等。这些是训练分区资源与标签一致性探针，不是独立泛化成绩或已完成蒸馏。

教师能在本机显存内运行。对全训练集61803个E/I对，按batch2探针外推打分约31.57分钟；三seed学生训练另估35–40分钟，总增加约70分钟，均非实际完成时长。主任务在查看任何holdout结果之前确定本轮优先完成11路稳定性闭环；教师与学生蒸馏不进入本轮确认性榜，下一阶段中文T2Ranking仅作为计划方向，需另核验数据/许可/划分与任务适配。不是因硬件不可运行而放弃，也未据测试分数删选方法。

可提交汇总入口为`ml/faq_ml/summarize_product_seeds.py`，独立集合为`experiments/benchmarks/collections/esci-us-multiseed.json`。保留各run原始行并追加方法汇总；不足全部声明seed时均值/SD为null。独立复算`work/review/audit_product_v3.py`默认只审开发结果；未来全部已保存本地测试产物就绪后才用`--heldout`重算指标和预定逐seed、两个差值的query bootstrap，脚本不触发模型推理或评测。

### 7.10 新增seed的开发里程碑与初始化回退

在8个运行完成、另3个seed44训练待完成的里程碑，独立重算全部8份dev预测通过，未打开任何sealed内容。hard-I seed43选择epoch1，dev nDCG@10为0.7406729372；random-I seed43也选择epoch1，为0.7463864344。两者每轮实际正例采样轨迹SHA相同，随机I改动不改变正例次序。

Scratch seed43确实执行全部3轮，但按既定dev选择规则回退epoch0：初始化nDCG@10为0.6017463675，末轮为0.5973980199。该运行不是训练提升；所选检查点仍是随机初始化权重。完整训练历史、末轮权重和实际训练花费均保留，不能为了展示训练成功而删掉初始化候选或改选末轮。公开集合为该行追加“验证回退初始化”，主表命名为允许开发回退初始化的Scratch方案，逐seed列出选中epoch。

以上为已完成开发结果的里程碑记录，完整三seed均值、样本SD与确认性测试结论等待11路实际产物；不得用当前子集代替完整矩阵。可提交报告/审计源码位于`docs/report/`，最终模板套版与新版subeach录屏以实际可用内容为准。

### 7.11 完整11路开发与本地测试结果

后续全部11路均完成固定开发选择与单次本地保留测试，执行记录为`experiments/stage2/esci-v3-test-execution.json`。训练子任务确认无失败、重试或测试后改选；独立`docs/report/audit_product_results.py`先完成11路dev复算，待全部test文件就绪后再执行`--heldout`，11路完整候选身份、标签、分数排序、指标、配置/数据身份和选epoch全部通过。Scratch43的selected预测与初始预测SHA相同，best-model与epoch0权重SHA相同，回退事实有原始产物支持。

| 方法 | 开发nDCG@10 mean±sampleSD | 本地测试nDCG@10 mean±sampleSD |
| --- | ---: | ---: |
| BM25，一次 | 0.686540 | 0.694565 |
| 冻结BGE，一次 | 0.716518 | 0.705575 |
| BGE词面难I，3seed | 0.739555±0.001073 | 0.705846±0.005289 |
| BGE随机I，3seed | 0.744402±0.001929 | 0.722460±0.005914 |
| Scratch方案，3seed、允许dev回退初始化 | 0.594428±0.006474 | 0.593523±0.006685 |

难I−冻结的测试三seed均值差仅+0.000271，三条预定条件query 95%区间均包含0，不能宣称开发收益稳定迁移到测试。难I−随机I三seed方向均为负，均值差−0.016615、样本SD 0.010327；seed42区间[−0.031125,−0.003681]，seed43[−0.015533,+0.003637]，seed44[−0.039476,−0.013306]。这是固定seed20261207、5000次paired-query percentile bootstrap；六个区间未作多重比较校正，不能当作训练seed总体CI。已保留全部预定方法与不显著结果，没有依据测试更换线上默认或继续调整当前模型。

统计文件为`work/review/product-v3-development-audit.json`与`product-v3-heldout-audit.json`，网页独立集合为`esci-us-multiseed.json`及`esci-us-multiseed-test.json`。该测试仍是ESCI官方train内的256条本地query保留分区，warm-product且只评价完整已判候选，不能称官方测试榜或客服回答正确率。
