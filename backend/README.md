# 多 Agent 代码评审系统后端

后端工程使用 Python 3.12.16、FastAPI 和 `uv`。计划提供代码接入、评审任务调度、意见仲裁、报告与实验记录，通过 HTTP API 和 SSE 与前端通信。

后端网络调用采用 Python 异步接口。GitHub、模型服务和 Qdrant 分别使用 `httpx.AsyncClient`、`openai.AsyncOpenAI` 和 `qdrant_client.AsyncQdrantClient`。
