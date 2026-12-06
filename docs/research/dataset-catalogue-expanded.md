# 电商客服项目：数据集扩展调研目录

核查日期：2026-12-07。工程根目录：E:\Projects\ecommerce-faq。

本目录整理 25 项候选数据／补充资源，包含对已有 PSCon 候选的进一步核验。它们不是 25 个已接入数据集，也不都是客服 FAQ。本轮核查官方资料、论文与发布元数据；少量公开附件仅统计行数，未新增大规模数据下载、训练或改动现有封存测试。

项目已有 WebFAQ 中文检索与 Amazon ESCI 英文商品排序实验。以下数据用于补足中文检索规模、商品证据问答、多轮澄清和回答可信度；最终中文电商验收仍需要有版本、出处和人工审核的商家政策知识及独立问题。

## 1. 中文训练与鲁棒性候选

| 编号 | 数据集／官方来源 | 语言与规模口径 | 本项目用途 | 获取与许可核验 |
| --- | --- | --- | --- | --- |
| 01 | [T2Ranking](https://huggingface.co/datasets/THUIR/T2Ranking) | 中文；258,042 训练查询、24,832 开发查询、24,832 测试查询；2,303,643 段落，四级相关性 | 从零双编码器、通用检索适配、难负例、重排蒸馏 | 公开文件；数据卡正文明确 Apache-2.0。文件清单未列测试 qrels，不能保证本地可评官方 test |
| 02 | [Multi-CPR / E-commerce](https://github.com/Alibaba-NLP/Multi-CPR/tree/main/data/ecom) | 中文；100,000 训练查询、1,000 dev 查询、1,002,822 商品标题 | 中文商品检索、型号／规格难负例 | 官方公开文件；未找到明确数据许可，正式导入前核清。dev 不另称独立 test |
| 03 | [DuReader-Retrieval](https://github.com/baidu/DuReader/tree/master/DuReader-Retrieval) | 中文；约 86K 训练／2K 开发／4K 测试查询，8.09M 段落 | 通用中文段落检索，作为 T2Ranking 的备选 | 官方要求比赛报名后下载；未验证当前账号下载权限，数据协议待核，不能直接套代码 Apache |
| 04 | [DuQM](https://aclanthology.org/2022.emnlp-main.531/) | 中文语义匹配；论文 10,121 对，13 子类／32 扰动 | 单独测试否定、实体变化、语序和错字鲁棒性 | ACL 公开附件本轮统计仅 1,000 行；完整数据入口与独立数据许可需核，不能把附件当论文全量 |
| 05 | [MobileCS](https://future-dial.github.io/SereTOD/) | 中文；约 100K 真实电信客服对话，其中约 10K 有标注 | 多轮意图、槽位与知识约束；单独做客服迁移研究 | 官方需登记、签协议和审核；本项目未申请、未获数据 |
| 06 | [RoleCS / CSConv](https://huggingface.co/datasets/DianJin/DianJin-CSC-Data) | 中文客服策略资源；RoleCS 11,232 合成训练对话，CSConv 1,855 条由真实对话经 LLM 改写的评测对话 | 策略识别、小生成模型监督微调辅助 | 数据卡标 MIT；含金融等场景，不写成真实电商客服训练日志 |

实施说明：

- T2Ranking 不是电商专集。其两份预挖负例文件分别约 2 亿行，先按需取得查询、qrels 和语料，再受控采样；不要为了少量训练整库下载。
- Multi-CPR 的单个已标注正例不意味着其他商品全是不相关。型号变体、同义标题和可替代商品要筛除假负例。
- DuQM 是问问匹配，不提供商家标准答案；作为测试使用时，不用其标签挖训练负例或调阈值。
- MobileCS 的对话意图不等于项目 answer／clarify／refuse／handoff 四个动作，不能直接改标签名使用。
- 中文资源的补充出处：[DuReader 论文](https://aclanthology.org/2022.emnlp-main.357/)、[MobileCS 申请规则](https://github.com/SereTOD/SereTOD2022#rules)、[RoleCS 论文](https://arxiv.org/html/2508.04423v1)。

## 2. 商品证据问答与跨商家排序

| 编号 | 数据集／官方来源 | 语言与规模口径 | 本项目用途 | 获取与许可核验 |
| --- | --- | --- | --- | --- |
| 07 | [xPQA](https://github.com/amazon-science/contextual-product-qa#xpqa) | 12 语言含中文；每语 400 train／100 dev／1,000 test 问题；中文问题配英文商品证据 | 跨语言证据检索、重排、依证据回答 | 官方公开 CSV；CDLA-Sharing-1.0；保留官方划分 |
| 08 | [ePQA](https://github.com/amazon-science/contextual-product-qa#epqa) | 英文；论文表 7 的 train+dev 为 131,520 问题—候选对、24,928 人工答案 | 完全回答／部分有帮助／无关证据判别、教师蒸馏 | 同一官方仓库，CDLA-Sharing-1.0；候选对数不等于问题数 |
| 09 | [semiPQA](https://github.com/amazon-science/contextual-product-qa#semipqa) | 英文；发布版 10,949 问题、258 属性类型；半结构化 JSON 属性及人工表述 | 规格问答、结构化证据转回答、未见属性泛化 | 同一官方仓库，CDLA-Sharing-1.0；有 train/dev/testseen/testunseen |
| 10 | [AmazonQA](https://github.com/amazonqa/amazonqa) | 英文；923K 问题、3.6M 社区答案，附评论证据 | 大规模弱监督商品问答、评论证据可答性 | 作者提供下载入口；未确证统一数据许可。is_answerable 是分类器输出，不是全量人工金标 |
| 11 | [Amazon-PQA](https://registry.opendata.aws/amazon-pqa/) | 英文商品社区问答，配商品属性与 yes/no 类型；全量压缩约 2.1 GB | 商品上下文问答、相似商品迁移 | AWS 登记 CDLA-Permissive-1.0，但 S3 README 仍列个人／课堂复制限制；先核清条款差异 |
| 12 | [SubjQA](https://github.com/megagonlabs/SubjQA) | 英文约 10K 问题，6 类评论，人工答案跨度／主观性和无答案项 | “好不好用”等主观问答、证据不足测试 | 公开 CSV；各子集沿用 Amazon／Yelp／TripAdvisor 来源条款，不能统一标为 MIT |
| 13 | [WANDS](https://github.com/wayfair/WANDS) | 英文；480 查询、42,994 商品、233,448 相关性判断 | ESCI 模型跨商家商品排序测试 | 官方 MIT；公开 CSV；建议冻结全体查询作外部测试，不参与本轮调参 |

关键区别：

- xPQA 的中文子集不是“中文问题＋中文知识库”，需要有跨语言能力的检索器，或另设翻译后检索对照。
- ePQA 的部分有帮助证据不能当作完全无关负例；答案生成与证据排序分别计分。
- semiPQA 可直接比较已见／未见属性，但不提供商家退换货政策。三项 Amazon 证据问答来自同一项目，不能未经问题、商品和证据排重就互作完全独立测试。
- AmazonQA 的社区答案可能主观或冲突，不能当商家承诺。其上游原始 Amazon QA 与其他派生集也可能重叠。
- WANDS 的 Partial 与 ESCI 的 Substitute／Complement 不能简单一一对应；按各自官方标签定义报告指标。

补充核验出处：[xPQA 论文及 ePQA 规模表](https://cdn.amazon.science/12/fb/3b73f98d47d4849ed8f2423629e3/xpqa-cross-lingual-product-question-answering-across-12-languages.pdf)、[Amazon 证据问答许可](https://github.com/amazon-science/contextual-product-qa/blob/main/LICENSE)、[Amazon-PQA S3 说明](https://amazon-pqa.s3.amazonaws.com/readme.txt)。

## 3. 澄清、规则决策、忠实回答与评价器

| 编号 | 数据集／官方来源 | 语言与规模口径 | 本项目用途 | 获取与许可核验 |
| --- | --- | --- | --- | --- |
| 14 | [PSCon](https://github.com/JieZouIR/PSCon) | 中文 904 对话／5,254 话语；英文 826 对话／5,633 话语 | 先澄清预算、用途和属性，再推荐商品 | 官方明确数据 CC BY 4.0；受控人对人采集，非自然平台售后日志 |
| 15 | [ABCD](https://github.com/asappresearch/abcd) | 英文；超过 10K 人对人对话、55 类意图，含业务规则与操作序列 | 规则约束的客服流程、动作和槽位预测 | 官方同库提供数据及 MIT LICENSE；保留许可和来源，属于角色任务采集而非真实交易后台 |
| 16 | [ShARC](https://sharc-data.github.io/) | 英文约 32K 实例；规则文本、问题、场景与追问历史 | 信息不足时追问、条件判断、无关问题判定 | [数据页明确 CC BY-SA 3.0](https://sharc-data.github.io/data.html)，公开下载 |
| 17 | [FaithDial](https://huggingface.co/datasets/McGill-NLP/FaithDial) | 英文；5,649 对话、50,761 总轮数；人工修订不忠实回答 | 依据证据回答、无依据时承认不知道、忠实性判别 | 官方数据卡 MIT；公开 JSON；总轮数不是可监督回答数 |
| 18 | [RAGBench](https://huggingface.co/datasets/galileo-ai/ragbench) | 约 100K 例、12 个来源子集；问题、文档、生成回答与自动支持关系标注 | 优先训练／评测小型回答评价器，分析支持性与完整性 | 数据卡 CC BY 4.0；需保留组合来源；不是全量人工金标 |
| 19 | [MultiDoc2Dial](https://doc2dial.github.io/multidoc2dial/) | 英文；论文 4,796 对话、488 文档；由 Doc2Dial 切分重组 | 跨文档检索、上下文指代、证据定位 | HF 元数据 Apache-2.0，正文数据 CC BY 3.0；需解决许可与旧版 dummy test／新版文件差异 |
| 20 | [CLINC150](https://github.com/clinc/oos-eval) | 英文 150 类意图，含 1,000 条 OOS 测试问题 | 域外检测的辅助 benchmark | 官方 LICENSE 为 CC BY 3.0；公开 JSON；不是电商 FAQ 或多意图任务 |

使用边界：

- PSCon 必须按完整会话分区，不能逐轮打散；ABCD 的业务动作标签不代表本系统已经接通退款或订单操作。
- ShARC 的测试输入只能包含规则、问题、场景、历史；evidence 和 answer 是标注，不可混入预测输入。其公共政策不替代店铺政策。
- FaithDial 的原回答／修订回答可帮助研究忠实性，但构造偏好训练前要检查每个样本，不自动把所有原回答视作差答案。
- RAGBench 包含自动标注，不能把全部生成回答当正确答案 SFT，也不让同一教师同时成为唯一训练标注者和最终裁判。
- MultiDoc2Dial 与 Doc2Dial 同源；来源重叠必须追溯。CLINC 的 OOS 定义由其自身 150 类意图决定，不能原封不动移作本系统拒答标签。
- 补充出处：[PSCon 论文](https://arxiv.org/html/2502.13881v3)、[ABCD 论文](https://arxiv.org/abs/2104.00783)、[RAGBench 论文](https://arxiv.org/abs/2407.11005)、[MultiDoc2Dial 数据卡](https://huggingface.co/datasets/IBM/multidoc2dial/blob/main/README.md)。

## 4. 大模型路线与展示资源：作为扩展，避免误计为 FAQ

| 编号 | 资源／官方来源 | 核实情况 | 建议定位 |
| --- | --- | --- | --- |
| 21 | [EcomInstruct / EcomGPT](https://github.com/Alibaba-NLP/EcomGPT) | 论文研究全集约 250 万指令；README 仅明确先发布 12 项评测，每项 500；当前仓库有更多 test 路径，未确证完整训练集与统一数据许可 | 研究原子任务／Chain-of-Task 与扩展评测，不把 250 万算作可下载训练量 |
| 22 | [Shopping MMLU](https://github.com/KL4805/ShoppingMMLU) | 20,799 问题、57 任务、6 语言；论文明确数据 Apache-2.0；不含中文；部分数据合成且与 ESCI 等同源 | 有生成模型后追加预先固定任务的能力 benchmark，审计上游重叠 |
| 23 | [ShoppingBench](https://github.com/yjwjy/ShoppingBench) | 论文 v4 报 2,410 train／900 test 指令，商品库逾 250 万；仓库 Apache-2.0，README 要求自行准备 SFT | 购物工具调用、轨迹蒸馏／SFT／GRPO 的路线参考；完整训练轨迹发布范围未确证 |
| 24 | [Amazon-M2](https://github.com/HaitaoMao/Amazon-M2-Session-Recommendation) | 约 3.61M 训练浏览会话、1.41M 商品，6 语言无中文；论文数据 Apache-2.0 | 有个性化推荐需求再使用；浏览序列不是聊天记录、没有客服问答答案 |
| 25 | [Amazon Berkeley Objects / ABO](https://registry.opendata.aws/amazon-berkeley-objects/) | 147,702 商品 listing、398,212 图片；官方说明 2023 改为 CC BY 4.0 | 合适的商品图文／属性资源，可做图文检索展示；没有人工 QA 标签 |

EcomGPT-CT 适合参考半结构化商品数据持续预训练的设计，本轮未核到完整训练语料发布入口，不另计作一个可取得数据集。[论文](https://arxiv.org/abs/2312.15696)

## 5. 推荐接入顺序与实验设计

这是后续建议，不代表已下载或已训练。

1. **中文检索主线**：已有 WebFAQ 保留；优先增加 T2Ranking 的受控训练子集。检索器依次比较随机初始化 Transformer、冻结 BGE、同等新增监督下微调 BGE、难负例＋教师蒸馏。数据规模扩大与算法改动分开消融。
2. **商品证据问答**：优先 ePQA＋semiPQA，分别研究证据排序和答案生成；xPQA 中文子集另设跨语言实验。生成小模型采用预训练初始化的监督微调／蒸馏，与从零检索模型分别命名。
3. **中文澄清**：已有候选 PSCon 的中文完整会话更贴近交互。ShARC／ABCD 作为规则决策辅助任务；中文商家政策仍需人工审核的独立场景测试。
4. **独立测试**：ESCI 训练后的商品模型在 WANDS 做跨商家测试；有生成模块后，FaithDial 检验证据忠实性，RAGBench 评价判别器。测试集固定后不据其成绩继续选模型。
5. **有条件候选**：Multi-CPR 先确认数据许可；JDDC／MobileCS 依发布方流程申请；暂不把拿不到的训练全集列为关键依赖。

针对“从零模型是否太小”的问题：现代小型 Transformer 检索器可以用大规模检索监督、困难样本和教师蒸馏研究性能／延迟权衡。增加参数量本身不是创新；若增设从零生成模型，还需要更大的通用语言预训练语料和算力，不能仅靠几万 QA 对保证通用生成能力。BM25 没有神经网络，保留为检索基线。

## 6. 冻结 benchmark 的要求

- 按任务分榜：FAQ 检索、商品排序、澄清／拒答、证据回答；不能把不同数据的分数相加称客服准确率。
- 按来源、原始会话、商品、模板与近重复簇核查分区；翻译与同源派生集也要去重。训练集增强在分区之后进行。
- 官方测试只用于最终评价；没有测试标签的资源不以 dev 冒充 test。保留本地独立验证和封存测试的定义。
- BGE 官方资料列过 T2Ranking、DuReader、Multi-CPR 等训练来源。这说明需要核具体模型版本和 split；既不能保证所有预训练模型对这些来源零接触，也不能据来源相同就断言测试泄漏。[BGE 官方训练说明](https://github.com/FlagOpen/FlagEmbedding/tree/master/research/baai_general_embedding)
- C-MTEB 中的同源封装不能当多个独立数据集重复证明泛化。特别说明真实外部预训练优势，增加新商家／新政策人工测试。
- 建议指标：检索 Recall@k／MRR／nDCG；多正确证据覆盖率；动作 Macro-F1／澄清成功率；拒答 AUROC／FPR 与覆盖率—风险曲线；生成答案证据支持率／完整性与人工盲评；同时测延迟、显存和参数量。
- 相同 benchmark 下固定问题、知识版本、候选库与评价脚本；模型切换只是切模型，不能同时偷偷换数据。

## 7. 对应课程评分的证据

| 评分项 | 数据研究能提供的证据 |
| --- | --- |
| 选题 | 电商问答中的证据检索、条件澄清和可靠回答，问题边界清楚 |
| 数据集与预处理 | 一手来源、许可、哈希、真实过滤条数、分区和近重复检查 |
| 模型选择与实现 | 从零检索器、预训练适配、重排教师／蒸馏学生；生成模块单列 |
| 优化过程 | 数据规模、难负例、蒸馏和校准的独立消融，保留失败结果 |
| 对比与量化 | 同题同库、多种子、逐样本预测、置信区间与外部泛化 |
| 视频 demo | 展示答案出处、条件追问、无依据拒答、多模型同题对照和真实图表 |
| 创新点 | 条件难负例＋证据充分性＋不确定性决策的可验证应用改进；不将已有算法重新包装为原创 |

正式接入时另建 manifest，记录来源版本、下载校验、许可依据、原始／过滤条数、分区哈希与训练用途。全部数据与缓存存入 E 盘工程。本目录是调研交付物，不替代最终实验报告或用户指定的 LaTeX 模板。
