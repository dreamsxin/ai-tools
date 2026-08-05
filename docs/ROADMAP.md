# AI Tools Roadmap

## Product Principle

先做“可迁移上下文”，再做“可审计历史”，最后才考虑“工具状态互操作”。项目要优先保护用户数据安全和输出可读性，不追求写入第三方工具内部状态。

## Current Status

### Done

- 建立 `ai-context-hub` 跨工具上下文工作台 MVP
- 支持把 Codex turns、Qoder memories 与仓库文档归一到统一 Context Item schema
- 支持通过 Git 根目录、remote、路径别名和 Qoder project slug 聚合项目
- 支持 SQLite FTS5 全文搜索、来源/项目过滤和本地详情查看
- 支持逐条勾选并按 Token 预算输出 `context_bundle.md`、`PROJECT_CONTEXT.md` 和 manifest
- 建立 `codex-memory-exporter`
- Codex 支持扫描 active 和 archived JSONL 会话
- Codex 支持生成 Markdown bundle、index、manifest 和单会话文件
- Codex 默认跳过内部指令、工具输出和推理轨迹
- 建立 `qoder-memory-exporter`
- Qoder 支持扫描 `~/.qoder/memories/**/*.md`
- Qoder 支持按 project、category 过滤
- Qoder 支持生成 Markdown bundle、index、manifest 和单 memory 文件
- 两个导出器都默认进行常见密钥脱敏
- `exports/` 已被 Git 忽略
- 建立 `api-key-proxy`
- 支持授权 API Key 环境变量引用、优先级和轮询路由
- 支持 OpenAI 兼容路径与 HTTP/SSE 透传
- 支持全局或单 Key HTTP 出口代理
- 默认关闭自动重试，且禁止对 `401`、`403`、`429` 自动切换
- Codex Curator 支持搜索会话、逐轮勾选、上下文体积预估和独立导出
- Codex Curator 支持原文与无模型依赖的确定性精简模式
- 提供 `codex-session-curator` 本地 Codex 插件和 marketplace 入口
- Codex Cleaner 支持按项目查看、多选和带备份清理本地会话

### Known Local Validation

- Codex 本机发现 267 个会话
- Qoder 本机发现 179 个 memories、17 个项目、13 个类别
- Qoder 导出 bundle 约 199 KB，适合直接复制粘贴
- Codex 和 Qoder 单元测试均通过
- API Key Proxy 通过配置、路由、认证替换、5xx 切换、流式响应和出口代理测试
- Context Hub 本机真实索引验证 5,169 条上下文、61 个项目

## Parallel Track: Local API Gateway

目标：把 `api-key-proxy` 从可用 MVP 打磨为长期运行的本地服务。

Next:

- 增加配置热重载，确保更新 Key 状态不必重启
- 增加 Windows Credential Manager 或 DPAPI 后端，保留环境变量模式
- 增加请求数、状态码、延迟和 Key 健康统计，不记录正文
- 增加显式连接测试命令，分别验证上游直连和出口代理
- 评估使用可选依赖支持 SOCKS5，不把它变成基础运行要求
- 增加服务安装脚本和干净的退出恢复流程

Acceptance:

- 连续流式响应不会被完整缓冲
- Key、客户端令牌和代理认证不出现在配置、状态或日志中
- `401`、`403`、`429` 不触发自动切换
- 故障切换的重复执行风险在配置和日志中可见
- 默认配置只能从本机访问

## Milestone 1: Stabilize Memory Export

目标：把当前两个 exporter 打磨成稳定的本地工具。

Tasks:

- 为 Qoder exporter 增加 `--since` 和 `--query`
- 为 Codex exporter 增加 `--since` 和 `--query`
- 增加导出前预估：文件数、预计大小、最大单文件
- 增加敏感信息报告模式，只报告命中数量和文件，不打印原文
- 增加 manifest schema 版本字段
- 为两个 exporter 补充更多 fixture 测试

Acceptance:

- 任一 exporter 可在缺失 home 目录时给出清晰提示
- 任一 exporter 可过滤到单个项目或关键词
- manifest 引用校验可作为测试或命令运行
- 默认导出不会包含 ignored 之外的敏感缓存

## Milestone 2: AI Context Hub

目标：把 Codex 会话、Qoder memories 和仓库文档聚合成可搜索、可筛选、可追溯的项目上下文工作台。

Tasks:

- [Done] 设计统一 Context Item 与 manifest schema
- [Done] 建立独立子项目 `ai-context-hub`
- [Done] 支持按 Git root、remote、cwd、路径别名和 Qoder project slug 关联数据
- [Done] 增加 SQLite FTS5 跨来源搜索
- [Done] 增加本地工作台、逐条选择和 Token 预算
- [Done] 输出 `context_bundle.md`、`PROJECT_CONTEXT.md` 和 manifest
- 增加文件级 mtime/hash 缓存，跳过未变化 rollout
- 增加可编辑、可持久化的项目别名
- 增加命名选择方案和最近导出列表
- 增加分卷输出与 paste order

Acceptance:

- 用户可以一次生成某个项目的跨工具上下文
- Qoder memories 优先展示，Codex 原始会话作为补充历史
- 输出能明确标注数据来源和更新时间
- 刷新索引不重复写入未变化条目
- 项目误关联可以人工修正并稳定复现

## Milestone 3: Compression And Summaries

目标：解决 Codex 会话过大、噪声较高的问题。

Tasks:

- [Done] 增加无模型依赖的基础压缩模式，例如只保留用户消息和最终答复
- [Done] 支持按会话和对话轮次手工选择压缩输入
- 增加会话级摘要接口，预留给未来模型调用
- 生成 `DECISIONS.md`、`COMMANDS.md`、`TODO.md`
- 支持按 token/字符预算切分 bundle
- 支持分卷输出和 paste order

Acceptance:

- 大型 Codex bundle 能被拆成可粘贴分卷
- 用户可以选择原文模式或确定性精简模式
- 摘要输出保留路径、命令、决策和未完成事项

## Milestone 4: Optional Transcript Audit

目标：让 Qoder transcript 和 Codex raw JSONL 成为可审计材料，而不是默认迁移材料。

Tasks:

- Qoder 增加 `--include-transcripts`
- transcript 默认只导出 user/assistant 可见消息
- 工具调用和结果必须通过显式选项开启
- 增加 transcript 结构探测和异常记录
- 增加 raw 导出安全提示

Acceptance:

- 默认 Qoder 导出仍只包含 memories
- transcript 导出必须显式开启
- transcript 输出不覆盖 memories 输出

## Milestone 5: UX Layer

目标：降低命令行筛选成本。

Tasks:

- [Done] 增加仅监听本机的 Codex Curator 工作台
- [Done] 展示会话数量、大小、更新时间和近似 token 数
- [Done] 支持勾选会话与轮次并直接生成 bundle
- [Done] 增加 Codex 插件 skill 启动入口
- 支持按项目聚合会话并保存、恢复选择方案
- 支持在页面内打开导出的 bundle 和 manifest

Acceptance:

- 用户无需记命令即可找到要导出的上下文
- HTML 工作台不依赖远程服务
- 会话正文按需读取，并在进入页面前使用默认脱敏规则处理

## Explicit Non-Roadmap

以下内容暂不规划为默认能力：

- 写入 Codex 内部 SQLite 或 JSONL 状态
- 写入 Qoder 内部 memories 或配置
- 导出 auth、账号 token、浏览器 profile、uploads、workspace 临时文件
- 自动上传到云端
- 自动把导出内容提交到 Git
- 自动轮换 Key 以规避封禁、配额或速率限制
- 自动修改 Codex OAuth 登录缓存
- 伪装客户端指纹或绕过上游风控
