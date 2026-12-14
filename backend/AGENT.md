# 后端项目指南

本目录是多 Agent 代码评审系统的 Python 后端，使用 Python 3.12.16、FastAPI 和 uv。后端负责接收代码片段、文件与 GitHub PR 差异，利用 Tree-sitter 提取上下文，异步调度安全、逻辑与边界、性能、规范符合度四类评审 Agent，完成规则聚合、语义去重、冲突仲裁、报告生成和可追溯记录。

项目任务支持手动、定时和 GitHub Webhook 触发。定时评审在计划到期且目标版本相较上次实际评审变化时创建任务，版本相同时跳过。Webhook 对同一 PR 的同一提交版本只创建一次任务。保存实际评审版本、配置快照和触发来源。

网络 I/O 统一采用异步 API。通过 `asyncio` 调度评审，通过 `httpx.AsyncClient` 访问 GitHub，通过 `openai.AsyncOpenAI` 调用模型，通过 `qdrant_client.AsyncQdrantClient` 按项目检索规范。流式网络响应采用 `async for`，SSE 通过 FastAPI 的 `StreamingResponse` 发送。

后端系统源代码、测试、实验相关代码、实验数据、SQLite 数据库文件、上传文件和本地运行产物都必须放在本目录中。数据库、上传文件、日志和临时导出等运行时数据统一归入 `runtime/`，并按 Git 忽略规则排除；实验所需的可复现代码与应纳入版本控制的数据应使用清晰的子目录和 README 说明。

## 目录结构

```text
backend/
├── src/code_review/       # 可部署后端包：API、核心配置、评审编排、输入、解析、持久化、知识检索、报告和提示词加载
├── prompts/               # 版本化的 Agent 提示词模板
├── migrations/            # Alembic 数据库迁移
├── tests/                 # 与 src 结构对应的单元、集成和 API 测试
├── experiments/
│   ├── configs/           # 实验组别、随机种子和模型参数
│   ├── runners/           # 主对照、消融和批量实验入口
│   ├── metrics/           # 指标计算
│   ├── runs/              # 原始运行输出和日志，不加入 Git
│   └── reports/           # 筛选后的指标表与论文图表，可加入 Git
├── data/
│   ├── datasets/          # AACR-Bench、ReviewBench 原始数据；目录保留但其中数据不加入 Git
│   ├── annotations/       # 人工复核真值及其文件，加入 Git
│   └── fixtures/          # 小型测试样本及其文件，加入 Git
├── runtime/
│   ├── sqlite/            # 本地 SQLite 数据库文件，不加入 Git
│   ├── uploads/           # 用户上传文件，不加入 Git
│   ├── logs/              # 服务和 Agent 日志，不加入 Git
│   └── exports/           # 临时报告导出，不加入 Git
└── scripts/               # 不属于业务包或实验的维护命令
```

`src/code_review/` 内按职责再分为 `api/`、`core/`、`review/`、`ingestion/`、`parsing/`、`persistence/`、`knowledge/`、`reports/` 和 `prompting/`。实验可复现的配置、代码、人工标注、测试样本和正式报告应纳入版本控制；原始数据集、运行输出、数据库、上传文件和日志不得纳入版本控制。

依赖清单位于 `pyproject.toml`，锁文件为 `uv.lock`，虚拟环境为 `.venv/`。工程本身是可安装包（`uv sync` 时以 editable 方式装入 `.venv`，IDE 将解释器指向 `.venv` 即可解析 import）。常用命令：`uv sync --all-groups`、`uv run pytest`、`uv run ruff check . && uv run mypy .`。后端 lint 由 Ruff 和 mypy 共同完成，分别检查语法/代码质量与静态类型。每次判定一个需求完成，或完成用户反馈的 Bug 修复、微调修改时，必须运行一次上述 lint 命令，确认没有类型或语法错误。数据库访问使用 SQLite 与 SQLAlchemy；向量规范检索使用 Qdrant；模型调用使用兼容 OpenAI API 的客户端。实现与实验时必须遵守上级 `../AGENT.md` 的代码、注释、测试和可复现性规则。
