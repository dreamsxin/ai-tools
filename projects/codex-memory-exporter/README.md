# Codex Memory Exporter

把本机 Codex 会话导出成可迁移的 Markdown 包。目标是：换账号、换机器或换模型时，可以把导出的 `copy_paste_bundle.md` 或单个会话 Markdown 直接粘贴给新模型，快速恢复项目背景和历史决策。

## What It Exports

- Codex 本地会话：默认扫描 `%USERPROFILE%\.codex\sessions` 和 `%USERPROFILE%\.codex\archived_sessions`
- 会话索引：读取 `%USERPROFILE%\.codex\state_5.sqlite` 和 `session_index.jsonl` 中的标题、路径、时间、工作目录等元数据
- 显式记忆库：读取 `%USERPROFILE%\.codex\memories_1.sqlite` 的 `stage1_outputs` 表，如果为空会在导出包里注明
- 复制粘贴入口：生成 `copy_paste_bundle.md`、`index.md`、`manifest.json` 和 `sessions/*.md`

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

## Development

```powershell
cd D:\work\ai-tools\projects\codex-memory-exporter
python -m unittest discover -s tests
```

项目规划见 [docs/PROJECT_PLAN.md](docs/PROJECT_PLAN.md)。

