# AI Context Hub

AI Context Hub 是一个本地优先的项目上下文工作台。它把 Codex 可见对话轮次、Qoder memories 和仓库文档放进同一个可搜索索引，再由用户手工选择证据，生成有 Token 预算和来源清单的上下文包。

它不会把内容上传到远程服务，也不会写入 Codex 或 Qoder 的内部状态。

## Current MVP

- 只读扫描 Codex active/archived rollout JSONL，仅提取 user/assistant 可见消息
- 只读扫描 Qoder `memories/**/*.md`
- 索引指定仓库的 `README.md`、`AGENTS.md`、`PROJECT_CONTEXT.md` 等顶层上下文文件和 `docs/**/*.md`
- 使用 Git 根目录、远端仓库名、路径别名和 Qoder project slug 关联项目
- 使用 SQLite FTS5 提供本地全文搜索
- 支持按项目、来源和关键词过滤，并逐条查看、勾选
- 按 20K、50K 或 100K Token 预算生成确定性上下文包
- 输出 `context_bundle.md`、`PROJECT_CONTEXT.md` 和 `manifest.json`
- 默认对常见 API Key、访问令牌、JWT 和私钥进行脱敏

## Start The Workbench

```powershell
cd projects\ai-context-hub
$env:PYTHONPATH = "src"
python -m ai_context_hub --repo ..\.. serve
```

默认行为：

- Codex home：`CODEX_HOME` 或 `~/.codex`
- Qoder home：`QODER_HOME` 或 `~/.qoder`
- 索引库：`~/.ai-tools/context-hub/index.sqlite3`
- 导出目录：当前目录下的 `exports/`
- 服务地址：随机 loopback 端口

可以重复传入 `--repo`，同时索引多个仓库的项目文档：

```powershell
python -m ai_context_hub --repo ..\.. --repo ..\another-repo serve
```

## CLI

```powershell
python -m ai_context_hub --repo ..\.. index
python -m ai_context_hub projects
python -m ai_context_hub search "release command" --project ai-tools
python -m ai_context_hub search "decision" --source qoder --source document --json
python -m ai_context_hub bundle --project ai-tools --query "context" --token-budget 20000
```

也可以使用搜索结果显示的稳定 ID 精确选择：

```powershell
python -m ai_context_hub bundle --id ITEM_ID_1 --id ITEM_ID_2 --name ai-tools
```

## Output Contract

每次导出创建独立目录：

```text
context-hub-<project>-<timestamp>/
  context_bundle.md
  PROJECT_CONTEXT.md
  manifest.json
```

`manifest.json` 的 `schema_version` 当前为 `1`。每个条目包含 Context Hub ID、来源类型、来源引用、原始路径、更新时间、预计 Token 和是否因预算截断。

上下文包固定按 Qoder memories、仓库文档、Codex 对话轮次排列，让已提炼记忆和当前项目文档优先于聊天历史。首版不做模型总结，不会把推断伪装成项目事实。

## Security Boundary

- 服务只能监听 `127.0.0.1` 或 `localhost`
- 页面不依赖 CDN、远程字体或远程 API
- 默认不读取 Codex 工具调用、工具输出、developer 指令或推理内容
- 默认不读取 Qoder transcript、auth、config、cache、workspace 或 uploads
- 索引库和导出包都应被视为敏感本地文件
- `--no-redact` 只适合完全可信的离线环境

## Tests

```powershell
cd projects\ai-context-hub
$env:PYTHONPATH = "src"
python -m unittest discover -s tests -v
```

测试覆盖跨来源项目关联、FTS5 搜索、增量数据库同步、预算导出、来源追溯以及 HTTP 同源保护。

## Next

- 按源文件 mtime/hash 跳过未变化的 rollout 和 memory 文件
- 提供可编辑、可持久化的项目别名规则
- 保存和恢复多套选择方案
- 支持按预算自动分卷并生成 paste order
- 增加确定性的上下文质量检查器
- 预留带来源引用的可选结构化模型摘要

完整设计见 [AI Context Hub Plan](../../docs/AI_CONTEXT_HUB.md)。
