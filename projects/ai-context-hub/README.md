# AI Context Hub

AI Context Hub 是一个本地优先的项目上下文工作台。它把 Codex 可见对话轮次、Qoder memories 和仓库文档放进同一个可搜索索引，再由用户手工选择证据，生成有 Token 预算和来源清单的上下文包。

它不会把内容上传到远程服务。索引、搜索、隐藏和导出不会修改 Codex 或 Qoder 源文件；只有用户明确确认“清理重建”时，才会通过本机 Codex app-server 创建新任务并归档旧任务。

## Current MVP

- 只读扫描 Codex active/archived rollout JSONL，仅提取 user/assistant 可见消息
- 只读扫描 Qoder `memories/**/*.md`
- 索引指定仓库的 `README.md`、`AGENTS.md`、`PROJECT_CONTEXT.md` 等顶层上下文文件和 `docs/**/*.md`
- 使用 Git 根目录、远端仓库名、路径别名和 Qoder project slug 关联项目
- 使用 SQLite FTS5 提供本地全文搜索
- 支持先按项目、再按 Codex 会话筛选，并结合来源和关键词逐条查看、勾选
- 支持按轮次清理 Codex 任务：先创建并验证新任务，再归档旧任务；失败时保留旧任务并归档不完整的新任务
- 支持把不想带入交接的条目从本地索引视图中隐藏，并可随时恢复
- 按 20K、50K 或 100K Token 预算生成确定性上下文包
- 支持 `verbatim` 完整导出和 `compact` 确定性精简导出；精简模式不调用模型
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
python -m ai_context_hub search "release command" --project ai-tools --session SESSION_ID
python -m ai_context_hub search "decision" --source qoder --source document --json
python -m ai_context_hub bundle --project ai-tools --query "context" --token-budget 20000
python -m ai_context_hub bundle --project ai-tools --query "handoff" --mode compact --max-item-tokens 3000
```

也可以使用搜索结果显示的稳定 ID 精确选择：

```powershell
python -m ai_context_hub bundle --id ITEM_ID_1 --id ITEM_ID_2 --name ai-tools
```

如果某些 Codex turns 或历史记忆会干扰当前交接，可以只在 AI Context Hub 的索引视图中隐藏它们：

```powershell
python -m ai_context_hub hide --id ITEM_ID_1 --reason "stale context"
python -m ai_context_hub search "old decision" --include-hidden
python -m ai_context_hub restore --id ITEM_ID_1
```

隐藏不会修改 Codex rollout、Qoder memory 或仓库文档；刷新索引后仍按稳定 Context ID 记住隐藏状态。

## Repair A Codex Task

在工作台中选择项目和一个活动 Codex 会话，然后点击结果栏中的“清理重建”：

1. 默认保留所有未隐藏轮次，取消勾选不需要带入新任务的内容。
2. 确认新任务标题和保留/移除数量。
3. Context Hub 创建新任务、注入所选可见消息并重新读取验证；验证成功后才归档旧任务。

修复不会复制工具调用、工具输出、developer 指令或推理内容。旧任务正在运行时会阻止操作。任何创建、注入、命名、验证或归档错误都会触发回滚：旧任务保持可用，不完整的新任务被归档。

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
- Codex 写操作只通过本机 `codex app-server` 执行，不直接改写 rollout、SQLite 或会话索引
- 清理重建必须由用户在页面中逐步确认；成功前不会归档旧任务
- 索引库和导出包都应被视为敏感本地文件
- `--no-redact` 只适合完全可信的离线环境

## Tests

```powershell
cd projects\ai-context-hub
$env:PYTHONPATH = "src"
python -m unittest discover -s tests -v
```

测试覆盖跨来源项目关联、会话筛选、FTS5 搜索、增量数据库同步、预算导出、来源追溯、任务重建顺序、失败回滚以及 HTTP 同源保护。

## Next

- 按源文件 mtime/hash 跳过未变化的 rollout 和 memory 文件
- 提供可编辑、可持久化的项目别名规则
- 保存和恢复多套选择方案
- 支持按预算自动分卷并生成 paste order
- 增加确定性的上下文质量检查器
- 预留带来源引用的可选结构化模型摘要

完整设计见 [AI Context Hub Plan](../../docs/AI_CONTEXT_HUB.md)。
