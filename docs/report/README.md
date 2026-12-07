# 课程报告与实验内容稿

课程提交版使用指定 USTC LaTeX 项目的封面、校徽、版心与页眉。最终文件为 `outputs/subeach_电商客服问答系统实验报告.pdf`。提交包里的 `subeach_科大模板报告源码.zip` 包含主文件、校徽及 14 张图，可解压后独立编译。模板沿用 `ctex` 的 `fontset=windows`。在已安装对应中文字体和宏包的环境中，以 XeLaTeX 连续编译主文件两次，生成目录和内部链接。原主文件名 `智能机器人习题解答.tex` 与 USTC 项目副本一致。

构建脚本 `typeset_ustc.py` 使用从指定项目下载的原始 ZIP 和已审计的实验结果生成排版源码。已取得数据并按下文准备内容稿构建环境后，在工程根目录可运行以下命令。读者直接使用提交包中的 LaTeX 源码即可调整封面姓名、学号和院系。

```powershell
python docs/report/typeset_ustc.py --template work/template-original.zip --output-dir work/report-tex --zip outputs/subeach_科大模板报告源码.zip
```

## 阶段内容稿

这里是可提交Git的Word/PDF生成源码，不是用户指定USTC LaTeX模板。旧seed42开发报告保持不变；本生成器输出新的`subeach_真实商品三种子实验报告（内容稿）`，只有正式11个运行的开发/本地测试预测和独立重算齐全后才构建，不生成虚拟最终成绩。

在项目根目录使用E盘独立报告环境安装`requirements.lock.txt`。不要改训练环境的依赖。中文字体默认读取Windows微软雅黑；其他环境通过`FAQ_REPORT_FONT`及`FAQ_REPORT_FONT_BOLD`指定可嵌入的TrueType中文字体。缓存和临时文件仍按项目约定放E盘。

安装清单只含实际构建/数值复算的5个直接包及必要传递依赖：Matplotlib、NumPy、Pillow、python-docx、ReportLab。版本取自已运行环境的distribution metadata，并逐版本核查公开PyPI发布存在（见`dependency-evidence.json`）；没有因此宣称已在全新环境重装成功。旧环境包含的PyMuPDF 2.2及其ONNX/layout/networkx依赖仅作为`toolchain-full-observed.txt`历史证据，构建器不需要它们，也不要求复现者安装。PDF图片验证使用另行提供的原生Poppler；DOCX用可用Word/LibreOffice渲染，这些系统工具及中文字体不由pip清单安装。

```powershell
. .\deploy\local-env.ps1
# 使用项目内另建的报告环境运行；以下python指向该环境
python -m pip install -r docs/report/requirements.lock.txt
python docs/report/build_v3_report.py --check-inputs
```

`--check-inputs`只检查文件是否存在，不读取sealed查询或运行模型。缺少产物时返回`ready:false`和清单，不创建报告。

训练与一次性本地测试由实验入口完成。全部测试执行结束后再运行下列只读分析，不能把分析命令当作评测触发命令：

```powershell
python docs/report/audit_product_results.py
python docs/report/audit_product_results.py --heldout
python docs/report/audit_teacher_results.py
# 新版subeach录屏已实测43秒；旧品牌录屏不代替此文件
python docs/report/build_v3_report.py --output-dir outputs --video-evidence experiments/checks/subeach-video.json
```

最终`--heldout`审计读取已存在的预测和标签来独立重算；确认全部声明结果文件齐备后才打开本地sealed内容，不调用模型，也没有人工审批回执。`build_v3_report.py`读取审计与结果文件，不读取sealed原始查询。报告构建校验当前结果/预测SHA和独立审计一致，防止用旧审计搭配新结果。

需要交付副本时显式传`--delivery-dir`，路径由当前工作区提供，源码不写个人机器目录。真实远程仓库创建后可用`--git-url`写入；未提供则明确尚未创建，不编造链接。

## 源码包之外的输入

源码ZIP按Git非忽略文件打包，`work/`、`artifacts/`、`outputs/`及大型原始数据不在源码包中。**仅clone或解压源码不能直接生成当前完整报告。** 生成器不自动训练、下载权重、重录视频或重做公网验证；输入缺失会列出文件并停止。

| 输入位置 | 恢复/生成方式与边界 |
| --- | --- |
| `data/processed/webfaq-expanded-v1/`与`data/processed/esci-us-products-v1/` | 按`data/sources/prepare_webfaq_expanded.py`、`prepare_esci_products.py`及数据README取得固定revision原始数据并预处理；需要manifest与分区文件，不能手填指标 |
| FAQ四路结果：`experiments/stage2/bm25-char-webfaq-expanded/result.json`、`artifacts/*webfaq-expanded-s42/` | 运行`ml/README.md`的扩量BM25/`ml.faq_ml.train_retrieval`入口，或恢复对应真实原始结果与完整预测。新旧probe不可混用 |
| ESCI十一运行：各配置`output_dir`下`config.json`、`result.json`、`predictions.json`、`sealed-test-result.json`、`sealed-test-predictions.json` | 按固定v3配置运行`ml.faq_ml.product_ranking`；只在已选检查点固定后用`ml.faq_ml.evaluate_product_plan`完成一次实际本地测试。`experiments/stage2/runs/`归档可保留小型原始结果证据；构建器当前按配置output_dir读取，不会把归档目录自动当成权重目录 |
| `work/review/product-v3-development-audit.json`、`product-v3-heldout-audit.json` | 使用本目录`audit_product_results.py`及`--heldout`重算已有输出；需要相应processed数据，检查初始化回退时还需该run的初始/最佳权重。审计不启动推理，会创建输出目录 |
| `outputs/subeach_公网演示.webm`及`subeach_公网*.png` | 从本次电子交付媒体恢复到证据JSON所列相对位置；若重新录制/截图，须同步真实验证JSON，不伪造旧录屏。视频与截图不随源码ZIP提供 |
| `experiments/checks/subeach-video.json`、`subeach-cloud-browser.json`、`subeach-cloud-summary.json` | 已保存的真实录屏/浏览器验证记录；截图时刻与模型/集合范围由文件说明。新环境不能仅凭复制JSON宣称已部署自己的公网平台 |
| 中文字体、原生Poppler、Python环境 | 字体与Poppler为外部工具；Python构建依赖见锁文件。未宣称已在全新环境重新安装验证 |

教师资源探针的既有聚合结果及早期数据/输入审计已保存在`evidence/`，报告可直接读取。若要重新审计教师，需要`experiments/teacher-probes/*/`原始分数/配置和训练数据，再运行`audit_teacher_results.py`；重做探针使用`ml.faq_ml.teacher_probe`及两份固定probe配置，不属于报告构建步骤，也不是本轮学生蒸馏成果。历史HTTPS记录仅保存去除响应正文、会话ID与私有连接信息的聚合副本`evidence/public-https-summary.json`。

GPU attention存在非确定性，重新训练不保证逐位复现原始分数；要精确重建本次内容，应恢复带SHA的本次原始产物，不能把新训练结果冒充旧记录。最终文档的provenance JSON列出实际使用的输入与交付物SHA。

本次11路独立dev/test审计的聚合副本也在`evidence/product-v3-*-audit.json`，含实际均值/SD与预定CI、没有原始封存问题/标签。恢复本次完全相同的原始产物后，可将这两份副本放回上述`work/review/`位置重建本次报告；生成器仍核对结果/预测SHA。若使用新训练产物，必须重新独立复算，不能沿用旧审计冒充通过。

## 内容与统计

- 商品主表分别展示dev与本地holdout，三个训练方法报告42/43/44全部结果以及mean±sample SD（ddof=1）。BM25和冻结BGE各一次，不制造SD。
- Scratch方案允许按dev回退初始化：epoch0明确标为未更新权重，完整训练成本照实计入，不能把初始化回退称为训练增益。
- 逐seed保留两项预定对比：hard-I−frozen、hard-I−random-I；5000次成对query bootstrap的95%区间条件于该模型对，不是训练seed置信区间，也不做评后择优。
- WebFAQ与商品是不同任务，历史seed42结果独立列出，不跨任务平均。
- 教师128query/2812pair只记实际资源与标签一致性，不写成学生蒸馏效果。云端每任务一个FT加BM25。新版subeach视频时长只读取其实际验证文件；历史知答32.84秒录屏不替代新版录屏。
- 按选题、数据、模型、优化、对比量化、视频、创新七项映射证据。模板未取得可读源码，始终标明内容稿、待最终套版。

## 校验与排版

先运行Ruff和`--check-inputs`检查源码与输入，不提前构建。实际构建后必须将PDF逐页渲染，检查图表、文字和分页；DOCX需有独立Word/LibreOffice渲染证据才能声称分页已验证，不能以PDF检查替代。

本次成稿已完成：PDF实际21页，与21个逻辑页面一致，已逐页查看三张联系表，并放大检查架构页、测试主表、配对CI和最终公网看板页，未观察到裁切、重叠或意外分页。全部30个方法汇总单元、66个逐run指标、18个CI/差值及43秒视频时长共115项格式化数值在PDF文字与DOCX XML中均匹配独立审计。DOCX ZIP/XML/必要内容检查通过，**Word实际分页未验证**；未启动Windows UI或Word自动化。证据为`outputs/subeach_报告验证.json`。PDF仍为内容稿，未套用用户指定USTC模板。

`verify_v3_report.py --poppler-bin <原生Poppler工具目录>`只进行PDF渲染及DOCX结构检查，输出逐页PNG、联系表和`checks.json`；联系表还需实际视觉审阅。当前没有可用无UI Office转换器且主任务禁止启动Windows窗口自动化，因此DOCX分页不会标为已验证；PDF逐页检查可独立完成。验证器使用已锁Pillow与原生Poppler：若该发行版未带`pdftotext`，会复用现有环境可选PyMuPDF做文字坐标提取，并在检查结果中注明；不自动安装它或其依赖。当前Windows运行时只有`pdfinfo`/`pdftoppm`，本次因此采用已有PyMuPDF提取文字、原生Poppler渲染图像。

共享正文位于`stage2_content.py`，只用于复用已核查的数据/模型说明与历史图表；新主表和统计在`build_v3_report.py`中。`report_layout.py`只负责排版，不读取模型或业务数据。

## 数据与输入审计的固定证据

`evidence/`保留ESCI、WebFAQ扩量、英文BGE输入合同和商品BPE的实际聚合审计结果，不含原始商品文本、封存问题或标签。`source-manifest.json`记录历史来源与SHA；正文从这些小型可提交副本读取。对应4个`audit_*.py`在本目录保留可执行副本，只有格式调整与必要import声明，结果仍写`work/review/`，不会自动替换固定证据。

这4个来源/模型输入审计使用项目训练环境及已获取的数据/模型，需要其PyArrow、PyTorch、Transformers等依赖；它们不属于Word/PDF构建环境，故未加入报告依赖清单。历史`audit_esci.py`曾读取sealed文件行并用正则仅提取ID/来源组做结构隔离核验，没有评估测试标签或模型分数；现在仅保留源码和聚合结果，最终测试之前不重复运行此历史脚本。当前默认开发指标审计不打开sealed文件，`--heldout`仅在实际全套测试输出完成后分析。
