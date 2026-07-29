# AI Context Hub Plan

## Product Position

AI Context Hub 不是第三个导出器，而是 Codex Session Curator、Qoder Memory Exporter 和仓库项目文档之上的统一检索与整理层。

核心工作流：发现本机只读数据源，关联到可解释的项目身份，建立本地全文索引，由用户审阅和勾选证据，最后在明确 Token 预算内生成可迁移上下文包。

## MVP Scope

### Sources

| Source | Included | Excluded by default |
| --- | --- | --- |
| Codex | active/archived rollout 中的 user/assistant 可见消息 | developer 指令、推理、工具调用、工具输出、auth |
| Qoder | `memories/**/*.md` 正文及安全 frontmatter | transcript、auth、config、cache、workspace、uploads |
| Repository | 顶层上下文 Markdown 与 `docs/**/*.md` | `.git`、构建产物、任意源码全文 |

### Project Resolution

项目身份按可解释规则解析：显式仓库根目录、Codex cwd 对应的 Git 根目录、Git remote 仓库名、规范化路径别名、Qoder project slug。无法关联时保留独立项目，不做模糊模型推断。

### Storage

SQLite 保存统一条目，FTS5 保存可搜索字段。条目稳定 ID 由来源类型、原始路径和来源引用生成；内容变化不会改变 ID。

首版同步会重新扫描数据源，但数据库只更新内容 hash 变化的条目，并删除已消失条目。下一阶段增加文件级 mtime/hash 缓存，避免重新解析未变化的大型 rollout。

### Output

- `context_bundle.md`：可直接交给新模型或新任务
- `PROJECT_CONTEXT.md`：适合人工审阅后放入仓库
- `manifest.json`：结构化来源、预算、截断和条目清单

每个 Markdown 条目都包含稳定 Context ID 和 source ref。首版只进行确定性选择、排序和截断，不生成模型结论。

## Architecture

```mermaid
flowchart LR
    C["Codex rollout JSONL"] --> A["Read-only source adapters"]
    Q["Qoder memories"] --> A
    R["Repository docs"] --> A
    A --> P["Project resolver"]
    P --> I["SQLite + FTS5 index"]
    I --> S["CLI and local search API"]
    S --> W["Context Hub workbench"]
    W --> B["Budgeted bundle builder"]
    B --> M["Markdown + manifest"]
```

## Security Model

- 所有数据处理默认留在本机
- HTTP 工作台只允许 loopback 监听
- POST 接口校验 Origin、Content-Type 和请求体大小
- 静态页面发送 CSP、禁止 iframe、禁止缓存和禁止 MIME sniffing
- 默认脱敏后再进入索引，避免搜索 snippet 暴露常见密钥
- 不写第三方数据库、rollout、memory 或账号状态
- 不自动上传、不自动提交导出文件到 Git

## MVP Acceptance

- 同一仓库的 Codex cwd、Qoder path slug 和仓库文档能聚合到一个项目
- 可按关键词、项目和来源组合搜索
- 可查看原文并逐条加入选择集
- 刷新页面后可恢复仍然存在的选择项
- 可在 20K、50K、100K Token 预算下生成独立导出目录
- manifest 中每个引用都能回到索引条目和原始来源
- 未选条目不会进入 bundle
- 默认索引不含 Codex 内部消息与 Qoder transcript

## Delivery Plan

### 0.1 Search And Bundle MVP

- [Done] 统一 Context Item schema
- [Done] Codex、Qoder、repository adapters
- [Done] Git/path/project slug 关联
- [Done] SQLite FTS5 搜索
- [Done] 本地工作台与手工选择
- [Done] Token 预算 bundle、`PROJECT_CONTEXT.md` 和 manifest

### 0.2 Faster Refresh And Saved Work

- 文件级扫描缓存
- 可编辑项目别名
- 命名选择方案的保存、恢复和删除
- 在页面内打开最近导出的 bundle 与 manifest
- 敏感信息命中报告

### 0.3 Context Quality

- 重复内容检测
- 失效路径和过期日期提示
- 冲突决策候选提示
- 分卷输出和 paste order
- `DECISIONS.md`、`COMMANDS.md`、`TODO.md` 的确定性提取

### 0.4 Optional Structured Summary

- 使用严格 output schema 的可选模型接口
- 每条结论必须引用一个或多个 Context ID
- 模型输出与原始证据分文件保存
- 不允许无来源结论进入 `PROJECT_CONTEXT.md`
