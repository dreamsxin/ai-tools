# AI Tools

这是一个本地 AI 工具集项目。第一个子项目是 `codex-memory-exporter`，用于把 Codex Desktop/CLI 的本地会话记录导出成 Markdown/JSON 包，方便在新账号或其他模型里复制粘贴恢复上下文。

## Projects

| Project | Purpose |
| --- | --- |
| `projects/codex-memory-exporter` | Export local Codex sessions into portable, copy-paste friendly memory bundles. |

## Quick Start

```powershell
cd D:\work\ai-tools\projects\codex-memory-exporter
python -m unittest discover -s tests
$env:PYTHONPATH = "src"
python -m codex_memory_exporter inspect
python -m codex_memory_exporter export --output D:\work\ai-tools\exports\codex-memory
```

默认导出会跳过系统/开发者指令和工具调用明细，只保留用户与助手可见对话，并对常见密钥格式做脱敏。需要完整原始 `.jsonl` 时，显式加 `--include-raw`。

