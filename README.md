# 社区慢病健康管理智能体 · 3号题

开题材料：[需求说明书](docs/01_开题/需求说明书.md) · [设计说明书](docs/01_开题/设计说明书.md) · [六天计划](docs/01_开题/六天计划.md) · [开发日志](docs/开发日志.md)

## 交作业

本机只从 `docs/作业/提交版` 取文件。按老师布置作业的日期查找，文件名采用 `月-日_材料名称.扩展名`。每天的日志各留一份，测试用例沿用同一张表。

| 日期 | 交付材料 |
|---|---|
| 12-29 | 第1天实训日志、设计说明书、需求说明书、项目计划 |
| 12-30 | 测试用例、第2天实训日志 |
| 12-31 | 知识库原始数据、第3天实训日志 |

老师在 GitHub 可以按提交查看进展，核对[开发日志](docs/开发日志.md)、[用例记录](docs/作业/测试用例.csv)和[第 3 天联调证据](docs/03_智能体/第3天联调.md)。开题底稿保存在 [详细版](docs/01_开题/详细版)。署名提交件、含学号的文件及本地知识库原件由本人在本机保管。

## 第 3 天 · 在患者页面演示智能体

今天已接入 LangGraph、Kimi 工具选择、SQLite 业务操作和独立确认卡。当前课堂入口固定为虚构居民 01，只使用演示问题。选择工具和生成知识回答会访问所配置的模型。

在 topic3 根目录使用 liveclass。已建库的电脑按以下步骤启动。首次准备知识库见下方本地复现说明。

    conda activate liveclass
    python -m pip install -r backend/requirements.txt
    python -m uvicorn backend.app.main:app --port 8033

打开 http://127.0.0.1:8033 ，先问“帮我补记昨晚八点的血压 123/78，看看上周记录，再约周五随访，摘要先别发”。保存测量后再说“随访改到周一上午”。最后点时段，刷新后可查看随访编号和本人草稿。检索、记录和随访可在同一条消息中发起，写入需要逐卡确认。业务自然语言需要模型配置，离线保留本地检索与已有卡片确认。

- 业务回放可运行 `python -m backend.check_day3`。测试临时库独立于网页运行库。
- 实际云端联调可运行 `python -m backend.check_day3_live`。测试会发送课堂模拟问题和资料片段，使用模型额度。
- [工具参数与测试记录](docs/03_智能体/第3天联调.md) · [真实模型调用顺序](docs/03_智能体/工具调用样例.csv) · [测试用例](docs/作业/测试用例.csv)

### 对照居民与医护两个页面

在启动服务的 PowerShell 窗口运行以下命令。第一行生成一次课堂演示口令，第二行供本人在本机查看，第三行启动服务。已有服务先按 Ctrl+C 停止。口令只用于本机课堂的只读医护入口。

    $env:DEMO_CLINICIAN_KEY = python -c "import secrets; print(secrets.token_urlsafe(24))"
    $env:DEMO_CLINICIAN_KEY
    python -m uvicorn backend.app.main:app --port 8033

打开居民页提交随访，记录申请号。另开窗口访问 http://127.0.0.1:8033/clinician ，输入本次口令，核对申请号和时间。居民能展开本人草稿，医护页显示“暂未分享”。演示医护为 doctor01，仅展示所负责居民的有效申请。完整回复和状态联动安排在第 4 天。

复跑手机和医护双端测试时，在项目根目录执行以下命令。浏览器测试依赖 Playwright 与本机 Chrome。

    python -m pip install playwright
    python -m backend.check_day3_mobile

## 历史开发步骤

第一天：带引用的知识问答原型。使用虚构场景，勿输入隐私。云端问答会发送问题及命中片段。

在 topic3 根目录使用 PowerShell：

    conda activate liveclass
    python -m pip install -r backend/requirements.txt
    python -m backend.app.rag.retriever
    python -m uvicorn backend.app.main:app --port 8033

需要本地已有 BAAI/bge-small-zh-v1.5 缓存。首轮只索引 11、12、14、17 四份正文。修改资料或参数后停服务重建。
使用环境变量 KIMI_API_KEY、KIMI_MODEL、KIMI_BASE_URL，或本机上级目录的 config.json（api_key、model、base_url）。无配置时只展示检索结果。

浏览器访问 http://127.0.0.1:8033 。试问“重庆市卫健委的资料中提到了哪类家用血压计？请引用原文。”，展开出处核对 12 号正文。另试“如何用Python编写游戏？”验证无依据提示。相似度下限 0.55 为初值，待评测。

## 第二天建库和抽检

使用 liveclass 环境，在 topic3 根目录执行以下命令，已有服务需重启加载新版索引。

    python -m backend.app.rag.retriever
    python -m backend.check10
    python -m backend.evaluate_retrieval
    python -m backend.seed_demo

第二天索引已扩至10篇，参数和对照结果见 [建库说明](docs/02_知识库/建库说明.md)。模拟业务库为 runtime/day2_demo.db。

## 第二天 · 本地复现

在项目根目录运行以下命令。先准备本地 BGE 缓存和 liveclass 环境。

    python -m backend.build_faq
    python -m backend.app.rag.retriever
    python -m backend.holdout --spoken
    python -m backend.check_scope
    python -m backend.seed_demo

第一条按100条索引从本地正文还原问答，逐行校验哈希。评测默认只跑检索，追加 --generate 会产生云端请求并覆盖同名结果。应用使用 ChromaDB chronic_v4，检索参数见 [建库说明](docs/02_知识库/建库说明.md)。

[详细开题材料](docs/01_开题/详细版)保留开题时的原始排版，交作业使用上方列出的日期版。

## 第二天复测与资料使用

第三方材料按本地使用处理。公开提交提供来源、版本、链接和校验值。仅在具备使用权限时按 topic3_data/本地资料校验.csv 放置对应原件及整理稿。保留行号后执行 python -m backend.build_faq 校验全部问答，再按上文建库。新克隆需自行准备资料。公开资料许可核对表记录各来源限制，北京市卫健委的[法律声明](https://wjw.beijing.gov.cn/sy_20013/202004/t20200401_1781806.html)将转载内容排除在其权属说明之外。历史提交曾包含资料，当前提交只调整最新版本。

在 liveclass 环境执行 python -m backend.holdout --spoken --generate --regression 复测，使用配置的云端服务。详见[验收记录](docs/02_知识库/第二天验收.md)。

### 换机恢复

在有权使用相应材料的机器上，准备含原件和按原行号整理的 05_正文 的 topic3_data 目录。只需本地资料校验表中列出的 20 个文件。在新仓库根目录运行以下命令，第一条的路径指向已备好的本地目录。

    python -m backend.restore_data "D:/课程资料/topic3_data"
    python -m backend.app.rag.retriever
    python -m backend.holdout --spoken --regression

在原电脑可直接运行 python -m backend.restore_data。脚本校验 20 个 SHA256 后生成 100 条 FAQ，缺件或版本不同会终止。抽检表用 UTF-8 片段哈希核对本地结果，详情见 docs/02_知识库/公开资料许可核对.csv。
