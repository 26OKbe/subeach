# 云端部署就绪核查与精简部署草案

核查日期：2026-12-07，Asia/Taipei。本文件记录最初的只读盘点、本地资源探针与部署草案；其中“尚未部署”等描述对应准备阶段。随后在用户既有授权内已完成隔离部署和 HTTPS 验证，当前实际状态与证据见 [cloud-deployment.md](cloud-deployment.md)，不能把这里的草案状态当成最终状态。

## 1. 实测资源与既有服务

独立 `work/deploy/known_hosts` 的 ED25519 指纹为 `SHA256:zuWy7zv9L2uwm+F/2Xk5NP1BfMMqtq/018hT8QQprwM`，与用户给定记录一致。本次 SSH 使用 `StrictHostKeyChecking=yes`、指定该文件和原私钥路径；未读取、复制或输出私钥内容。

| 项目 | 本次观测 | 与先前盘点比较 |
| --- | --- | --- |
| 系统 | Ubuntu，Linux 6.8.0-138-generic，x86_64 | 内核一致 |
| CPU | 2 核；静默复查时 CPU idle 95–98% | 无新增硬件 |
| 物理内存 | 3,659.9 MiB；快照可用 1,626.2 MiB | 先前可用约 1,644 MiB，差异属于时点变化 |
| Swap | 8,132 MiB；已用约 1,952.5 MiB | 先前约 1,953 MiB；不能将 swap 视为模型常驻容量 |
| 根分区 | 总量 58.95 GiB，已用 41.74 GiB，余量 14.69 GiB | 与先前约 15 GiB 余量接近 |
| GPU | 未找到 nvidia-smi | 不将云机用于训练 |
| Docker / Compose | 29.9.2 / 5.6.1 | 本次实际读取版本 |
| 本项目目录 | `/home/ubuntu/ecommerce-faq` 尚不存在 | 可作为独立目录候选 |
| 空闲候选端口 | 8088、8091、8092、18088 当前未监听 | 不代表以后不会变化，启动前复查 |
| 80 / 443 | 由现有 Caddy 容器占用 | 不另起占用这些端口的服务 |

原始本地记录为 `work/deploy/readonly-audit-20261207.json` 与 `readonly-supplement-20261207.json`。`docker system df` 只读请求在 25 秒后超时，因此没有得出可靠的 Docker 可回收容量；未再次执行重型磁盘扫描，更没有 prune。首次采样期间有短暂 CPU／IO 压力，后续静默样本正常，不能将瞬时高负载当成长期负载。

本次看到 9 个已有容器。`qq-work-butler-chat` 仍显示此前已有的 `unhealthy`，其余为运行状态；`qq-work-butler-cloud.service` 为 active。已有服务的内存瞬时占用包括两套 snowluma 约 240.8／794.9 MiB、bridge 137.9 MiB、chat 90.9 MiB；其他容器较小。先前文档没有完整容器清单，因此不能断言全部容器数量从未变化。未修复或重建这些既有服务。

## 2. 选择两模型云端配置

当前机器约 1.6 GiB 的可用内存不足以承诺三个 FAQ 模型加三个商品模型常驻。完整多模型实验和本机演示保留；云端候选配置为每个任务一个真实微调模型，加 Java BM25 基线：

| 任务 | 候选在线神经模型 | 其他在线选择 | 离线展示 |
| --- | --- | --- | --- |
| 中文 FAQ | `bge-finetune-webfaq-expanded-s42` | Java BM25 | 完整从零训练／冻结／微调结果 |
| 英文真实商品 | `bge-en-finetune-esci-us-s42`，难负例微调，开发集选第 2 轮 | 商品 BM25 | 冻结／随机负例／难负例／从零训练各方法结果 |

`deploy/cloud/models.json` 固定两个检查点和两份知识数据的 SHA256。云端页面只展示实际已加载模型为 ready；实验面板可展示离线结果，但不能将其自动变成在线可选模型。FAQ 的 12 条课程演示政策、商品的 500 条真实历史资料、离线 benchmark 分别标注范围。

`deploy/cloud/worker.py` 在一个 Python 进程中复用现有 `ModelStore` 和 HTTP handler，分别监听 8091／8092 的 loopback；模型和文档 ID 分域保存。两域共用一个计算锁，CPU 线程设为 1、推理并发设为 1，启动时先校验权重与知识哈希。加载失败直接退出，推理失败不返回伪造答案或偷偷替换成 BM25。

## 3. 本地真实链路测量

使用独立探针端口 1891／1892／18089，不影响原有本机 demo。两个模型均为已经训练完成的真实微调产物；没有用随机模型或冻结模型代替本次测量。`work/deploy/probe_cloud_api.py` 检查模型列表、FAQ 回答、商品真实排序、BM25 和跨任务模型 ID 拒绝。

第一轮采用现有 Windows PyTorch `2.7.1+cu126`，计算设备仍为 CPU：初始化 104.75 秒，worker 峰值 working set 913.4 MiB、请求后约 774.6 MiB；JVM 设 `-Xmx128m`，实测 working set 181.7 MiB、峰值 183.1 MiB。此轮 worker 超过拟定 768 MiB 限额，**不能据此判定该内存预算通过**。本机 Java 为 24.0.2，拟用云镜像 Java 21；不能把这次测量当成 Linux 容器验收。

第一轮真实链路：FAQ HTTP 200，约 226 ms；商品 HTTP 200，约 481 ms，首条返回 `us:B003ELYQJI`（Panasonic ErgoFit），目录总数 500；跨任务模型 ID 返回 422。人为停止本次探针 worker 后，商品神经请求返回 422“模型尚未就绪”，没有回退成成功的关键词结果。这是单次功能探针，不作为延迟 benchmark。

另在 E 盘 `work/cloud-cpu-site/` 隔离安装官方 CPU-only PyTorch `2.7.1+cpu`，通过该探针进程的 Python 路径加载，不修改训练环境，用于排除 CUDA 运行库映射的影响。第二轮已完成：

| CPU-only Windows 探针 | 实际观测 |
| --- | ---: |
| worker 初始化时间 | 120.83 秒 |
| worker CPU 时间（截至功能请求完成） | 34.33 秒；同期本机还有其他任务，墙钟时间不等于纯计算时间 |
| worker 请求后 working set / 峰值 working set | 551.3 / 685.1 MiB |
| worker private bytes | 552.1 MiB |
| API working set / 峰值 | 172.7 / 183.1 MiB |
| FAQ / 商品功能请求 | HTTP 200 / 200；单次约 48 / 47 ms |
| 跨任务模型 ID | HTTP 422 |

CPU-only worker 的本机峰值低于 768 MiB，API 峰值低于 256 MiB，因此双模型预算有了本机实测支持；仍须在 Linux 容器中核验 cgroup 总内存、冷启动峰值及现有服务余量。不能把 Windows working set、容器内存限额和云端实测当成同一指标。没有实测 Nginx 容器峰值，本轮 32 MiB 是候选上限。证据保存在 `work/deploy/cloud-probe-cpu-runtime.json`、`cloud-probe-cpu-memory.json` 和 `cloud-probe-worker-offline.json`。

## 4. Compose 与网络关系

新增草案集中在 `deploy/cloud/`，没有修改原 `deploy/dev.ps1` 或训练源码：

- `Dockerfile.web`：已构建的 Vue 静态页和独立 Nginx 配置。
- `Dockerfile.api`：已验证 Java 应用 JAR，运行时 Java 21。
- `Dockerfile.worker`、`requirements-worker.txt`：Python 3.12、明确 CPU-only torch、锁定推理依赖；不安装 CUDA 或数据制备依赖。
- `worker.py`、`models.json`：仅选择两个已完成模型。
- `compose.yaml`：API 256 MiB、worker 768 MiB、web 32 MiB，总硬上限 1,056 MiB；CPU 上限合计 1.2 核，启动失败不反复重启。所有这些限额都是待 Linux 容器实测确认的候选值。

每份 Dockerfile 都有单独的 `.dockerignore` 白名单，仅把必要源码／JAR／静态页作为构建上下文；`work/`、原始数据、模型权重和 SSH 记录不进入镜像构建上下文。权重由经过筛选的发布包只读挂载。

当前 Java gateway 明确只允许 loopback worker，Python worker 也只绑定 loopback，因此不能让两个独立 bridge 容器直接通过服务名替代 127.0.0.1。草案让模型服务使用 `network_mode: service:api`，与 API 共用网络命名空间；8091／8092 不做宿主机端口映射。web 与 API 使用本项目独立内部网络，只有新 web 容器加入既有代理网络 `personal-qq-dot_default`；不重建现有 Caddy。该共享网络方案由本次协作明确选定。[Compose 网络模式](https://docs.docker.com/reference/compose-file/container-spec/#network_mode)

草案设置 `memswap_limit == mem_limit`，不靠额外 swap 撑住演示；不能设置禁用 OOM killer 来挤占其他业务。限额不代表预留了足够内存，实际部署前仍要检查可用量和启动峰值。[Docker 资源限制语义](https://docs.docker.com/engine/containers/resource_constraints/)

web 临时映射 `127.0.0.1:18088:8080` 供 SSH 内的只读验收；公网只通过已有 HTTPS Caddy 入口。API 默认只在项目内部网络暴露 8088；管理 health 不直接代理到公网。Nginx 限制请求体并对 API 做有界速率限制；因外层是统一 Caddy，当前按代理连接地址计数，不能宣称已经实现精确的用户级限流。

## 5. 既有代理的最小增量

实际代理容器：`personal-qq-dot-pet-web-proxy-1`；网络：`personal-qq-dot_default`；配置由 `/home/ubuntu/snowluma-pro/Caddyfile` 只读挂载到 `/etc/caddy/Caddyfile`。只提取了域名头部，未输出认证、环境变量或私有凭据。当前有 `pet-43-165-172-6.sslip.io` 与 `butler.43.165.172.6.sslip.io` 站点。

候选新站点配置如下，**尚未写入或验证 TLS**：

```caddyfile
faq.43.165.172.6.sslip.io {
    encode zstd gzip
    reverse_proxy ecommerce-faq-web:8080
}
```

实际执行时先备份原文件、核对新域名解析，再只添加该站点；在同一 Caddy 镜像中验证配置后执行 reload。保留全部旧站点，不执行 Compose 重建 Caddy。回滚只还原本次新增的路由及停止本项目容器，不删除既有网络、卷或业务数据。

## 6. 交付目录与产物清单

候选目录 `/home/ubuntu/ecommerce-faq/releases/<release-id>/`，Compose project 固定 `ecommerce-faq`。发布包应从 E 盘生成，先记录文件哈希，再上传独立目录。运行容器只读挂载资料和权重；`/tmp` 使用受限 tmpfs。

| 产物 | 必须包含 | 必须排除 |
| --- | --- | --- |
| 前端 | `frontend/dist/`，本次约 0.88 MiB | node_modules、开发 server |
| Java | `backend/target/ecommerce-faq-products-v2-0.1.0-SNAPSHOT.jar`，约 31.45 MiB，或最终重建且校验过的等效新版本 | 普通 39 KiB 非可执行 JAR、旧版本同时混装 |
| FAQ 模型 | 对应 `best-model.pt`、`config.json`、`backbone/` 完整 tokenizer 与 safetensors | last-checkpoint、优化器状态、其他探针模型 |
| 商品模型 | 同上，仅 `bge-en-finetune-esci-us-s42` | 训练中的其他权重、官方测试标签 |
| 知识 | `data/faq.seed.json`、500 商品 JSONL、其 LICENSE／NOTICE、来源 manifest | 1.16 GB 原始 parquet、93,886 商品全库、封存测试文件 |
| 实验展示 | 最终冻结的 `experiments/benchmarks/latest.json`、collections 与必要图表 | 未完成的日志、秘密配置、把本地延迟称云端延迟 |
| 推理与部署 | 必需 `ml/faq_ml` Python 源码、`deploy/cloud/` 文件和镜像 digest 清单 | 训练 venv、CUDA 库、本地私钥、SSH 配置 |

目前 BGE 加载器先读取 backbone，再加载 `best-model.pt`；两份权重文件均需保留，不能擅自删除 backbone safetensors 来缩包。两个模型的这些必要权重合计约 438 MiB，发布包还需加 JAR、前端、tokenizer 和结果；使用 CPU-only 镜像，避免携带 CUDA 镜像占用磁盘。前端实验数据必须在全部预定训练／冻结评测完成后再形成最终发布快照。

## 7. 发布前结论门槛

当前已经完成：SSH 指纹复核、资源盘点、端口／目录检查、代理挂载确认、双真实模型本地功能链路、worker 失效行为、Compose YAML 解析。当前没有本机 Docker，尚未构建镜像、运行 `docker compose config`、验证 Nginx 二进制配置或 Linux cgroup 限额。基础镜像 tag 仍为构建草案，发布前必须解析并记录实际 digest。

只有 Linux CPU-only 容器在候选内存上限内完成冷启动、查询、失败处理，并给既有业务保留至少约 512 MiB 的可用内存余量时，才采用双神经模型配置；资源不满足则先保持 BM25 网页与完整离线实验展示，或只加载一个神经模型。任何减少在线模型的决定都必须同步网页模型列表和报告。禁止把两模型部署写成全部六模型上线。

最终联调还需验证公网 HTTPS、静态资源、会话 cookie、正常回答／澄清／拒答、真实商品查询和来源、模型离线提示，并复查原 9 容器与 cloud service 的状态。通过后再记录实际访问地址；在此之前候选域名只是计划。
