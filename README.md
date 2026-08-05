# AI Tools

本地优先的 AI 开发工具集：跨 Codex、Qoder 和仓库文档搜索项目上下文，手工整理成可追溯的迁移包，并为 OpenAI 兼容客户端提供可审计的本地运行时工具。

> 不再把整段历史聊天原样塞给新模型。先选出真正有用的会话和轮次，再生成一份可复制、可审计、可继续工作的上下文包。

<p align="center">
  <img src="docs/images/ai-context-hub/workbench-overview.png" alt="AI Context Hub：跨 Codex、Qoder 和仓库文档搜索并整理项目上下文" width="100%">
</p>

## Featured: AI Context Hub

一个只在本机运行的跨工具项目上下文工作台：

- 把 Codex 对话轮次、Qoder memories 和仓库文档聚合到统一项目
- 使用 SQLite FTS5 按项目、来源和关键词全文搜索
- 查看原始证据并手工勾选，不让模型替你决定哪些历史仍然有效
- 按 20K、50K、100K Token 预算生成 `context_bundle.md`
- 同时输出带来源索引的 `PROJECT_CONTEXT.md` 和 `manifest.json`

快速启动：

```powershell
cd projects\ai-context-hub
$env:PYTHONPATH = "src"
python -m ai_context_hub --repo ..\.. serve
```

完整说明见 [AI Context Hub](projects/ai-context-hub/README.md)。

## Codex Session Curator

一个只在本机运行的 Codex 会话整理工作台：

- 按标题、项目路径或 task ID 搜索历史会话
- 精确勾选要保留的用户/助手对话轮次
- 实时查看字符数与近似 token 数，避免上下文失控
- 选择原文或确定性精简模式，导出可直接交给新账号、Codex task 或其他模型的 Markdown
- 默认脱敏，不写入 Codex SQLite、索引或 rollout JSONL

快速启动：

```powershell
cd projects\codex-memory-exporter
$env:PYTHONPATH = "src"
python -m codex_memory_exporter curate
```

完整说明见 [Codex Session Curator & Memory Exporter](projects/codex-memory-exporter/README.md)。

清理不再需要的 Codex 会话：

```powershell
cd projects\codex-memory-exporter
$env:PYTHONPATH = "src"
python -m codex_memory_exporter clean
```

Cleaner 按项目显示活动与归档会话，支持搜索、多选和确认删除，并在 `CODEX_HOME/session-cleaner-trash/` 中保留恢复材料。

## Projects

| Project | Status | Purpose |
| --- | --- | --- |
| [AI Context Hub](projects/ai-context-hub/README.md) | MVP | 跨 Codex、Qoder 和仓库文档搜索、勾选并生成有预算的项目上下文包。 |
| [Codex Session Curator](projects/codex-memory-exporter/README.md) | Available | 搜索、勾选、精简、批量导出或安全清理本地 Codex 会话。 |
| [Qoder Memory Exporter](projects/qoder-memory-exporter/README.md) | Available | 把 Qoder 已提炼的 memories 导出为可复制的 Markdown 上下文包。 |
| [API Key Proxy](projects/api-key-proxy/README.md) | Available | 管理授权 API Key 引用，转发 OpenAI 兼容流量并配置合法 HTTP 出口代理。 |

## More Commands

刷新 Context Hub 索引并搜索：

```powershell
cd projects\ai-context-hub
$env:PYTHONPATH = "src"
python -m ai_context_hub --repo ..\.. index
python -m ai_context_hub search "release command"
```

批量导出 Codex 会话：

```powershell
cd projects\codex-memory-exporter
$env:PYTHONPATH = "src"
python -m codex_memory_exporter inspect
python -m codex_memory_exporter export --output ..\..\exports\codex-memory
```

导出 Qoder memories：

```powershell
cd projects\qoder-memory-exporter
$env:PYTHONPATH = "src"
python -m qoder_memory_exporter inspect
python -m qoder_memory_exporter export --output ..\..\exports\qoder-memory
```

启动本地 API 网关：

```powershell
cd projects\api-key-proxy
$env:PYTHONPATH = "src"
python -m api_key_proxy init
python -m api_key_proxy keys add primary --env OPENAI_API_KEY_PRIMARY
python -m api_key_proxy check
python -m api_key_proxy serve
```

## Safe By Default

- 大体积导出统一写入 Git ignored 的 `exports/`
- Context Hub 索引默认保存在用户目录，只监听 loopback，不把内容发送到远程服务
- Codex 默认只读取用户和助手可见消息，并对常见密钥形态脱敏
- Qoder 默认只读取 memories，不导出 transcript、auth、cache 或 workspace
- API Key Proxy 配置只保存环境变量引用，不保存 Key 值；它不用于规避封禁、地域限制或服务端限流

## Project Direction

- [Requirements](docs/REQUIREMENTS.md)
- [Roadmap](docs/ROADMAP.md)
- [AI Context Hub Plan](docs/AI_CONTEXT_HUB.md)
