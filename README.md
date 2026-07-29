# AI Tools

这是一个本地 AI 工具集项目，包含可迁移上下文导出工具和 AI 客户端运行时辅助工具。

## Projects

| Project | Purpose |
| --- | --- |
| `projects/codex-memory-exporter` | Export or manually curate local Codex sessions into portable, copy-paste friendly context bundles. |
| `projects/qoder-memory-exporter` | Export local Qoder memories into portable, copy-paste friendly memory bundles. |
| `projects/api-key-proxy` | Manage authorized API key references and forward OpenAI-compatible traffic through an optional HTTP egress proxy. |

## Planning

- [Requirements](docs/REQUIREMENTS.md)
- [Roadmap](docs/ROADMAP.md)

## Quick Start

Codex sessions:

```powershell
cd D:\work\ai-tools\projects\codex-memory-exporter
python -m unittest discover -s tests
$env:PYTHONPATH = "src"
python -m codex_memory_exporter inspect
python -m codex_memory_exporter export --output D:\work\ai-tools\exports\codex-memory
python -m codex_memory_exporter curate --output D:\work\ai-tools\exports
```

`curate` 会启动仅监听本机的三栏工作台，可搜索会话、逐轮勾选用户与助手对话、预估上下文体积，并导出原文或确定性精简包。仓库同时提供 `plugins/codex-session-curator` 作为 Codex 插件入口。

Qoder memories:

```powershell
cd D:\work\ai-tools\projects\qoder-memory-exporter
python -m unittest discover -s tests
$env:PYTHONPATH = "src"
python -m qoder_memory_exporter inspect
python -m qoder_memory_exporter export --output D:\work\ai-tools\exports\qoder-memory
```

Local API key proxy:

```powershell
cd D:\work\ai-tools\projects\api-key-proxy
$env:PYTHONPATH = "src"
python -m api_key_proxy init
python -m api_key_proxy keys add primary --env OPENAI_API_KEY_PRIMARY
python -m api_key_proxy check
python -m api_key_proxy serve
```

Codex 导出默认跳过系统/开发者指令和工具调用明细，只保留用户与助手可见对话；Qoder 导出默认只导出 memories，不导出 transcript。两个工具都会对常见密钥格式做脱敏。

API Key Proxy 默认仅监听本机，配置只保存环境变量引用，不保存 API Key 值；它用于授权 Key 的集中管理、合法故障切换和网络出口配置，不用于规避服务端封禁或限流。
