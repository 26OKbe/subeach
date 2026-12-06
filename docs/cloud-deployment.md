# 云端开发版部署与实测记录

验收日期：2026-12-07（Asia/Taipei）。已在用户授权服务器隔离部署并完成公网 HTTPS 验证：**https://faq.43.165.172.6.sslip.io**。本次上线的是两个真实微调模型与各任务 BM25 基线；完整多模型结果仍属于离线实验，不能写成六个神经模型全部在线。

当前前端为 **subeach**，2026-12-07 05:21 完成独立静态版本 `20261207-subeach-r3` 更新，新增多种子均值与样本标准差展示；只替换本项目 web 容器。后端／模型仍使用首轮 release，服务器目录及 Compose 项目身份仍为 `ecommerce-faq`。r2 历史验收见第 8 节；当前版本、开发结果快照与回滚命令见第 9 节。

## 1. 实际发布内容

- 发布目录：`/home/ubuntu/ecommerce-faq/releases/20261207-two-models-r1/`。
- Compose project：`ecommerce-faq`；新容器为 `ecommerce-faq-api-1`、`ecommerce-faq-models-1`、`ecommerce-faq-web-1`。
- 中文在线模型：`bge-finetune-webfaq-expanded-s42`；12 条课程演示政策，不冒充真实商家政策。
- 英文在线模型：`bge-en-finetune-esci-us-s42`；500 条固定抽样的 ESCI 历史商品资料，不含实时价格、库存或订单查询。
- 两域共享一个 CPU-only PyTorch 进程，各用独立模型和索引。线程 1、推理并发 1，分别监听共享网络命名空间的 loopback 8091／8092。

初始白名单发布包包含 64 个文件，未压缩 496,539,990 字节，压缩 436,658,063 字节。整包 SHA256：

```text
b158ad9e1f6561e8f157bab43352b1105102390a20e6e2f69792d53e46da2b6b
```

远端先校验整包，再校验全部文件 SHA256。没有上传原始 parquet、完整训练集、封存测试标签、优化器状态、训练环境、SSH 私钥或其他业务资料。两个 BGE 的必要 backbone 与已选检查点均包含在包内，启动前再次验证模型和知识数据哈希。

上传后新增了 Nginx API JSON 错误响应，并修复非 root 运行时的临时目录权限；当时增量更新本项目的两个配置文件并重建 web 镜像。HTTPS 验收后的收尾操作仅再次更新 Compose 的三个 restart 字段，未重启或重建容器。当前配置哈希为：

| 文件 | SHA256 |
| --- | --- |
| deploy/cloud/nginx.conf | `a43d9077c5ae1401f6d3bfdb18f14d6fc1e7967ab58dbb794a5cddb2e9bc8b3c` |
| deploy/cloud/compose.yaml | `aba1fa0e728994f54d33155a7b7fdb347fadd04d099a65ed8ae6ae46bc2e7565` |

因此初始包清单、`logs/deployment-deltas.json` 与本次 `logs/restart-policy-change.json` 共同记录配置版本，不能声称增量修改后仍与原包逐字节相同。重启策略变更前 Compose SHA256 为 `3a9cb30e70761b5d48a5eb21cc1d75308eddb18902beeb9561cc4ac8a2aeea28`，原文件已在本项目 `logs/config-backups/` 保留。

## 2. 固定镜像与构建资源

基础镜像先解析为不可变 digest，再作为构建参数传入。构建在本项目独立 buildx helper 中完成，限制 512 MiB、0.5 CPU；构建结束后移除该 helper 与其独立网络，没有执行全局 prune。构建阶段观测的最低宿主机可用内存约 1,745 MiB。

| 用途 | 固定基础镜像 |
| --- | --- |
| Python 3.12 / CPU-only torch 2.7.1 | `python@sha256:44cf1793efa7c7a476bb0f2cff81443f4a072c90c1cb127e2924933daa3e8c64` |
| Java 21 JRE | `eclipse-temurin@sha256:a1f290685211bdddc1bae17d9de360807e6e2c21db84111d9420416786905e9c` |
| Nginx | `nginx@sha256:a8b39bd9cf0f83869a2162827a0caf6137ddf759d50a171451b335cecc87d236` |

最终本地镜像 ID：

| 服务 | 镜像 ID |
| --- | --- |
| API | `sha256:8a5f21e5f0f19a57a4c23e079e4f16655e903cc843ee2eaa4f042b5b7f402844` |
| models | `sha256:1d9e2519f77fa0cc0c672b8245ded2e5a9659f687dfa7d333b14a998eafb6b98` |
| web（当前 subeach r3） | `sha256:d75b8d84ee3e3ce2a6e52d0bf9227c2a8e1e92b22e7fbbbba0693bb478653766` |

运行配置使用这些镜像 ID；基础 digest 与最终 image ID 分开保存，不能混为同一种哈希。`docker compose config` 和镜像内 `nginx -t` 均已实际通过。当前 web 镜像由独立版本的 override 指定；原 `runtime.env` 保持不变。r1 和 r2 的旧 web 镜像均保留；本次 r3 的回滚目标是 r2 镜像 `sha256:1df0f2d04a67b3a53f6328a5e503ee8938a87322b2f3dbff7fd3a90d998015af`。

## 3. Linux 真实资源与边界

部署前机器为 2 核、3,659.9 MiB 内存；已有约 1,953 MiB swap 在用。本项目各容器设置内存和相同的 memory+swap 总上限，禁止新增 swap 配额。冷启动监测在宿主机可用内存低于约 512 MiB 或本项目发生 OOM 时停止新服务。

| 服务 | 硬内存上限 | 验收时 cgroup current | cgroup peak | 进程 RSS / HWM |
| --- | ---: | ---: | ---: | ---: |
| models | 768 MiB | 651.1 MiB | 768.0 MiB | 614.9 / 720.1 MiB |
| API | 256 MiB | 230.7 MiB | 231.2 MiB | 204.0 / 204.0 MiB |
| web | 32 MiB | 2.3 MiB | 4.4 MiB | 主进程约 5.6 / 5.6 MiB |

冷启动至健康约 114.3 秒；此阶段宿主机最低可用内存 1,120.2 MiB。公网验证后再次查看，可用约 1,247.9 MiB、根分区剩余约 11.54 GiB。

**模型容器启动时触及 768 MiB 上限，`memory.events max=1467`，但 `oom=0`、`oom_kill=0`。** 这说明存在上限压力与内存回收，不能写成“模型内存完全宽裕”。宿主机余量仍高于停止阈值；温热请求后 Docker 工作集约 models 597.7 MiB、API 197.3 MiB、web 2.3 MiB，故保留当前上限。Docker 工作集、cgroup current/peak 和单进程 RSS 的统计口径不同，不能直接相加或相互替代。

本地端口第一次 FAQ 请求约 1.40 秒，商品请求约 4.30 秒。随后相同商品请求三次为 70／113／46 ms，均为 HTTP 200 且返回同一正确商品。公网单次请求约 0.8 秒，包含本机到云端网络延迟。这些都是有限的功能探针，**不是标准化的云端吞吐或 P95 延迟 benchmark**；启动后首个请求可能明显较慢。

首次资源试运行采用 `restart: "no"`。2026-12-07 04:41（Asia/Taipei），在 HTTPS 验收通过后，仅将本项目 api、models、web 三个服务改为 **`restart: unless-stopped`**；本地源码与当前 release 的 Compose 同步更新，并通过精确容器名 `docker update --restart unless-stopped` 原地生效。此策略在 Docker 正常恢复后自动拉起此前运行中的容器；主动 `docker stop`／`docker compose stop` 停止的容器会保持停止，Docker 再次启动也不会自动拉起，需显式启动。[Docker 官方重启策略说明](https://docs.docker.com/engine/containers/start-containers-automatically/)

此次更新前后宿主机可用内存约 1,262.8／1,274.1 MiB，高于 512 MiB 门槛；三个服务资源限额保持原值，无 OOM。全部 12 个容器的 ID、运行／健康状态、启动时间与重启次数保持一致，原 9 个容器的重启策略未改；API `UP`、两域 worker `ready`、工作管家 cloud service `active`。没有执行容器重启／重建、主机／Docker 重启模拟，故该记录证明策略配置已生效，不宣称实际重启恢复演练已完成。本部署仍是课程开发版演示，不宣称生产可用性或高并发能力。

## 4. 路由与旧业务保护

只有新 web 容器加入既有 `personal-qq-dot_default` 代理网络；API 使用本项目内部网络，models 与 API 共用网络命名空间。主机新增监听仅为 `127.0.0.1:18088`；主机没有新增 8088／8091／8092 的公网监听。

在确认新域名只解析到 `43.165.172.6` 且原配置没有同名站点后，仅向既有 Caddyfile 追加：

```caddyfile
faq.43.165.172.6.sslip.io {
    encode zstd gzip
    reverse_proxy ecommerce-faq-web:8080
}
```

原 Caddyfile 的 344 字节全部作为原样前缀保留；写入保留原 inode，避免单文件 bind mount 仍指向旧文件。候选内容先验证，再原位写入，重新核对挂载内容哈希，验证通过后只执行 `caddy reload`；没有重建或重启现有代理容器。

- 原配置 SHA256：`4a52b571c4f55cf47d15526dda2ad71355008889a2de2285bea592fec3e15de7`。
- 新配置 SHA256：`4138c2761ad8820fdc3a4e69eb05d1aa203c78e1d14c732efadbfa6f10cc6431`。
- 原配置备份存放于本项目远端 `private/`，目录 0700、备份文件 0600；未输出其内容。

修改前后原 9 个容器的 ID、运行状态和 health 均一致，`qq-work-butler-cloud.service` 保持 active。原 `qq-work-butler-chat` 的 unhealthy 是部署前就存在的状态，本次未擅自修复，也未将其归因于 FAQ 平台。

## 5. 已验证的真实行为

| 检查 | 结果 |
| --- | --- |
| 公网 HTTPS / 主机名 / 证书链 | 严格校验通过，TLS 1.3；证书到期时间 2027-03-06 19:03:42 UTC |
| 首页、JavaScript、CSS、图片 | 当前 subeach 六份静态文件均 HTTP 200，SHA256 与本地 dist 一致；含两张 subeach PNG |
| 中文模型列表 | 仅 BM25 与本次实际加载的 FAQ FT 为 ready |
| 商品模型列表 | 仅商品 BM25 与本次实际加载的商品 FT 为 ready |
| 中文 FAQ 请求 | HTTP 200，返回真实 FT modelVersion |
| 商品请求 | HTTP 200，目录总数 500；`Panasonic ErgoFit Wired Earbuds` 首项为 `us:B003ELYQJI` |
| 跨任务模型 ID | HTTP 422，Java JSON 错误与状态码经过 Nginx 后保留 |
| Nginx 429 | 实际突发元数据请求触发，返回 JSON 中文提醒 |
| Nginx 502/503/504 | 配置为仅 API 路径的 JSON 错误页，未用停旧业务的方式强造这些状态 |
| 模型进程离线 | 已在本地独立链路验证：请求报错，不伪装为 BM25 成功 |

云端 localhost HTTP 验证只覆盖单次请求；配置启用了 Secure session cookie，不能因 HTTP 客户端不回传该 Cookie 就判定会话实现失败。subeach 更新后，主智能体已在真实公网 HTTPS 完成浏览器交互回归，详见第 8 节的独立记录。

## 6. 运维、更新与回滚范围

只查看本项目：

```bash
cd /home/ubuntu/ecommerce-faq/releases/20261207-two-models-r1
sudo -n docker compose --project-name ecommerce-faq --env-file deploy/cloud/runtime.env -f deploy/cloud/compose.yaml -f /home/ubuntu/ecommerce-faq/web-releases/20261207-subeach-r3/deploy/cloud/web.override.yaml ps
```

停止本项目时使用同一 Compose 文件和 project，仅停止这三个服务；`unless-stopped` 保留这种显式停止状态，不会在 Docker 重启后擅自启动。不要执行全局 prune，不操作工作管家卷、目录或数据库。若需要回滚公网路由，先确认当前 Caddyfile 仍与上述新 SHA 一致，防止覆盖其他人的后续修改；再原位恢复本次私有备份、校验、reload。代理容器仍不需要重建。

后续实验结果可按主智能体冻结的 JSON 小文件增量更新，并记录新增哈希；不需要重新上传全部模型。当前包内结果是发布时开发实验快照，不能据部署成功推断三种子、教师或封存测试已经完成。模型权重或知识快照若改变，应生成新的 profile、哈希和索引版本并重做资源／功能验证。

## 7. 证据位置

本地 `work/deploy/` 保存 `base-image-lock.json`、`built-image-lock.json`、`deployment-deltas.json`、`localhost-smoke.json`、`warm-smoke.json`、`caddy-route-change.json`、`public-https.json`、`final-host-check.json`，以及本次的 `restart-policy-before.json`、`restart-policy-change.json`。远端对应变更证据为本项目 `logs/restart-policy-change.json`；初始发布包含 `release-manifest.json`。重启策略证据含三服务精确命令、变更前后源码哈希、全部 12 容器对照及内部健康检查结果。这些都是实际运行记录，不是预填结果。

## 8. subeach r2 前端独立版本发布（历史）

已读取前端会话的 `work/supervision/message-05-frontend-ready.txt` 与 `message-06-subeach-ready.txt`，确认操作反馈和品牌改造均已交付、停止编辑。部署只使用已构建的完整 `frontend/dist`，没有修改 `frontend/src`／`frontend/tests`，没有重新生成或替换图片。

- 新静态版本目录：`/home/ubuntu/ecommerce-faq/web-releases/20261207-subeach-r2/`。
- 静态内容为 6 文件、2,181,568 字节：`index.html`、`assets/index-BDSb_pBH.js`、`assets/index-Cj0jPGfc.css`、`assets/subeach-logo.png`、`assets/subeach-coast.png` 和保留的 `assets/chat-companion.png`。两张 subeach 图片保留 RGBA PNG 格式。
- 白名单包仅包含这些静态文件、原 web Dockerfile／ignore 和未经改变的 Nginx 配置，不含 API、模型、实验或私有配置。压缩包 1,808,914 字节，SHA256 `a35a664374aa79e7f3a3e00188ce85e335ea1294cfd5e5ff1e4761cb96349c63`；manifest SHA256 `e07ecf711368ec91ad5482856af0aebe0c24203a712108bc9bcb57744c2a097d`。
- 构建仍使用第 2 节原 Nginx digest；独立 BuildKit helper 固定 digest、限制 384 MiB 内存／同额 memory+swap、0.5 CPU。web 构建约 5.51 秒，构建期间宿主机最低可用内存 1,218.6 MiB；完成后移除本次 helper 和独立构建网络，未执行全局清理。
- 通过 Compose／Nginx 语法检查后，使用原 base Compose 加本版本 `deploy/cloud/web.override.yaml`，执行 `up -d --no-deps --pull never web`。仅本项目 web 被替换，切换命令约 1 秒；该时间不是无中断可用性或吞吐指标。
- 新 web 容器 ID：`20c94b7e22ad34095b3ddc2b3b4943f6768ac10059ce36140764d0bd586e037f`。除旧 web 外的 11 个容器，其 ID、镜像、运行／健康状态、启动时间、重启次数、资源与策略均未变化；三个 FAQ 服务继续为 `unless-stopped`。API `UP`、两个 CPU worker `ready`，工作管家 cloud service `active`。

公网 HTTPS 从服务器和本机分别请求全部六份文件，均为 HTTP 200、严格证书校验通过，SHA256 与本机当前 dist 逐文件相同；首页 `<title>` 以 `subeach` 开头。静态资源校验和后续浏览器交互回归分别留存证据。

2026-12-07 05:03（Asia/Taipei），主智能体完成 8 项公网浏览器检查，记录为 `experiments/checks/subeach-cloud-browser.json`，status=passed、pageErrors=[]。检查涵盖品牌与两张素材、真实 FAQ 模型／澄清／Secure Cookie、本机待办及实际红点、FAQ 两模型对照、真实商品两模型排序及来源、分开的 FAQ／五路商品开发实验、390px 手机布局。

第 8 项是在独立浏览器 context **明确注入一次 HTML 503**，检查安全错误提示后重试真实 HTTPS 后端且无重复用户消息；记录 `affectsServer=false`。这不是云端服务实际故障，也不能拿来统计线上失败率或性能。43 秒、1440×960 的真实公网录屏已通过核验：`experiments/checks/subeach-video.json`，视频为 `outputs/subeach_公网演示.webm`。这些证据属于功能／交付验收，不是新模型质量或云端延迟 benchmark。

新 web override SHA256 为 `84e7766db73f41a60a3b271fc8298bf4e8781e2282c7ea4dcc9a4c45d05baef4`；对应回滚 override 为 `3561134b11430e52111fe22de4033f8f5291ca9f7e34116817c2a314af74606e`。本地副本在 `deploy/cloud/web-releases/`，云端副本在新版本 `deploy/cloud/`。原 release 的 dist、Compose、Nginx、`runtime.env` 和 Caddy 配置均通过前后哈希比对保持原样，旧 web image 也仍存在。

当时使用 Compose 操作 r2 需带上该版本的 web override；只使用原 base 文件会重新选择 r1 镜像。下面是 r2 回滚至 r1 的历史命令，**未实际执行；当前 r3 回滚应使用第 9 节命令**：

```bash
cd /home/ubuntu/ecommerce-faq/releases/20261207-two-models-r1
sudo -n docker compose --project-name ecommerce-faq --env-file deploy/cloud/runtime.env -f deploy/cloud/compose.yaml -f /home/ubuntu/ecommerce-faq/web-releases/20261207-subeach-r2/deploy/cloud/web.rollback.yaml up -d --no-deps --pull never web
```

证据：本地 `work/deploy/subeach-web-before.json`、`subeach-web-release-events.jsonl`、`subeach-web-release.json`、`subeach-web-public-local.json`；远端新版本 `deployment-record.json` 以及本项目 `logs/subeach-web-release.json`、`logs/active-web-release.json`。可复现白名单打包入口为 `deploy/cloud/package_web_release.py`，构建与切换过程的资源和阶段日志保存在本项目 `logs/subeach-*.log`。

## 9. subeach r3 多种子汇总与开发结果增量

2026-12-07 05:21（Asia/Taipei）发布 `20261207-subeach-r3`。父任务已完成前端格式、lint、类型与构建，本次使用完整 dist 发布；新增 `frontend/tests/experiment-summary.e2e.mjs` 和对应 package script，未为测试修改前端组件或真实实验指标。

新增测试 5 项全部通过：真实本机开发接口的 5 方法汇总、hard 三种子 `0.7396 ± 0.0011`、逐 run 数值与验证回退初始化标签；另用明确标识且只在浏览器拦截的 UI 夹具覆盖零分与未完成 null、单基线无伪标准差、三类错误汇总结构拒收后重试恢复。390px 布局没有页面横向溢出。夹具不写入实验文件，不代表训练成绩或真实服务器故障。既有 `test:feedback` 13 项与 `test:products` 5 项也全部通过；独立审查确认了真实数据与夹具边界。

- 新目录：`/home/ubuntu/ecommerce-faq/web-releases/20261207-subeach-r3/`；保留 r2 目录、六份旧静态文件和旧镜像。
- 六份静态文件包含 `assets/index-DMpFFspb.js`、`assets/index-BeXWtfB3.css` 和原三张 PNG；未修改图像或品牌素材。白名单压缩包 1,809,971 字节，SHA256 `54c7120ac291bb540037c4432ecee8acf30332ed80058fedc505055f8fd7ff44`；manifest SHA256 `157bba1814c554f9d5c7ad9fc55bd0bc71841550b31d0da4f71aa3cabe075e35`。
- 沿用固定 Nginx digest，在独立 384 MiB／0.5 CPU BuildKit helper 中仅构建 web；构建约 6 秒，期间宿主机最低可用内存 1,223.9 MiB。helper 与独立网络随后清理，未执行全局 prune。
- Compose／Nginx 语法检查通过后，仅执行 `up -d --no-deps --pull never web`。新 web ID `4e2ab5b56c1cad0893537b714864943f456afd4d87b9c378dc58db7071f34e68`。其余 11 个容器 ID、镜像、启动时间、状态、资源、重启计数和策略均未改变；三个 FAQ 服务仍为 `unless-stopped`。API `UP`、两个 worker `ready`，旧 cloud service `active`；既有 chat unhealthy 状态不变。
- 原 base Compose、runtime.env、Nginx、Caddy 以及 r1／r2 静态文件前后哈希均保持一致；没有改变 API、模型、镜像基础版本或代理路由。服务器和本机分别通过严格 HTTPS 校验全部六份静态文件，公网 SHA 与打包快照及本机 dist 相同。

随后仅新增 base release 下的 `experiments/benchmarks/collections/esci-us-multiseed.json`，SHA256 `8e283c5637c98d9e8846b7438dc9353aaab090b676604e1d66a789ffbcf63191`。这是冻结时 **10／11 个 run、5 方法、status=training 的 development 快照**，所有行 `testEvaluated=false`；未上传测试标签或宣称实验已全部完成。每行成绩和 result SHA 已与本地真实 artifact 对照，完整方法均值与样本标准差由 per-seed 成绩复算；scratch 当时仅 2／3 种子，其汇总保留 null。线上 JSON 与候选快照完全相同，catalog 可枚举新集合；API 动态读取，无需重启。原 `esci-us-stage1.json` 保持 SHA256 `7b833ee426155d7f907bb38931dce24f9ed2de7e01db4e6879f933df991b2c42`，同步前后全部 12 容器不变。此 10-run 快照随后由第 10 节的最终结果替换，历史证据与备份保留。

当前 override SHA256 为 `2c61d7f26928459e12cd30c3e512c78ce70a6af7f31768cf6f8bd82678d39c62`；r3 rollback SHA256 为 `84e7766db73f41a60a3b271fc8298bf4e8781e2282c7ea4dcc9a4c45d05baef4`，明确指向此前正在运行的 **r2** 镜像。本地副本位于 `deploy/cloud/web-releases/20261207-subeach-r3.{override,rollback}.yaml`。需回滚时只操作 web；本次未实际执行回滚：

```bash
cd /home/ubuntu/ecommerce-faq/releases/20261207-two-models-r1
sudo -n docker compose --project-name ecommerce-faq --env-file deploy/cloud/runtime.env -f deploy/cloud/compose.yaml -f /home/ubuntu/ecommerce-faq/web-releases/20261207-subeach-r3/deploy/cloud/web.rollback.yaml up -d --no-deps --pull never web
```

证据：`work/frontend-summary/experiment-summary-tests.json`、`work/frontend-feedback/feedback-tests.json`、`experiments/checks/products.json`；部署为 `work/deploy/subeach-r3-deployment-record.json`、`subeach-r3-events.jsonl`、`subeach-r3-public-local.json`，数据为 `esci-multiseed-dev-r3-source-proof.json` 与 `esci-multiseed-dev-r3-sync.json`。远端不可变版本含 `deployment-record.json`，版本日志为 `logs/20261207-subeach-r3*.json*`，当前指针为 `logs/active-web-release.json`。r3 新汇总表首次公网浏览器验收于 2026-12-07 05:24（Asia/Taipei）通过，随后在最终结果发布后重新验证；当前证据 `experiments/checks/subeach-cloud-summary.json` 与截图已更新为第 10 节的 11-run 开发／测试集合。第 8 节视频仍是 r2 功能录屏，不冒充 r3 新表录屏。

## 10. 最终开发与本地保留测试结果发布

2026-12-07 05:35（Asia/Taipei），11 路开发与 11 路本地保留测试均完成，并通过独立指标复算后，仅增量发布三个 JSON 集合。部署侧另将各行六项检索指标与保存的 result 文件逐一核对，检查 v3 计划 SHA、每个多种子 run 的结果 SHA、开发结果 SHA、全部方法的 seed 数量、均值与样本标准差。没有运行训练、重新评测、挑选最好 seed 或更改实验数字。

| 集合文件 | 实际 run 数 | 发布状态 | 数据划分 |
| --- | ---: | --- | --- |
| `esci-us-multiseed.json` | 11 | `development-complete` | development |
| `esci-us-multiseed-test.json` | 11 | `local-heldout-complete` | local-heldout |
| `esci-us-stage1-test.json` | 5 | `heldout-complete` | local-heldout，seed42 |

前两个集合各含 5 个方法；训练方法使用三个 seed，两个无需训练的基线各保存一行。开发集合 `testEvaluated=false`；两个保留测试集合为 true，全部 `officialTestUsed=false`。保留测试来自原官方 train 内按 query 组隔离的本地划分，不能称为 Amazon 官方测试成绩，也不是与全部预训练数据来源无重叠的独立泛化证明。完整测试集合的发布不意味着新增了在线模型；云端仍只加载第 1 节两个微调模型。

| 文件 | 本地冻结源及远端文件 SHA256 | 公网响应体 SHA256 |
| --- | --- | --- |
| `esci-us-multiseed.json` | `d271f7f9e1bd6e0916c4b810823357f769d953d881d4f1a8133311e39aabf47e` | `25a2f4c1cde9a2b2e71bed929efe2f3453eabb57f4944758e23a5c8ba25f13ec` |
| `esci-us-multiseed-test.json` | `36d280eb0aec95ce77a1ad5a0a136a29c676758f6e75f566f914dc80f9b4d1af` | `cb1d84daddf402f7a6242d3e8a01644964d5db0ee86baa8066f05457c98309be` |
| `esci-us-stage1-test.json` | `79f39d0cabdc3715ff375d6335db8bcd3f3d18b9dd092c6f28d08fdab6da1383` | `55d9f7e89d0d0b366be62cfa5f20edf51f704e41c7e4571e4e87569f98131e76` |

公网响应经 Java JSON 序列化，原始字节和格式不与磁盘文件相同，故分别记录哈希；三份响应解析后的 JSON 值与对应冻结源完全相同。本机与云端分别严格校验 HTTPS 后重取，得到相同的公网响应体哈希，catalog 可枚举三个集合。发布 manifest SHA256 为 `5a9176fd4668b574fc899dea0ba7af00fe4702b77b561146826eba15adcaa4fc`。

远端变更仅为 base release 下 `experiments/benchmarks/collections/` 的以上三个文件。先确认旧多种子开发快照的预期 SHA 并保存原文，再逐文件原子替换；没有把多次 API 请求说成跨文件事务。原 `esci-us-stage1.json` 开发集合保持 SHA256 `7b833ee426155d7f907bb38931dce24f9ed2de7e01db4e6879f933df991b2c42`。没有构建镜像、重启／重建容器或修改 Caddy、前端和模型；前后全部 12 个容器的 ID、镜像、启动时间、运行／健康状态、重启计数与策略均一致，三个 FAQ 服务继续采用 `unless-stopped`。

本地证据为 `work/deploy/esci-final-collections/manifest.json`、三个冻结源、`esci-final-collections-publication-record.json` 与 `esci-final-collections-public-local.json`。远端 `logs/esci-final-collections/` 保存 manifest、旧开发 JSON 备份、三份公网响应原文与 `publication-record.json`。最终公网浏览器回归已于 2026-12-07 05:36（Asia/Taipei）通过：`experiments/checks/subeach-cloud-summary.json` 保存 4 份快照，1440px／390px 分别验证 development 与 local-heldout 的 11 run／5 方法、真实均值／标准差、逐 run 与初始化回退标签，无页面横向溢出、无 JavaScript 错误；未拦截 API。两集合的浏览器响应 SHA 与上表完全一致。四张当前截图为 `outputs/subeach_公网开发汇总.png`、`subeach_公网测试汇总.png` 及对应的 `_手机.png`，已交由报告任务使用；它们是最终 11-run 快照。
