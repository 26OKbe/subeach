# API v1 实际契约

聊天 `sources` 返回知识条目标识、标题、出处与版本。商品 `sourceUrl` 指明发布该资料的数据版本。两类响应的实测例子见[问答引用和商品来源链接](answer-sources.md)。

核验日期：2026-12-07。机器可读版本为 [openapi.json](openapi.json)，采用 [OpenAPI 3.1](https://spec.openapis.org/oas/v3.1.0.html)。这是按现有 Java Controller／DTO、网关和本机只读响应整理的静态文件，没有安装 Springdoc、增加文档端点或修改后端依赖／行为。

JSON 为 UTF-8。业务接口前缀 `/api/v1`；本机后端默认 `http://127.0.0.1:8088`，公网为 `https://faq.43.165.172.6.sslip.io`。DTO 的 null 字段默认省略；文件透传的实验字段也可能为 null，调用者需同时支持缺失和 null。Java `String.length`／`@Size` 按 UTF-16 code units 计数，含 emoji 等补充字符时不同于 JSON Schema 的 Unicode 码点长度；服务端限制为准，OpenAPI 用 `x-java-max-utf16-units` 和说明保留这一边界。

## 1. 已有路由

| 方法与路径 | 当前行为 |
| --- | --- |
| POST `/api/v1/chat` | Cookie 会话内的客服问答、退款追问，以及带商品出处的目录资料查询 |
| DELETE `/api/v1/session` | 失效当前 Cookie 对应的 HttpSession，返回 `{"status":"reset"}` |
| GET `/api/v1/knowledge` | 读取演示 FAQ，返回 items、total、version、sourceType |
| GET `/api/v1/models` | FAQ 任务的动态模型清单及就绪状态 |
| POST `/api/v1/compare` | 1–4 个不同 FAQ 模型的独立上下文对照，逐项成功／失败 |
| GET `/api/v1/experiments?collection=...` | 读取选定离线实验集合，默认 `webfaq-probe` |
| GET `/api/v1/experiments/catalog` | 可选集合目录及 defaultId；目录项 status 可缺失 |
| GET `/api/v1/benchmarks/latency` | 读取已有本机线上延迟报告，不启动测量 |
| GET `/api/v1/products` | 按 q／modelId 检索或分页浏览历史商品 |
| GET `/api/v1/products/models` | 独立商品模型清单 |
| GET `/api/v1/products/{id}` | 读取商品原始事实与来源；不存在为 404 |
| GET `/actuator/health` | Java 后端自身健康；不是模型就绪保证 |

当前没有知识编辑／导入／发布、训练触发、订单、真实工单或管理写入 API。聊天会话保存在进程内存中。浏览器本地待办没有后端路由。商品对照由页面对冻结的同一输入分别调用商品搜索接口组成，**不存在** `/products/compare`。

`/actuator/health` 可在本机后端访问，当前公网 Nginx 只代理 `/api/`，公网同名路径可能返回 SPA HTML，不能当作健康 JSON。Nginx 自身 `/healthz` 是静态 web 存活探针；内部 worker 的 `/health`／`/models` 不直接暴露为公网 API。

## 2. Cookie 会话与聊天输入

浏览器使用同源 `FAQ_SESSION` Cookie（HttpOnly、SameSite=Lax，云部署额外启用 Secure），会话超时配置为 30 分钟。无需登录，也没有把 Cookie 当管理权限。body 的 sessionId 只是与当前 Cookie 会话比对，不能指定或接管其他人的会话；跨浏览器复制 sessionId／clarificationId 不会取得原会话。通过云端 HTTP 调试时 Secure cookie 不会正常回传，完整交互应使用 HTTPS。

| ChatRequest 字段 | Java 实际约束与语义 |
| --- | --- |
| message | 必填、`@NotBlank`、最长 500；提交澄清选项时也必须有 message |
| sessionId | 可省略／null，最长 128；非 null 且与当前 Cookie 会话不符返回 409 |
| clarificationId | 可省略／null，最长 128；必须对应当前会话仍待处理、同一模型的追问 |
| optionId | 可省略／null，最长 64；使用后端 options 给出的 ID，单独提交时返回 400 |
| modelId | 可省略／null，最长 64，默认 `bm25`；空字符串不是默认模型 |
| productId | 可省略／null。传入真实展示库的商品 ID，例如 `us:B003ELYQJI`，每轮显式携带。字段须符合 `[A-Za-z0-9:_-]{1,160}`。 |

询问松下耳机的颜色时，服务端读取该商品的颜色栏，返回“红色（Red）”。此类响应将 `modelVersion` 标记为 `catalog-fields-v1`，`knowledgeVersion` 为目录 revision。来源卡的 `sourceType` 为 `product`，`faqId` 保存可用现有商品详情接口读取的 ID。未传入商品 ID 时，问句中的完整 ASIN 或可唯一识别的型号也能定位条目。店铺政策咨询和已发起的退款追问继续走 FAQ。

非默认 FAQ modelId 还须符合 `[A-Za-z0-9][A-Za-z0-9._-]{0,63}` 并存在于当前清单。**不要硬编码训练 run 的枚举**；未知／格式不合法为 422，已登记但 unavailable 为 503。

ChatResponse 含 requestId、sessionId、action、answer、sources、modelVersion、knowledgeVersion、latencyMs、options、stage；action 为 `answer`、`clarify`、`refuse`、`handoff`。clarify 时附 clarificationId 和可选项，其他响应通常省略该字段。来源字段为 faqId、title、sourceLabel、sourceType、version。handoff 只是人工渠道提示，并未实际转接客服。

本接口**没有幂等键，也没有按 requestId 去重的功能**；响应 requestId 只是追踪标识。取消浏览器请求、网络超时或网关超时都不证明服务器未执行。不要自动重放聊天／澄清请求，更不能将 409 视为重试成功。用户重试应保留草稿并看新响应；已消费、过期或模型切换造成的澄清 409，需要重置／重新描述问题。服务器在一次回复成功后才提交待处理澄清状态，显式 worker 失败会保留原状态，但“响应丢失”仍可能发生在成功提交之后。DELETE session 成功后客户端应清除旧 sessionId／clarificationId。

## 3. FAQ 模型边界和部分失败对照

Java `FAQ_WORKER_URL` 默认 `http://127.0.0.1:8091`，仅接受 HTTP loopback origin。当前接纳 worker stage 为 `general-faq-probe` 或 `webfaq-expanded-development`，在线模型／聊天响应 stage 为对应原值加 `-bm25-guard-uncalibrated`；BM25 为 `development-baseline`。商品 stage 不进入此清单。

`GET /models` 顶层 stage 当前为 `development-demo`；items 含 id、label、status、modelVersion、stage、calibrated。`neuralModelsLoaded` 是当前 ready 神经项数，不计 BM25。`formalDomainTrainingCompleted=false` 描述当前 FAQ 业务范围，不能据此否定或推断独立商品实验是否完成。label／版本来自实际 worker，不把最后一轮检查点改称最佳。worker 离线时保留预期 FAQ 探针 unavailable 项；存在 ready 神经项时去掉旧 unavailable 占位，数量不固定。

FAQ 神经排序仍只在演示政策库标题／问法／别名上检索，最终答案由 Java 知识库读取。所有方法共用开发保护：BM25 无结果或最高分小于 1 时拒答。此阈值未完成统计校准，`calibrated=false`；原始相似度不是回答正确概率。模型请求失败不伪装降级为 BM25 成功。

FAQ 清单超时默认 500 ms（配置截断到 50–750 ms），推理默认 2,000 ms（100–5,000 ms），连接超时 300 ms，FAQ 网关最多并发 4 个请求。比较最多 4 项顺序执行，模型清单只读取一次；代理整体超时与单模型超时不是一回事。

CompareRequest 为 `{message, modelIds}`：message 同聊天；modelIds 必填、1–4 项，每项非空白且最长 64，大小写敏感去重。空数组、重复 ID、空白 ID、超长项返回 400。通过 DTO 校验后，未知或 ID 格式不合法的模型作为**单项失败**，不终止其他项。

**HTTP 200 不表示全部模型成功**。返回 `{items,knowledgeVersion,notice}`，每项为 `{modelId,label,status,response?,error?}`；status 为 `ok` 或 `error`。成功有完整 ChatResponse，失败有 error；不使用的一侧可缺失／null。页面应保留成功项，对失败模型单独重试，再按 modelId 合并结果。

compare 不读取／创建业务 HttpSession，每项使用独立 `compare-<UUID>` 上下文，不会覆盖聊天的退款追问。返回的 clarificationId 只供对照展示，不能提交到原聊天；如需继续追问，回聊天页用对应模型重新提问。

## 4. 商品搜索、分页和来源

| GET `/products` 参数 | 实际限制 |
| --- | --- |
| q | 默认空串；原始长度不超过 200，之后 strip；空白为浏览 |
| modelId | 默认 `bm25-product`；从 `/products/models` 动态获取，不能拿 FAQ 模型代替 |
| offset | 整数 0–4988，默认 0；非空神经搜索仅接受 0 |
| limit | 整数 1–12，默认 12 |

`@RequestParam(defaultValue=...)` 对省略或空 query 参数采用默认值；非整数分页由 Spring 返回 400。q 为空白时不调用神经推理，但 modelId 仍先验证是否可用。关键词／浏览可分页；神经搜索只返回前 limit 个候选，不能翻到 offset>0。

返回 status、items、total、catalogTotal、offset、limit、searchMethod、modelId、modelVersion、resultKind、notice。`resultKind=matches` 时 total 为匹配／浏览总量；`ranked-candidates` 时 total **仅为本次返回候选数**，不是全库语义命中总数。资料文件不存在可返回 `status=not-loaded`、空 items、零计数；读取失败为 503。展示目录现有 650 件，客户端按 catalogTotal 展示。可传 category 筛选，服务端先按真实品类限定匹配再分页，total 表示类内匹配数，catalogTotal 仍为整库数量。分类浏览和类内 BM25 搜索均可分页。未知品类及带搜索词的神经检索与品类组合返回 400。

Product 字段为 id、title、brand、description、locale、sourceUrl、sourceDataset、datasetRevision、snapshotNote、attributes。缺失品牌／说明等输出空字符串；来源链接可能为空，使用前检查。attributes 为字符串键值，最多 20 项。`retrievalText` 是内部索引字段，未暴露在 Product DTO；价格、库存、订单和本店售后政策不补写。商品详情不存在返回 404；模型返回未知目录 ID 使搜索返回 502，不能当作普通空结果。

商品 worker 默认 loopback `8092`，只接纳 stage 以 `product-search-` 开头的 ready 项；清单接口不透传 stage 字段，Java 内部负责隔离。离线时只保留 `bm25-product`，不造神经占位成功。商品清单／推理／连接超时分别为 750 ms／5 s／300 ms，商品网关另有 4 个并发许可。在线展示目录排序与 ESCI 每查询人工标注候选评测属于不同任务。

## 5. 实验集合和空值

先调用 `/experiments/catalog` 获取 items 与 defaultId，再按 id 请求 `/experiments?collection=...`。当前可见的例子包括 `webfaq-probe`、`webfaq-stage2`、`esci-us-stage1`、`esci-us-multiseed`，**不是固定枚举或完成状态保证**。目录只列可解析的受控文件；默认 webfaq-probe 项总会保留且没有 status，其他项有实际文件状态。API 不接受文件路径。

| 类型 | 文件配置／限制 | 缺失或无效行为 |
| --- | --- | --- |
| 默认 webfaq-probe | `FAQ_EXPERIMENTS_PATH`，默认 `../experiments/benchmarks/latest.json`，≤1 MiB | HTTP 200，status 为 not-run／unavailable、runs=[]、message；dataset／stage／notice 可缺失 |
| 其他 collection | `FAQ_EXPERIMENT_COLLECTIONS_PATH` 下 `<id>.json`，≤4 MiB，真实路径须在目录内 | ID 不匹配 `[a-z0-9][a-z0-9-]{0,63}` 为 400；不存在 404；读取、过大或无效为 503 |
| 线上延迟报告 | `FAQ_ONLINE_LATENCY_PATH`，默认 `../experiments/benchmarks/online-latency.json`，≤1 MiB | HTTP 200 not-run／unavailable；不启动计时 |

初始探针完成文件要求 `status=probe-complete`、`stage=general-faq-probe`；其他集合只要求对象型 dataset、数组 runs、非空 status／stage／notice，可能仍处于 training。指标、额外状态、逐种子与不确定性字段由文件原样透传，不保证所有 run 都有全部指标。未知字段允许保留，已知可选值也可能缺失或 null；前端不得把缺失解释为 0、训练完成或已开封测试。

线上延迟完成报告为 `completed` 或 `completed-with-errors`、stage 为 `local-online-latency`，benchmark 描述机器、并发、预热、测量与知识库；runs 内均值／分位数无成功样本时可 null。`rawSamplesCsv` 只是来源记录，不是任意文件下载入口。

WebFAQ 离线 answer-only 检索、在线演示政策、ESCI 商品候选排序和本机线上延迟分开解释。离线 Python BM25 不等于线上 Lucene CJK／English BM25；本机延迟不自动代表云服务器；实验模型 ID 也不保证已经部署可在线选择。正式状态以每次读取的 status、stage、split、testEvaluated 和来源哈希为准。

## 6. 错误与重试

| 状态 | 处理含义 |
| --- | --- |
| 400 | JSON／Bean Validation／类型／业务参数无效，修正输入后再提交 |
| 404 | 未找到商品或已命名实验集合 |
| 409 | 会话或待处理澄清不匹配、失效、已消费或模型切换；重新建立交互，不自动视为成功 |
| 422 | 未登记／不合法模型，或商品模型当前不在 ready 清单；刷新列表并由用户选择 |
| 429 | 公网 Nginx API 请求限流，提示稍后重试，不承诺 Retry-After |
| 502 | 模型协议／索引版本无效，或网关连接失败；不是无答案 |
| 503 | 模型离线／繁忙、文件读取失败或网关不可用 |
| 504 | 内部模型或代理超时，不能据此证明聊天状态未提交 |

Java 显式业务／验证异常通常为 `{requestId,message}`。云端 Nginx 自己产生的 `/api/` 429、502、503、504 已配置为 `{message}` JSON，**没有保证 requestId**；Java 本身的 JSON 与状态码经代理保留。格式错误 JSON、类型不匹配等 Spring 默认错误可能有 timestamp/status/error/path，413／405／415／未处理 500 等也不保证统一 JSON，客户端应安全处理非 JSON 错误，避免把 HTML 当消息内容显示。

当前 Nginx `limit_req` 为每秒 5 次、burst 10，按 Nginx 看到的来源地址计数；反向代理后的多个浏览器可能共用该地址，不能宣称按登录用户独立限流。代理连接超时 2 s、读取超时 8 s；不覆盖聊天幂等语义。

GET 查询可由用户重试，但响应可能因模型／知识／实验版本变化而不同；保留原来成功的数据并检查新版本。compare 的局部失败仍是 HTTP 200，需查看 items；聊天 POST 不做透明自动重放。不要把 UI 的失败消息复用机制描述成服务端幂等保证。

## 7. 本次文档检查

`docs/openapi.json` 覆盖 11 个业务操作及 Actuator health。检查包括 JSON 解析、所有本地 `$ref` 可解析、Controller 路由与 operationId 唯一性、请求约束核对，以及少量本机真实只读响应与 schema 的匹配。未触发聊天状态更新、训练或新计时，未重跑全后端测试，也未修改服务器。

检查产物位于 `work/openapi/`；已有 Ajv 6 用于本文件所用 JSON Schema 通用关键字的实际响应校验，不冒充完整 OpenAPI 3.1／2020-12 工具链认证。Java UTF-16 长度、`@NotBlank` 与业务分支仍以服务端为准。
