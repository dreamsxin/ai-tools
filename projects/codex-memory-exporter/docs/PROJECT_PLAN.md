# Codex Memory Exporter Project Plan

## Goal

把 Codex 的本地会话历史导出成新账号和其他模型都能消费的上下文包。MVP 以“直接复制粘贴可用”为第一优先级，同时保留结构化 manifest，方便后续做搜索、筛选、摘要和增量同步。

## MVP Scope

- 自动定位 Codex 本地目录：`CODEX_HOME` 或 `~/.codex`
- 扫描活动会话：`sessions/**/*.jsonl`
- 扫描归档会话：`archived_sessions/*.jsonl`
- 读取线程元数据：`state_5.sqlite` 和 `session_index.jsonl`
- 读取显式记忆：`memories_1.sqlite.stage1_outputs`
- 默认导出可见对话：`user` 和 `assistant`
- 默认跳过内部指令、推理轨迹、工具参数和工具输出
- 默认脱敏常见密钥、token、JWT、AWS key、PEM 私钥
- 生成 `copy_paste_bundle.md`、`index.md`、`manifest.json`、`memories.md` 和每个会话的 Markdown 文件
- 提供本地 Curator 工作台，支持搜索会话、逐轮选择、体积预估和原文/精简导出
- 提供仓库内 Codex 插件入口启动 Curator

## Non-Goals For MVP

- 不尝试还原 Codex UI 的完整线程状态
- 不导入到另一个 Codex 账号
- 不自动调用模型做摘要
- 不拦截或修改 Codex 内置的会话压缩界面
- 不默认导出原始 JSONL
- 不解密或读取账号认证文件

## Safety Rules

- 导出目录默认放在 `exports/`，并由 `.gitignore` 忽略
- 原始 JSONL 只能通过 `--include-raw` 显式导出
- 内部角色只能通过 `--include-internals` 显式导出
- 工具事件只能通过 `--include-tools` 显式导出，且工具输出默认截断
- `--no-redact` 只用于完全可信的私有环境

## Next Iterations

1. 增加 `--since YYYY-MM-DD` 和 `--query`，只导出某个时间段或关键词相关会话
2. 增加分卷输出，例如按项目、工作目录、月份拆分 `copy_paste_bundle`
3. 在现有确定性精简模式之上增加可选摘要接口，把会话提炼成“背景、决策、文件、待办”
4. 增加敏感信息报告，只列出疑似命中位置，不打印原文
5. 为 Curator 增加按项目聚合、预算分卷、选择方案保存与恢复
