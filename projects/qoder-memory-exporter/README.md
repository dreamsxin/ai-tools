# Qoder Memory Exporter

导出本机 Qoder 的长期记忆文件，生成可以复制粘贴给 Codex、新账号或其他模型的 Markdown bundle。

## Why This Is Useful

Qoder 的 `memories` 目录已经按项目和类别保存了提炼后的知识，例如：

- `project_introduction`
- `project_tech_stack`
- `project_environment_configuration`
- `project_build_configuration`
- `task_summary_experience`
- `history_task_reference_files`

这些内容比原始会话 transcript 更适合迁移上下文：噪声低、结构稳定、和具体项目直接相关。

## What It Exports

默认读取：

```text
%USERPROFILE%\.qoder\memories
```

输出：

```text
exports/qoder-memory/
  copy_paste_bundle.md
  index.md
  manifest.json
  memories/
    <project-or-global>/
      <category>/
        <memory>.md
```

## Usage

```powershell
cd D:\work\ai-tools\projects\qoder-memory-exporter
$env:PYTHONPATH = "src"
python -m qoder_memory_exporter inspect
python -m qoder_memory_exporter export --output D:\work\ai-tools\exports\qoder-memory
```

常用选项：

```powershell
# 指定 Qoder home
python -m qoder_memory_exporter --qoder-home C:\Users\admin\.qoder inspect

# 只导出某个项目 slug
python -m qoder_memory_exporter export --project d-work-browseros-mcp

# 只导出某个类别
python -m qoder_memory_exporter export --category task_summary_experience

# 关闭默认脱敏，仅在可信环境使用
python -m qoder_memory_exporter export --no-redact
```

## Scope

MVP 只导出 Qoder memories，不导出 transcript。Qoder transcript 和 conversation-history 可以后续作为审计/追溯功能加入，但不适合作为第一优先级的迁移材料。

## Development

```powershell
cd D:\work\ai-tools\projects\qoder-memory-exporter
$env:PYTHONPATH = "src"
python -m unittest discover -s tests
```
