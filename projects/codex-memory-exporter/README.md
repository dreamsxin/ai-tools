# Codex Memory Exporter

把本机 Codex 会话导出成可迁移的 Markdown 包，或在本地工作台里手工勾选会话与对话轮次后生成精简上下文。目标是：换账号、换机器或换模型时，可以把导出的 bundle 直接粘贴给新模型，快速恢复项目背景和历史决策。

## What It Exports

- Codex 本地会话：默认扫描 `%USERPROFILE%\.codex\sessions` 和 `%USERPROFILE%\.codex\archived_sessions`
- 会话索引：读取 `%USERPROFILE%\.codex\state_5.sqlite` 和 `session_index.jsonl` 中的标题、路径、时间、工作目录等元数据
- 显式记忆库：读取 `%USERPROFILE%\.codex\memories_1.sqlite` 的 `stage1_outputs` 表，如果为空会在导出包里注明
- 复制粘贴入口：生成 `copy_paste_bundle.md`、`index.md`、`manifest.json` 和 `sessions/*.md`
- 人工筛选入口：本地 Web 工作台按会话和用户/助手轮次勾选，生成 `curated_bundle.md`、`selection.json` 和 `manifest.json`

## Safety Defaults

默认模式只导出 `user` 与 `assistant` 消息，不导出 `developer`、系统指令、推理轨迹、工具调用参数或工具输出。导出文本会按常见格式脱敏 API key、token、JWT、AWS key、PEM 私钥等内容。

如果你需要审计或备份完整原始事件流，可以加：

```powershell
python -m codex_memory_exporter export --include-raw
```

原始 `.jsonl` 可能包含内部指令、工具输出、本地路径、终端输出、代码片段和密钥，请只保存在可信位置。

## Usage

在子项目目录运行：

```powershell
cd D:\work\ai-tools\projects\codex-memory-exporter
$env:PYTHONPATH = "src"
python -m codex_memory_exporter inspect
python -m codex_memory_exporter export --output D:\work\ai-tools\exports\codex-memory
python -m codex_memory_exporter curate --output D:\work\ai-tools\exports
```

### Curator Workbench

`curate` 解析并脱敏本地 rollout，然后在随机可用端口启动仅监听 `127.0.0.1` 的工作台。页面不会连接远程服务，也不会写入 Codex 的 SQLite、索引或 JSONL。

工作台提供两种导出模式：

- `原文`：保留每个已选轮次中的全部可见用户/助手消息
- `精简`：移除已知环境上下文块，保留用户消息，只保留该轮最后一条助手回复，并按配置截断过长助手消息

精简模式是可重复的规则处理，不是 AI 摘要。它不会自动提炼决策或待办，也不会修改当前 Codex task 的上下文。

常用启动选项：

```powershell
# 只加载最近 50 个 rollout，不自动打开系统浏览器
python -m codex_memory_exporter curate --limit 50 --no-open

# 只显示归档会话并固定本地端口
python -m codex_memory_exporter curate --scope archived --port 15831

# 关闭脱敏，仅在完全可信环境使用
python -m codex_memory_exporter curate --no-redact
```

常用选项：

```powershell
# 只看会话数量和来源，不读取正文
python -m codex_memory_exporter inspect

# 导出所有会话，生成 Markdown 包
python -m codex_memory_exporter export --output D:\work\ai-tools\exports\codex-memory

# 只导出活动 sessions 目录
python -m codex_memory_exporter export --scope active

# 只导出归档 archived_sessions 目录
python -m codex_memory_exporter export --scope archived

# 包含工具调用摘要，工具输出会按长度截断
python -m codex_memory_exporter export --include-tools

# 包含原始 jsonl 备份
python -m codex_memory_exporter export --include-raw

# 关闭脱敏，仅在完全可信环境使用
python -m codex_memory_exporter export --no-redact
```

## Output Layout

```text
exports/codex-memory/
  copy_paste_bundle.md
  index.md
  manifest.json
  memories.md
  sessions/
    2026-07-29_019fab91.md
  raw/
    ... only when --include-raw is used
```

`copy_paste_bundle.md` 是最适合直接喂给新模型的文件。文件很大时，可以先粘贴开头的 “Import Prompt” 和相关会话章节。

工作台每次导出创建独立目录，避免覆盖前一次结果：

```text
exports/codex-curated-20260729-083000/
  curated_bundle.md
  selection.json
  manifest.json
```

`selection.json` 记录源会话 ID、源文件路径和已选轮次 ID，便于复查和重建选择；因此导出目录仍应被视为敏感数据。

## Codex Plugin

仓库内的 `plugins/codex-session-curator` 提供 Codex skill，用于启动同一个本地工作台。仓库 marketplace 位于 `.agents/plugins/marketplace.json`，可通过以下命令注册：

```powershell
codex plugin marketplace add D:\work\ai-tools
```

当前 Codex 插件接口不提供内置压缩流程的拦截点，因此插件不会在 Codex 的“压缩会话”界面中增加复选框。它提供的是独立、可审计的选择与交接流程。

## Development

```powershell
cd D:\work\ai-tools\projects\codex-memory-exporter
python -m unittest discover -s tests
```

项目规划见 [docs/PROJECT_PLAN.md](docs/PROJECT_PLAN.md)。

