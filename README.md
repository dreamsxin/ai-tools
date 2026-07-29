# AI Tools

本地优先的 AI 开发工具集：从 Codex/Qoder 中找回可迁移的项目上下文，并为 OpenAI 兼容客户端提供可审计的本地运行时工具。

> 不再把整段历史聊天原样塞给新模型。先选出真正有用的会话和轮次，再生成一份可复制、可审计、可继续工作的上下文包。

<p align="center">
  <img src="docs/images/codex-session-curator/curated-selection.png" alt="Codex Session Curator：选择会话轮次并预估上下文体积" width="100%">
</p>

## Featured: Codex Session Curator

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

## Projects

| Project | Status | Purpose |
| --- | --- | --- |
| [Codex Session Curator](projects/codex-memory-exporter/README.md) | Available | 搜索、勾选、精简或批量导出本地 Codex 会话。 |
| [Qoder Memory Exporter](projects/qoder-memory-exporter/README.md) | Available | 把 Qoder 已提炼的 memories 导出为可复制的 Markdown 上下文包。 |
| [API Key Proxy](projects/api-key-proxy/README.md) | Available | 管理授权 API Key 引用，转发 OpenAI 兼容流量并配置合法 HTTP 出口代理。 |

## More Commands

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
- Codex 默认只读取用户和助手可见消息，并对常见密钥形态脱敏
- Qoder 默认只读取 memories，不导出 transcript、auth、cache 或 workspace
- API Key Proxy 配置只保存环境变量引用，不保存 Key 值；它不用于规避封禁、地域限制或服务端限流

## Project Direction

- [Requirements](docs/REQUIREMENTS.md)
- [Roadmap](docs/ROADMAP.md)
