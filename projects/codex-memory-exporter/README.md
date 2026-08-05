# Codex Session Curator & Memory Exporter

把散落在本机 Codex 里的项目背景、关键决策和未完成事项，整理成新账号、新 task 和其他模型都能直接使用的上下文包。

<p align="center">
  <img src="../../docs/images/codex-session-curator/workbench-overview.png" alt="Codex Session Curator 桌面工作台总览" width="100%">
</p>

无需上传数据库。Curator 直接读取本地 rollout，在浏览器中按会话和对话轮次选择内容，最后生成 Markdown 与可审计的 JSON 清单；独立的 Cleaner 工作台可在明确确认后清理本地会话。

## Quick Start

需要 Python 3.11+。在子项目目录运行：

```powershell
cd D:\work\ai-tools\projects\codex-memory-exporter
$env:PYTHONPATH = "src"
python -m codex_memory_exporter curate
```

命令会打开仅监听 `127.0.0.1` 的本地工作台。选择轮次、确认体积和模式后，点击“导出上下文包”。

清理不再需要的会话：

```powershell
python -m codex_memory_exporter clean
```

Cleaner 按项目列出活动与归档会话，支持搜索、筛选和多选删除。提交前必须手动输入 `DELETE`；每次删除都会先在 `CODEX_HOME/session-cleaner-trash/` 下保存原 rollout、`state_5.sqlite` 快照、`session_index.jsonl` 快照和操作清单。

## Why Curate

完整历史通常包含大量环境信息、过程播报和已经失效的尝试。Curator 把迁移过程拆成三个可控动作：

1. **找到上下文**：按标题、项目路径、task ID 和活动/归档状态筛选会话。
2. **只保留有用轮次**：逐轮勾选，随时查看字符数和近似 token 数。
3. **生成可交接结果**：输出带 handoff prompt 的 Markdown、选择记录和结构化 manifest。

## Workbench

### 精确选择与体积预估

勾选状态、字符数、近似 token 数和处理模式始终在同一屏完成。精简模式会保留用户消息与每轮最后一条助手回复，并清理已知环境上下文块。

![选择轮次并切换精简模式](../../docs/images/codex-session-curator/curated-selection.png)

### 移动端也可复查

窄屏下通过“会话 / 对话 / 导出”切换工作区，适合在提交上下文前快速复查选择结果。

<p align="center">
  <img src="../../docs/images/codex-session-curator/mobile-turns.png" alt="Codex Session Curator 移动端轮次选择" width="390">
</p>

> README 截图使用合成会话数据，不包含真实 Codex 历史、项目路径或账号信息。

## Capabilities

| Capability | Behavior |
| --- | --- |
| Local discovery | 自动定位 `CODEX_HOME` 或 `~/.codex`，扫描活动与归档 rollout。 |
| Metadata | 读取 `state_5.sqlite` 和 `session_index.jsonl` 中的标题、时间、项目路径与模型信息。 |
| Turn selection | 会话全选、当前结果全选、单轮勾选和当前会话反选。 |
| Context budget | 实时显示会话数、轮次数、字符数和近似 token 数。 |
| Verbatim export | 只输出已选轮次中的可见用户/助手消息。 |
| Compact export | 移除已知环境块，只保留每轮最后一条助手回复，并支持长度上限。 |
| Audit trail | 生成 `selection.json`，记录源会话、源路径和稳定轮次 ID。 |
| Batch export | 仍支持将全部会话导出为 index、单会话 Markdown 和 copy-paste bundle。 |
| Session cleanup | 按项目查看会话，多选后从 rollout、线程数据库和会话索引中一致性移除。 |
| Cleanup backup | 每次清理生成独立备份，保留原文件、数据库/索引快照和 manifest。 |

## Export Modes

| Mode | Best for | What is kept |
| --- | --- | --- |
| 原文 | 精确交接、审计、保留完整答复 | 已选轮次中的全部可见用户/助手消息。 |
| 精简 | 控制上下文长度、跨模型迁移 | 用户消息、每轮最终助手回复、明确的截断标记。 |

精简模式是可重复的规则处理，不是 AI 摘要。它不会自动提炼决策或待办，也不会修改当前 Codex task 的上下文。

## Output

工作台每次导出创建独立目录，避免覆盖已有结果：

```text
exports/codex-curated-20260729-083000/
  curated_bundle.md   # 可直接粘贴给新模型
  selection.json      # 可审计的会话与轮次选择
  manifest.json       # 数量、体积、模式与文件索引
```

批量导出会生成：

```text
exports/codex-memory/
  copy_paste_bundle.md
  index.md
  manifest.json
  memories.md
  sessions/
    2026-07-29_active_<session-id>.md
  raw/
    ... only when --include-raw is used
```

## CLI Reference

```powershell
# 只统计数量和来源，不输出正文
python -m codex_memory_exporter inspect

# 打开工作台，只加载最近 50 个唯一会话
python -m codex_memory_exporter curate --limit 50

# 固定本地端口，不自动打开浏览器
python -m codex_memory_exporter curate --port 15831 --no-open

# 打开按项目分组的会话清理器
python -m codex_memory_exporter clean

# 固定清理器端口，不自动打开浏览器
python -m codex_memory_exporter clean --port 15832 --no-open

# 批量导出所有会话
python -m codex_memory_exporter export --output D:\work\ai-tools\exports\codex-memory

# 只处理活动或归档会话
python -m codex_memory_exporter export --scope active
python -m codex_memory_exporter export --scope archived

# 显式包含工具摘要或原始 JSONL
python -m codex_memory_exporter export --include-tools
python -m codex_memory_exporter export --include-raw
```

`--no-redact` 会关闭默认脱敏，只应在完全可信的私有环境使用。

## Safety

- 默认只处理 `user` 与 `assistant` 消息
- 默认跳过 developer/system 指令、推理轨迹、工具参数和工具输出
- 常见 API key、token、JWT、AWS key 与 PEM 私钥会被脱敏
- 工作台只允许 loopback 监听，拒绝跨源导出并禁止第三方 iframe 嵌入
- Curator 和批量导出不会写入 `state_5.sqlite`、`session_index.jsonl` 或 rollout JSONL
- Cleaner 仅在二次确认后修改上述会话数据；当前正在运行的 task 不允许删除
- Cleaner 不清理 `memories_1.sqlite` 中的派生长期记忆
- 原始导出必须通过 `--include-raw` 显式开启，并应只保存在可信位置

导出包仍可能包含项目路径、代码和业务上下文，应作为敏感文件管理。

## Codex Plugin

仓库内的 [codex-session-curator plugin](../../plugins/codex-session-curator) 可以从 Codex 启动同一个工作台：

```powershell
codex plugin marketplace add D:\work\ai-tools
```

当前 Codex 插件接口不提供内置压缩流程的拦截点，因此插件不会在 Codex 自带的“压缩会话”界面中增加复选框。它提供的是独立、可审计的选择与交接流程。

## Development

```powershell
cd D:\work\ai-tools\projects\codex-memory-exporter
$env:PYTHONPATH = "src"
python -m unittest discover -s tests
```

项目规划见 [docs/PROJECT_PLAN.md](docs/PROJECT_PLAN.md)。
