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

## 第二天复测与资料使用

第三方材料按本地使用处理。公开提交提供来源、版本、链接和校验值。仅在具备使用权限时按 topic3_data/本地资料校验.csv 放置对应原件及整理稿。保留行号后执行 python -m backend.build_faq 校验全部问答，再按上文建库。新克隆需自行准备资料。公开资料许可核对表记录各来源限制，北京市卫健委的[法律声明](https://wjw.beijing.gov.cn/sy_20013/202004/t20200401_1781806.html)将转载内容排除在其权属说明之外。历史提交曾包含资料，当前提交只调整最新版本。

在 liveclass 环境执行 python -m backend.holdout --spoken --generate --regression 复测，使用配置的云端服务。详见[验收记录](docs/02_知识库/第二天验收.md)。

### 换机恢复

在有权使用相应材料的机器上，准备含原件和按原行号整理的 05_正文 的 topic3_data 目录。只需本地资料校验表中列出的 20 个文件。在新仓库根目录运行以下命令，第一条的路径指向已备好的本地目录。

    python -m backend.restore_data "D:/课程资料/topic3_data"
    python -m backend.app.rag.retriever
    python -m backend.holdout --spoken --regression

在原电脑可直接运行 python -m backend.restore_data。脚本校验 20 个 SHA256 后生成 100 条 FAQ，缺件或版本不同会终止。抽检表用 UTF-8 片段哈希核对本地结果，详情见 docs/02_知识库/公开资料许可核对.csv。
