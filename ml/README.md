# 训练、从零对照与本机推理

本目录实现**检索式回答模型**：模型选择相关 FAQ，Java 返回有来源的答案。随机初始化现代 Transformer 不等于从零训练出通用生成式大模型。

## 独立环境与资源约束

全部操作从 E 盘工程根目录运行，先执行 `. .\deploy\local-env.ps1`。使用独立 `.venv`，不修改系统 Python；设置 `HF_HUB_DISABLE_XET=1` 可使用常规 HTTPS 下载。

```powershell
python -m venv .venv
.\.venv\Scripts\python -m pip install torch==2.7.1 --index-url https://download.pytorch.org/whl/cu126
.\.venv\Scripts\python -m pip install -r ml/requirements.txt
```

本机实测为 RTX 4060 Laptop 8GB、i9-13900HX、约32GB内存。训练配置限制4个CPU线程、PyTorch显存分配最多总显存42%，另为其他程序保留至少1GiB空闲；显存不足2GiB时拒绝启动GPU训练。单卡逐项运行，不能并发跑多个训练进程。

## 数据边界

`data/sources/prepare_webfaq_probe.py` 准备 WebFAQ 中文公开通用 FAQ 探针：1024 train、128 validation、3000固定答案候选。官方test未参与。原始revision、哈希、CC BY4.0、分组局限见 `data/processed/webfaq-probe/manifest.json`。

此探针用于确认训练、排序、资源和接口路径；不是纯电商正式实验，不是人工审核测试集。正例之外可能还存在未标注的相关答案，语义近重复仍需审查。正式电商集需要另行冻结，不能把12条接口示例当训练数据。

## 同数据对照路线

1. **BM25参考**：字符unigram+bigram统计检索，固定k1=1.2、b=0.75；它与Java Lucene分词并非完全相同，名称明确区分。
2. **随机初始化现代小Transformer**：6层、hidden512、8个query head/2个KV head、RoPE、RMSNorm、SwiGLU；从训练问答构建字符词表，所有权重随机初始化，末有效token池化并L2归一化。精确参数量以运行记录为准。
3. **BGE冻结**：中文small-v1.5固定revision，不更新参数，CLS池化、512维、query指令与文档处理分别固定。
4. **BGE全参数微调**：相同BGE初始化，编码器主干参与更新；不是只训练投影头。BERT附带的pooler输出未用于CLS检索向量，其参数不会收到此目标的梯度，报告参数量包含该附带模块。当前是公开通用FAQ适配，不能称已完成电商领域微调。

上述 WebFAQ 训练采用批内负例的多正例InfoNCE，重复positive ID不会互相作为负例；只使用train正例文档，不从validation或候选干扰文档挖训练负例。真实商品的已判负例优化见下文；教师蒸馏和拒答校准仍属于后续扩展。

```powershell
.\.venv\Scripts\python -m ml.faq_ml.bm25_probe
.\.venv\Scripts\python -m ml.faq_ml.train_retrieval --config configs/scratch-modern.probe.json
.\.venv\Scripts\python -m ml.faq_ml.train_retrieval --config configs/bge-frozen.probe.json
.\.venv\Scripts\python -m ml.faq_ml.train_retrieval --config configs/bge-finetune.probe.json
```

配置与运行目录一一对应；已完成目录不可无意覆盖。`--resume artifacts/<run-id>/last-checkpoint.pt` 支持在epoch边界恢复可信的本地检查点。训练保存每epoch损失、开发集Recall@1/5/10、MRR@10、nDCG@10、原始top10排名、配置、数据哈希、环境、参数量、耗时、显存峰值。

按validation MRR@10选择模型，包含epoch0基线；如微调退化，将保留并报告退化，选中epoch0不能描述为微调提高。正式实验需要独立测试集、多个随机种子、消融和统计区间，不能使用探针分数替代。

## 本机CPU推理原型

训练成功后自动将产物加入 `experiments/model-registry.json`，状态为 `offline-probe-ready`。独立进程运行：

```powershell
.\.venv\Scripts\python -m ml.faq_ml.inference_worker --port 8091
```

只监听127.0.0.1，CPU4线程，从 `data/faq.seed.json` 的title/question/aliases建立演示知识索引，政策和答案继续由Java负责。

- `GET /health` 返回实际加载模型数量。
- `GET /models` 返回 `{items:[{id,label,status,modelVersion,stage,calibrated}]}`，只有实际加载项才是ready。
- `POST /retrieve` 接收 `{modelId,message,topK}`，返回 `{modelId,modelVersion,stage,calibrated:false,hits:[{faqId,score}]}`。

原始相似度不是正确概率。通用FAQ训练权重在12条演示政策上的结果不能作为正式电商泛化结论。此内部HTTP接口用于本机联调，后续再对齐gRPC及ONNX；当前未验证ONNX等价性。云端已经按资源限制为中文FAQ与英文商品各部署一个微调模型及BM25，并通过独立HTTPS入口验证，实际部署边界与检查记录见`docs/cloud-deployment.md`。

## 独立在线延迟 benchmark

先协调测量窗口，暂停浏览器联调和其他本项目推理请求；脚本不启动训练、不修改 worker 配置。GPU 训练结束、Java 8088 和 CPU worker 8091 均就绪后运行：

```powershell
.\.venv\Scripts\python -m ml.faq_ml.benchmark_online --probe
.\.venv\Scripts\python -m ml.faq_ml.benchmark_online --warmup 10 --samples 500
```

`--probe` 仅检查首个模型的一次请求，不生成 benchmark。正式测量从12条课程演示FAQ抽取固定问题，每模型预热10次、测量500次；四条主路线以轮转顺序、并发1、同样的问题序列调用Java `/api/v1/compare`，每请求仅一个模型。客户端复用HTTP/1.1连接，计时覆盖HTTP请求到完整响应体，包括Java编排与CPU worker；排除客户端JSON解析、模型冷启动、浏览器渲染和云端网络。

结果单独写入 `experiments/benchmarks/online-latency.json`，逐次原始CSV、固定问题和模型版本快照保存在 `experiments/benchmarks/online-runs/<run-id>/`。统计成功请求的mean、p50、p95（nearest-rank）、min/max，单列失败数；5次连续错误会中止并明确标记aborted。它是共享本机、演示知识库条件下的延迟测试，不与 `latest.json` 中WebFAQ/GPU离线准确率混为同任务，也不回填其未测延迟列。

## 第二轮：扩量 FAQ 与真实商品分开实验

`data/sources/prepare_webfaq_expanded.py` 从相同固定官方 train 来源建立新的 8192 train /512 validation /12000 候选版本，排除旧 probe 的全部 3000 个规范化问答重复组件。三条神经模型和字符 BM25 已实际完成；结果在 `experiments/benchmarks/collections/webfaq-stage2.json`。新旧开发集难度不同，不能将分数差直接说成训练改善。三条配置为 `configs/*webfaq-expanded-s42.json`；新 run 的摘要和 registry 独立放在 `experiments/stage2/`，不会混入旧 probe。

真实商品来自 [Amazon ESCI](https://github.com/amazon-science/esci-data)，固定 revision 和 Apache-2.0 归属见数据说明。`data/processed/esci-us-products-v1` 包含 4096 train /256 validation /256 封存 local test 和 93886 个真实商品。所有问题来自官方 train；按规范化 query 分组，允许已知商品跨 split，属于 warm-product 新查询检索。官方 test 未使用。它评测商品相关性排序，不是商品问答的答案正确率、交易功能或实时商品目录。

商品独立 runner 为 `ml.faq_ml.product_ranking`，使用完整的逐 query 已判候选列表（候选数量不截为40）。核心指标为线性 gain `E=1, S=.1, C=.01, I=0` 的 nDCG@10，附 full-list nDCG；Exact Hit@1 与多正例 Recall@1/5 分别保存，MRR@10 以首个 Exact 计。没有 Exact 的合法 query 仍进 graded nDCG，Exact 指标只计具 E 的 query 并保存分母。原始全候选排名足够重算指标。

主对照为英文词项 BM25、英语 BGE-small-en-v1.5 冻结、同一英语 BGE 全参数微调、随机初始化 Llama 式小 Transformer；另加相同预算随机已判 I 负例的 BGE 消融。BGE 采用官方固定 revision `5c38ec7c405ec4b44b94cc5a9bb96e735b38267a`、英语检索 query 指令、192 WordPiece token、CLS/L2/384维，参数33360000。商品随机模型沿用 RoPE/RMSNorm/SwiGLU/GQA 的6层主干，以4096训练query和84818训练候选商品文本学习8000词 ByteLevel-BPE，最多190正文token加BOS/EOS，末token池化/L2/512维。旧WebFAQ仍用字符词表，产物保留；商品在开训前按用户方向修订为BPE，计划v1与v2修订理由均留档。BPE与WordPiece并非同一分词，因此仍不声称控制了完全相等的有效文本长度。

训练每题最多采样4个 E 正例和4个 I 负例；多正例 InfoNCE 的分母仅包含该题这次采样的 E/I。S/C、未判候选、别题文档和未采样 E 不当负例；同一模型截断后与 E 输入完全相同的 I 被排除并计数。主方法从该题已判 I 中按词项重叠排序取难例（不是教师打分或 BM25 mining）；消融改成随机 I，其余初始化、训练预算和评测一致。随机负例使用独立的seed+100000+epoch随机数流，不推进正例采样随机数状态，以保持hard/random的E采样一致。这属于已有对比学习技术在电商标注约束下的应用优化，不声称原创算法。

```powershell
. .\deploy\local-env.ps1
.\.venv\Scripts\python -m ml.faq_ml.download_product_backbone
.\.venv\Scripts\python -m ml.faq_ml.product_ranking --config configs/bm25-word-esci-us-s42.json
.\.venv\Scripts\python -m ml.faq_ml.product_ranking --config configs/bge-en-frozen-esci-us-s42.json
.\.venv\Scripts\python -m ml.faq_ml.product_ranking --config configs/bge-en-finetune-esci-us-s42.json
.\.venv\Scripts\python -m ml.faq_ml.product_ranking --config configs/scratch-modern-esci-us-s42.json
.\.venv\Scripts\python -m ml.faq_ml.product_ranking --config configs/bge-en-random-neg-esci-us-s42.json
```

每条 run 独立保存配置、数据哈希、损失曲线、每轮排名、最佳和最后检查点。主选择标准为开发集 nDCG@10（包括epoch0），batch4 query，GPU模型顺序运行。固定11路开发与一次性local holdout评估均已实际完成：三条可训练方法各seed42/43/44，BM25和冻结预训练模型不虚构重复seed。新scratch复用seed42在train上学习的同一BPE文件及SHA，避免分词器变化混入训练随机性。实际执行状态见各run的`run-state.json`及批次评测记录，不能把配置存在当作训练完成。

新run支持`--resume artifacts/<run-id>/last-checkpoint.pt`在已提交epoch边界恢复：原子检查点包含模型、AdamW状态、CPU/CUDA/Python随机数状态、完整历史与当时已选权重的不可变文件引用。中断期间尚未提交的epoch重新执行；配置、数据、tokenizer或已选权重变化会拒绝恢复。状态记录为started/running/completed/failed，并保留事件时间线；完整产物禁止覆盖。旧seed42检查点未记录完整恢复状态，仅保留历史用途。CPU真实runner中断恢复测试已逐值验证权重与不中断路径一致；CUDA memory-efficient attention仍可能发出非确定性警告，不承诺GPU逐bit复现。

本轮初期run未留启动源码快照；期间加入BPE兼容分支、独立负例RNG、输入边界修复与一致性检查，未改变既跑BGE hard路径的数值计算。源码SHA用于记录版本，不冒称初期run启动源码SHA。随机I消融及之后run另保存真实启动时`training-source/`副本和`training-implementation-sha.json`，不为旧run补造记录。

训练完成会自动保存单run的关键产物身份记录；旧未记录run可用`--freeze`补存。`--evaluate-sealed`在读取测试记录前自动检查数据、配置、开发集选模、tokenizer/backbone配置、权重哈希及防覆盖条件，并在评测结果中记录当前实现SHA。无关源码变动只记录，不阻断评测；不要求全矩阵完成、人工批准或独立receipt。矩阵和审查用于实验说明与证据，历史suite-gate原型未接入入口。正式研究范围已在`experiments/stage2/esci-evaluation-plan-v3.json`确定为11路：两条固定基线和三条训练方法各seed42/43/44；教师仅完成train-only可行性探针，本轮没有蒸馏学生。按本轮研究安排，全部dev选模结束后各评估一次local test，不据测试结果继续调参，且不能称为官方测试集。汇总命令：

```powershell
.\.venv\Scripts\python -m ml.faq_ml.summarize_stage2 --kind webfaq
.\.venv\Scripts\python -m ml.faq_ml.summarize_stage2 --kind esci
.\.venv\Scripts\python -m ml.faq_ml.summarize_stage2 --kind esci --heldout
.\.venv\Scripts\python -m ml.faq_ml.summarize_product_seeds
.\.venv\Scripts\python -m ml.faq_ml.summarize_product_seeds --heldout
```

seed42开发集和测试分别发布为`esci-us-stage1.json`与`esci-us-stage1-test.json`，11路多seed集合分别为`esci-us-multiseed.json`与`esci-us-multiseed-test.json`。不存在的结果不会补造；三次训练全部完成后才计算方法均值及sample SD（ddof=1），不将固定基线重复为三次，不挑表现最好的seed。开发集选中epoch0的随机模型明确标记“验证回退初始化”，仍报告完整训练成本与退化结果。

本轮local holdout的nDCG@10：BM25为0.694565，冻结BGE为0.705575，词项难负例微调三seed为0.705846±0.005289，随机已判I微调为0.722460±0.005914，从零模型为0.593523±0.006685。这里±是三个固定训练seed的sample SD，不是95%区间。难负例方法在开发集上的提高没有稳定转移到这批测试查询，不能声称它明显优于冻结模型；随机I消融在三个seed均优于词项难I。scratch43按dev规则回退epoch0，scratch42/44分别选择epoch3/1。全部失败假设与回退保留，不因测试分数重新选择epoch、seed或负例方法。

批量评估便利入口为`python -m ml.faq_ml.evaluate_product_plan`：先检查固定配置和各run产物，逐进程调用同一个单run评测入口，在`experiments/stage2/esci-v3-test-execution.json`记录计划SHA、实际启动/结束时间、当前实现和输出SHA。失败会立即停止，保留日志及部分产物，不自动重试、删除或覆盖。这是便于一次执行和追踪的工具，不是人工批准流程。`python -m ml.faq_ml.archive_product_runs`将小型结果、完整排名和来源记录归档到`experiments/stage2/runs/`，不复制权重或原始数据进Git。

CPU商品演示使用独立 registry、500条真实 train 商品和独立端口：

```powershell
.\.venv\Scripts\python -m ml.faq_ml.inference_worker --port 8092 --registry experiments/model-registry-products.json --knowledge data/processed/esci-us-products-v1/products.demo.jsonl --knowledge-format products-jsonl
```

`retrievalText` 与训练 corpus 同商品文本完全一致，按16条分批建索引；商品 stage 使用 `product-search-*`，与8091中文政策 FAQ 分开。演示500条全库搜索也不等同于实验的逐query已判候选排序，不能将离线nDCG贴作该网页每次请求的正确率。
