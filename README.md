# 社区慢病健康管理智能体 · 3号题

开题材料：[需求说明书](docs/01_开题/需求说明书.md) · [设计说明书](docs/01_开题/设计说明书.md) · [六天计划](docs/01_开题/六天计划.md) · [开发日志](docs/开发日志.md)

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

[详细开题材料](docs/01_开题/详细版)中的签名与日期栏供本人填写。
