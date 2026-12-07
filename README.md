# subeach · 电商客服问答

代码与最终模型训练目录：`E:\Projects\ecommerce-faq`。

本项目用于深度学习课程。已实现Vue / Java聊天闭环、待办提醒、多模型对照、真实商品检索和分数据集实验看板。中文FAQ扩量与Amazon ESCI真实商品三种子实验已完成；ESCI包含9次训练及2个基线，共11路开发与本地留出测试，实际预测已经独立复算。**中文FAQ、英文商品排序与演示政策分别评测；教师仅完成资源探针，蒸馏学生、校准和真实商家政策审核尚未完成。**

在[公网演示](https://faq.43.165.172.6.sslip.io)的聊天模型菜单选择 **BGE 中文 · 客服意图路由**，即可使用本次训练的 17 类客服模型。菜单还提供原 BGE 检索和 BM25，商品页可比较英文 BGE 与 BM25。两个中文神经方案共用同一份编码器权重。

## 商品咨询与训练数据

进入聊天后可以直接选一件 Amazon ESCI 商品，再问颜色、连接方式或包装数量。也可以在商品库搜索并打开任意条目，点击“咨询这件商品”。商品答复读取所选条目的历史字段，点击来源可核对原文。购物政策和退款追问由中文客服系统处理。演示没有接入订单、实时价格或库存服务。

| 范围 | 数量 | 这些记录用于什么 |
| --- | ---: | --- |
| 固定版本的 Amazon ESCI 商品表 | 1,814,924 条 | 美国、西班牙和日本站的历史商品记录，美国站有 1,215,854 条 |
| 本项目英文排序实验 | 93,886 件 | 从美国站官方训练数据划出 4,096 个训练查询、256 个开发查询和 256 个本地留出查询。该数字是这些查询的已标商品去重并集 |
| 网页目录 | 650 件 | 原始 500 件按固定种子从 84,818 个训练候选中无放回抽样，本轮从训练候选新增 10 类各 15 件。Java 词项索引与英文模型均加载同一份 650 件目录。样本内仍有字段缺失 |

线上英文 BGE 用同一搜索词下标为完全匹配和无关的商品做对比学习，保留开发集选中的检查点。线上中文 BGE 先在 WebFAQ 的 8,192 条中文查询上微调，再冻结表示，拼接字符特征，以 966 条训练样本拟合 17 类客服意图。服务端根据意图引用政策、追问或提示人工渠道。商品字段答复单独记录为 `catalog-fields-v1`。训练配置见 [商品排序](configs/bge-en-finetune-esci-us-s42.json)、[中文检索](configs/bge-finetune-webfaq-expanded-s42.json) 和 [客服意图](configs/faq-service-intent-v1.json)。

商品库支持按品类翻页或搜关键词。首页可换一组商品或直接进入指定品类。534 件有按商品编号匹配并核验的实物图片，其余条目和远端图片加载失败时展示带标识的示意图。图片只用于展示，在线排序器读取文本。[目录生成脚本](data/sources/prepare_expanded_catalog.py) · [图源记录](data/sources/product-images.md)

### 模型架构与泛化

中文客服使用 4 层 BERT 型 Transformer 编码器（512 维、8 个注意力头），和字符特征拼接后通过线性层选择意图。编码器与分类头合计 24,014,865 个参数。英文商品双编码器共享同一套 12 层 BERT 型 Transformer 权重（384 维、12 个注意力头），共 33,360,000 个参数。它分别编码问题和商品，再按单位向量内积排序。两套线上神经网络去重后共 57,374,865 个参数，检查点和分类头合计约 219 MiB。BM25 属于词项基线。[模型实现](ml/faq_ml/retrieval_models.py)

补充实验在 256 个相对项目训练集未见的美国站英文查询及 4,642 件未见商品上评测，线上版本 nDCG@10 为 0.7306，176 个查询的首位为完全匹配商品。冻结 BGE 为 0.7303，配对差值的 95% 区间跨零。中文线上模型在项目新编的 34 个客服原句中识别正确 32 个，加入商品上下文后正确 27 个。另训练 120 条上下文增强样本的对照后，该项为 25/34，保留现有上线模型。中文实验是小规模人工构造的意图测试。[英文评测程序](ml/faq_ml/evaluate_cold_products.py) · [中文评测程序](ml/faq_ml/probe_service_product_context.py)

## 当前可运行内容

- 当前界面参考 QQ 桌面客户端，组件拆分参考腾讯 TUIKit；前两轮方案已被用户要求调整，保留为历史评审图。
- `/`：真实后端接口模式；`/?preview=1`：清楚标注的示例对话；`/?preview=1&empty=1`：带生图插画的聊天空状态。
- 问答、来源查看、退款状态追问、域外问题拒答、会话重置、知识列表与搜索。
- 聊天顶部选择实际就绪的模型；同题对照支持 2–4 个模型，失败时显示对应错误，不自动回退冒充原模型。
- 中文聊天使用BM25与本轮3个神经模型：BGE中文冻结、BGE全参数FAQ适配、从零现代Transformer。首轮5个神经检查点与失败记录保留在旧registry和benchmark。
- 商品页展示650件可追溯的历史商品，支持关键词搜索、来源详情和已就绪商品模型的同题排序对比；不虚构价格、库存或政策。
- 字号固定为 12/14/16/20px，字重 400/500/600；待办支持优先级、日期、完成／删除及本机保存。红点只跟随未读或待处理状态。
- 实验中心读取真实 JSON。WebFAQ 开发集检索指标与本机在线延迟分开，未测数据留空。
- 线上知识库含 12 条课程演示政策。独立编写的中文客服场景以这些政策为回答依据，覆盖退款追问、域外请求、敬辞和客服用语。

## 本地运行

已验证环境：Windows，Node 24；Java 24 编译并运行，构建目标 Java 21；Maven 3.9.11；Python 3.12。云端实际使用 Java 21 JRE 与 CPU-only PyTorch。

分别打开PowerShell窗口，在工程根目录执行：

```powershell
.\deploy\dev.ps1 -Task backend
```

```powershell
.\deploy\dev.ps1 -Task frontend
```

```powershell
.\deploy\dev.ps1 -Task worker
```

商品模型训练完成并生成registry后，再运行 ` .\deploy\dev.ps1 -Task product-worker`。前端 `http://127.0.0.1:5173`；后端 `http://127.0.0.1:8088`；中文CPU worker `127.0.0.1:8091`，商品CPU worker `127.0.0.1:8092`。这些服务仅监听本机。神经模型需要 `.venv` 和E盘训练产物，复现见 `ml/README.md`；无worker时BM25可独立使用。脚本将缓存和临时文件指向E盘工程，Maven使用工程内仓库。

## 验证

```powershell
.\deploy\dev.ps1 -Task test
```

后端集成测试覆盖正确检索及来源、退款澄清、跨会话访问拒绝、无答案、未部署模型和空输入。浏览器联调结果见 `experiments/checks/browser.json`；该文件记录工程检查，不是模型效果报告。

前端检查（先启动上述两个服务；浏览器测试默认使用本机 Chrome，可用 `FAQ_BROWSER_CHANNEL=msedge` 切换到 Edge）：

```powershell
. .\deploy\local-env.ps1
Set-Location frontend
npm ci
npm run lint
npm run format:check
npm run build
npm run test:e2e
npm run test:workbench
npm run test:products
npm run test:feedback
npm run test:experiment-summary
```

浏览器检查覆盖中文输入法、表情、检索来源、退款追问、拒答、模型可用状态、真实实验结果、待办持久化、未读／逾期状态和手机宽度。可用 `FAQ_TEST_URL` 指定另一本地入口；不会触发训练。

数据审查入口使用Python标准库；完整模型测试另外需要`ml/requirements.txt`中的PyTorch等训练依赖，请在项目训练环境运行：

```powershell
python -m unittest discover -s ml/tests -v
python -m ml.faq_ml.data_audit data/processed/questions.jsonl --output experiments/data-audit.json
```

第二条命令需要先构建正式数据。它检查来源组跨分区、标准化重复问题、必填来源字段及测试集审核标记；不能替代语义近重复审查。不要为通过检查而虚填 `human-reviewed`。

## 真实阶段边界

- 首轮 WebFAQ 探针为 1,024 训练、128 开发验证、3,000 固定答案候选，未使用官方 test。真实结果与失败运行见 `experiments/probe-summary.md`；不能作为最终电商成绩。
- 从零路线是现代Transformer检索编码器，包含RoPE/RMSNorm/SwiGLU/GQA，不直接生成语言。首轮18.55M、扩量中文19.50M、商品BPE版21.01M；中文BGE23.95M、英文BGE33.36M。词表、结构与训练预算不同，完整方案差异不能全部归因于预训练。已完成公开FAQ与商品相关性适配，尚未完成真实商家政策审核与正式业务校准。
- 当前退款澄清是开发规则，统一 BM25 相关性门槛尚未经正式验证集校准；不将 cosine 分数称为正确概率。
- 业务数据当前来自只读 JSON，会话由服务端管理并隔离，尚无 PostgreSQL 持久化或管理写入端点。
- Qdrant、gRPC、Qwen LoRA、蒸馏与校准仍待实施。ESCI的256条本地留出测试已一次性评测完成，不是官方test或完整客服业务测试。当前研究worker使用内部HTTP；`proto/retrieval.proto`是规划契约，`configs/qwen-lora.initial.json`是未执行的候选设置。
- 目前不接入真实订单、物流、退款和人工工单系统。
- 项目公开源码仓库为 [26OKbe/subeach](https://github.com/26OKbe/subeach)。

## 云端与报告

服务器已完成SSH指纹核验、独立容器部署和公网HTTPS验证，详见 `docs/server-audit.md`、`docs/cloud-deployment.md`。本项目使用独立目录、内存/CPU限额及反向代理路由；已有业务不重建。连接记录在Git忽略的 `work/deploy/connection.local.json`，私钥始终引用原文件。

课程报告已用指定的 USTC LaTeX 模板在 E 盘排版并编译。报告收录模型结构图、开发集和留出集对照、逐种子训练结果、中文客服场景测试、敬辞失分实例，以及公开源码链接。[报告构建说明](docs/report/README.md)

课程电子提交包提供 PDF、可编辑的 LaTeX 源码、约 35 秒的新版实录及可离线复算的中文客服评测包。GitHub 提供应用、训练和评测代码。此前的 43 秒录屏和三种子 Word/PDF 内容稿作为阶段记录保存在交付目录。

开发、数据与部署规范见 `AGENTS.md`。代码与模型文件保留在 E 盘；聊天目录的 outputs 仅保存用户可查看的交付副本。

## 前端组织

`App.vue` 只组装页面。组件按 `layout/NavigationRail`、`conversation/ConversationList`、`chat/ChatHeader`、`chat/MessageList`、`chat/MessageInput`、`chat/ConversationDetails`、`knowledge/SourceDialog` 分工；`composables/useFaqChat.ts` 管理问答状态，`api/client.ts` 负责通信。借鉴腾讯 TUIKit 的职责划分，未复制其源码或接入商业 SDK。

正文使用 14px 的 Microsoft YaHei UI / Microsoft YaHei / PingFang SC 系统字体栈。中文输入法确认候选时不发送消息；Enter 发送、Shift+Enter 换行。表情、来源弹窗和资料栏有实际交互。

新增 `components/tasks/TaskBoard`、`components/models/ModelComparison`、`components/models/ExperimentPanel`，分别处理待办、同题对照与离线结果。字体与提醒规则见 `docs/design/typography-and-states.md`。

全页面的加载、成功、分级错误与重试统一使用 `components/feedback/` 和 `composables/useFeedback.ts`。行为约定、恢复边界和实际回归记录见 `docs/design/operation-feedback.md`；`test:feedback` 使用标注为测试用途的网络／存储夹具，不输出模型评价指标。

## 中文客服场景与敬辞测试

每轮按实际业务动作、政策引用和需要的追问选项计分。意图模型以 966 条业务样本训练，固定开发集分类正确 86/90。公开 v1 的失误用于四轮改进。v2 在模型及业务服务冻结后首次运行。[训练实现](ml/faq_ml/train_service_router.py)

| 公网聊天系统 | v1 已知场景通过轮数 | v2 首次留出通过轮数 |
| --- | ---: | ---: |
| BM25 | 60/88 | 未评测 |
| BGE 微调检索 | 71/88 | 未评测 |
| BGE 客服意图路由与业务回复 | **88/88** | **72/78** |

新系统在 v1、v2 的指定尊称检查均通过 2/2。对焦急或投诉的措辞检查分别为 5/5、3/4。v2 有否定改口、带业务词的创作请求及私人余额查询等错误。电子提交包中的 `subeach_中文客服场景与敬辞测试.zip` 附训练语料、两批评测问题、四行公网结果的逐轮预测、评分和离线复算说明。政策卡和商品资料使用各自的来源记录。[引用与链接的生成方式](docs/answer-sources.md)

在仓库根目录运行以下命令，可从归档的 176 条逐轮记录重算汇总，仅依赖 Python 标准库。

```powershell
python ml/faq_ml/summarize_faq_service.py experiments/faq-service-zh-v1/production-01
```

## 数据、论文与评分证据

- `docs/research/data-and-rubric.md`：来源许可、预处理、划分、验收目标与最早七项评分标准。
- `docs/research/training-papers.md`：现代小模型路线、参考论文及可消融的领域改进。
- `docs/research/training-review.md`：独立审查、截断统计、数据与恢复一致性、训练失败记录。
- `experiments/benchmarks/latest.json`：统一 3,000 候选上的开发集探针；线上 Lucene 与离线字符 BM25 不混同。
- `experiments/benchmarks/online-latency.json`：独立的本机 CPU 端到端延迟测量；不代表云服务器性能。
- `docs/research/real-product-data.md`：ESCI官方来源、Apache-2.0许可、固定revision/hash、query隔离和warm-product边界。
- `docs/research/continued-experiment-review.md`：扩量数据、英BGE维度／分词一致性、冻结及独立指标审计。
- `experiments/benchmarks/collections/webfaq-stage2.json`：8192训练／512验证／12000候选，排除旧探针全部重复组件；不能直接与旧探针分数相减。
- `experiments/benchmarks/collections/esci-us-stage1.json`：4096训练／256验证／93886商品的历史seed42开发结果；逐查询完整已判候选，E多正例、S/C屏蔽为负例。另256本地留出查询已在dev选模固定后评测，官方test未使用。
- `experiments/stage2/esci-evaluation-plan-v3.json`：固定11run，三个可训练方法各seed42/43/44，加BM25与冻结BGE；每run按dev选checkpoint，保留全部seed与初始化回退。评测使用轻量关键身份和防覆盖检查，无人工审查审批要求。
- `experiments/benchmarks/collections/esci-us-multiseed.json`：实际逐seed行、完成进度与均值/样本标准差；未齐声明seed的总体汇总保持空值。
- `experiments/benchmarks/collections/esci-us-multiseed-test.json`：11/11路实际本地留出结果。nDCG@10为BM25 0.6946、冻结BGE 0.7056、难负例BGE 0.7058±0.0053、随机负例BGE 0.7225±0.0059、从零方案0.5935±0.0067。±为三seed样本SD；从零方案包含seed43按dev回退初始化。不能据此宣称难负例稳定优于冻结模型，也不能将不同结构/词表/预算的差异全部归因于预训练。
- `experiments/stage2/esci-v3-test-execution.json`及`experiments/stage2/runs/esci-v3-archive-manifest.json`：实际测试批次时间、逐run结果和小型预测归档身份；没有失败重跑或挑选最高seed。
- `docs/research/t2ranking-preparation.md`：下一阶段中文蒸馏的数据准备。仅训练侧小文件已取得，尚未形成可训练语料、冻结划分或T2模型结果。
- `docs/report/`：可提交的Word/PDF内容稿生成器、依赖与独立指标复算入口；不冒充已套用USTC模板。
