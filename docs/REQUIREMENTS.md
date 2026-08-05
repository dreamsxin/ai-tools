# AI Tools Requirements

## Background

本项目是一个本地 AI 工具集，当前核心问题是：不同 AI 编程工具之间的会话、记忆和项目上下文无法稳定迁移。用户换账号、换模型、换工具或换机器时，历史决策、项目约束、路径、命令和任务经验容易丢失。

当前已落地以下项目：

- `ai-context-hub`：统一搜索、审阅和整理 Codex、Qoder 与仓库文档中的项目上下文
- `codex-memory-exporter`：导出 Codex 本地会话历史
- `qoder-memory-exporter`：导出 Qoder 已提炼的长期记忆
- `api-key-proxy`：集中管理授权 API Key 引用，为 Codex/OpenAI 兼容客户端提供本地转发和可配置网络出口

项目短期不追求“恢复某个工具 UI 里的完整历史状态”，而是优先生成能被人和模型直接消费的上下文包。

## Product Goal

项目形成两条互补产品线：

- 数据工具：把本机 AI 工具沉淀的上下文导出成可迁移、可审计、可复制粘贴、可二次处理的 Markdown/JSON 包
- 运行时工具：用本地、可审计的网关统一管理授权 API Key 引用、上游路由和合法网络出口

## Target Users

- 频繁使用 Codex、Qoder 等 AI 编程工具的开发者
- 需要在多个模型之间迁移项目上下文的人
- 希望保留 AI 协作历史、项目规则、决策记录和任务经验的个人或团队
- 需要对本地 AI 工具数据做离线备份、筛选和审计的人
- 需要为 Codex 或 OpenAI 兼容客户端集中配置多个授权 API Key 和固定网络出口的人

## Core Use Cases

1. 换账号后恢复上下文

用户导出旧账号或旧环境中的 Codex/Qoder 历史，把 `copy_paste_bundle.md` 粘贴给新账号里的模型，让模型快速知道项目背景、历史决策和下一步任务。

2. 跨模型迁移记忆

用户把 Qoder 的长期记忆导出后，粘贴给 Codex、ChatGPT、Claude 或其他模型，让不同工具共享同一份项目知识。

3. 项目交接

用户把某个项目相关的记忆导出成单独包，交给另一个开发者或新会话，用于快速接手。

4. 本地审计

用户需要知道某个 AI 工具本地保存了多少会话、多少记忆、哪些项目和类别，但不想先展开敏感正文。

5. 安全备份

用户需要离线保存上下文，同时避免把 auth、缓存、数据库 WAL、工具输出和疑似密钥误提交到 Git。

6. 本地 API 网关

用户让 Codex 请求本地 loopback 地址，由本地网关选择已授权的上游 Key、替换入站令牌、透传流式响应，并按配置使用企业或个人 HTTP 出口代理。

7. 人工筛选 Codex 上下文

用户在本地工作台中搜索 Codex 会话，勾选需要保留的用户/助手对话轮次，查看字符与 token 估算，再导出可复制的原文或确定性精简 bundle。

8. 跨工具项目上下文检索

用户按 Git 项目聚合 Codex 对话、Qoder memories 和仓库文档，搜索历史决策、命令、路径和任务经验，查看原始证据后生成有预算的统一上下文包。

9. Codex 会话清理

用户按项目查看活动与归档会话，搜索并多选不再需要的会话，确认后从本地 rollout、线程数据库和会话索引中移除，同时保留独立恢复材料。

## Functional Requirements

### Shared Requirements

- 提供 `inspect` 命令，只统计数量和来源，不读取或输出正文
- 提供 `export` 命令，生成 `copy_paste_bundle.md`、`index.md`、`manifest.json`
- 默认输出到 `exports/`，并由 `.gitignore` 忽略
- 默认启用常见密钥脱敏
- 支持显式指定工具 home 目录
- 支持按项目、类别、范围或数量进行筛选
- 输出格式必须能直接复制粘贴给模型
- `manifest.json` 必须保留结构化索引，方便后续搜索和二次处理

### AI Context Hub Requirements

- 提供统一 Context Item schema，至少记录稳定 ID、来源类型、来源引用、原始路径、项目、标题、正文、更新时间和 metadata
- 只读扫描 Codex user/assistant 可见轮次、Qoder memories 和显式仓库的上下文 Markdown
- 使用 Git 根目录、remote、cwd、路径别名和 Qoder project slug 进行可解释的项目关联
- 无法可靠关联的数据保留为独立项目，不使用模型自动猜测
- 使用本地 SQLite FTS5 索引，支持关键词、项目和来源组合过滤
- 提供 CLI 与 loopback Web 工作台，共享同一搜索、详情和导出实现
- 支持逐条选择，并在页面刷新后恢复仍然存在的选择项
- 支持明确的 Token 预算；超出预算时确定性截断或省略，并写入 manifest
- 固定优先输出 Qoder memories、仓库文档、Codex turns
- 输出 `context_bundle.md`、`PROJECT_CONTEXT.md` 和带 schema version 的 `manifest.json`
- 每个输出条目必须包含 Context ID 和 source ref，模型总结未来只能作为可选的派生层

### Codex Exporter Requirements

- 自动定位 `CODEX_HOME` 或 `~/.codex`
- 扫描活动会话 `sessions/**/*.jsonl`
- 扫描归档会话 `archived_sessions/*.jsonl`
- 读取 `state_5.sqlite` 和 `session_index.jsonl` 中的线程元数据
- 默认只导出 `user` 和 `assistant` 可见消息
- 默认跳过开发者指令、推理轨迹、工具调用参数和工具输出
- 支持 `--include-tools`、`--include-internals`、`--include-raw` 作为显式高级选项
- 不默认写入 Codex 内部状态

### Codex Curator Requirements

- 提供 `curate` 命令启动本地工作台，仅允许监听 loopback 地址
- 支持按标题、工作目录、会话 ID 搜索，并按活动/归档范围筛选
- 支持会话级全选、当前结果全选、单轮勾选和当前会话反选
- 页面按需读取单会话正文，初始列表只返回元数据、大小和稳定轮次 ID
- 实时显示已选会话数、轮次数、字符数和近似 token 数
- 原文模式只输出已选的可见消息
- 确定性精简模式移除已知环境上下文块，只保留每轮最后一条助手回复，并支持助手消息长度上限
- 每次导出创建独立目录，生成 `curated_bundle.md`、`selection.json` 和 `manifest.json`
- `selection.json` 必须记录源会话、源路径和稳定轮次 ID，便于审计与复现
- 提供仓库内 Codex 插件 skill 来启动工作台，但不声称修改或拦截 Codex 内置压缩 UI

### Codex Cleaner Requirements

- 提供 `clean` 命令启动独立本地工作台，仅允许监听 loopback 地址
- 按项目分组展示会话，并支持标题、项目路径、task ID、活动和归档范围筛选
- 支持多选会话，删除前必须手动输入 `DELETE` 二次确认，API 同步校验确认字段
- 拒绝删除启动 Cleaner 的当前 task
- 删除前在 `CODEX_HOME/session-cleaner-trash/` 创建独立备份，包含 rollout、SQLite/索引快照和 manifest
- 一次操作同步清理 rollout、`state_5.sqlite` 线程记录、动态工具记录、spawn edges 和 `session_index.jsonl`
- 清理失败时回滚数据库、索引与已移动 rollout
- 默认不删除 `memories_1.sqlite` 中的派生长期记忆

### Qoder Exporter Requirements

- 自动定位 `QODER_HOME` 或 `~/.qoder`
- 默认只扫描 `memories/**/*.md`
- 解析 Qoder memory 的路径结构，识别 account、scope、project、category
- 解析 Markdown frontmatter 中的 `title`、`keywords`、`usage_scenario`
- 保留 memory 正文，按项目和类别重组输出
- 默认不导出 transcript、auth、config、cache、workspace、uploads
- 后续可增加 transcript 导出，但必须通过显式选项开启

### API Key Proxy Requirements

- 提供 OpenAI 兼容的透明路径转发，至少覆盖 Responses、Chat Completions 和 Models
- 提供 `priority` 与 `round_robin` 两种 Key 选择策略
- Key 值只从环境变量读取；配置文件只保存 ID、环境变量名、优先级和启用状态
- 入站客户端令牌与上游 API Key 必须隔离，转发前替换 Authorization
- 默认仅监听 `127.0.0.1`；非 loopback 监听必须开启客户端认证
- 支持全局或单 Key 的 HTTP 出口代理，日志必须隐藏代理用户名和密码
- 支持 HTTP/SSE 流式响应，不缓存完整成功响应
- 网络错误和 `5xx` 可配置故障切换，默认 `max_attempts = 1`
- 禁止把 `401`、`403`、`429` 配置成自动切换状态码
- 提供 `/health` 与受保护的 `/status`
- 不自动修改 Codex 配置或读取 Codex OAuth 登录材料

## Non-Functional Requirements

- 无第三方运行时依赖，优先使用 Python 标准库
- Windows 路径必须是一等支持场景
- 大输出文件不能进入 Git
- 导出必须可重复运行，输出引用不能丢失或覆盖
- 对未知或损坏文件要跳过并记录，不应整体崩溃
- 测试覆盖核心解析、脱敏、输出 manifest 和路径派生
- 文档需要明确哪些数据会被读取，哪些不会被读取
- Curator 前端不得依赖 CDN、远程字体或远程 API，正文只在用户打开对应会话时返回
- Context Hub 前端不得依赖 CDN、远程字体或远程 API，正文只在用户打开详情时返回
- Context Hub 索引刷新应增量更新变化条目；后续应按源文件 mtime/hash 避免重复解析大型 rollout
- 转发流式响应时不能因代理层缓冲导致 Codex 长时间无首字节
- 网关日志不能包含请求正文、Authorization、API Key 或完整代理认证 URL

## Security Requirements

- 不读取或导出认证文件，除非未来有单独的审计功能且用户显式开启
- 不默认导出原始 JSONL
- 不默认导出工具输出
- 不默认导出 Qoder transcript
- 导出、整理和 Context Hub 不写入 Codex、Qoder 或其他工具的内部数据库
- Cleaner 仅在用户明确选择并二次确认后写入 Codex 会话索引，且必须先完成备份
- `--no-redact` 必须被文档标注为可信环境选项
- 导出包应被视为敏感文件，默认位于 ignored 的 `exports/`
- Curator 必须发送禁止缓存、禁止嵌入与限制资源来源的响应头，并拒绝非 loopback 监听和跨源导出请求
- Context Hub 必须在脱敏后写入本地索引，并对 POST 接口执行同源、类型和体积校验
- 本地网关不得用于规避账号封禁、地域限制、服务端配额或速率限制
- 自动故障切换只处理网络错误和显式允许的 `5xx`
- 出口代理不能指回网关自身监听地址，防止递归请求

## Codex Import Position

当前不建议做 Codex 直接导入。

原因：

- Codex 内部状态分散在 SQLite、JSONL、索引和 WAL 文件中
- 内部 schema 不稳定，版本变化可能破坏 UI 索引
- 本地伪造线程不等于账号级导入
- 直接写内部数据库存在数据损坏风险

更合理的替代方案是：生成可粘贴上下文包，或把重要内容固化到项目文档，例如 `AGENTS.md`、`PROJECT_CONTEXT.md`、`DECISIONS.md`。

## Success Metrics

- 能稳定发现本机 Codex 和 Qoder 数据源
- 导出条目数与 manifest 条目数一致
- manifest 中所有 Markdown 引用都存在
- 默认导出不包含 auth/config/cache 目录
- 用户能用一个 `copy_paste_bundle.md` 在新模型中恢复核心上下文
- 单个子项目测试能在无第三方依赖下通过
- 本地网关能完成真实 HTTP 往返、替换入站令牌、轮询 Key 并透传 SSE
- `401`、`403`、`429` 不触发自动 Key 切换
- 配置文件和状态接口不暴露密钥值
- 用户能逐轮选择 Codex 对话，并确认导出 bundle 不含未选轮次
- 确定性精简模式不保留同轮中间助手进度消息，并明确标识截断内容
- 用户能跨 Codex、Qoder 和仓库文档搜索同一项目，且每个导出条目可追溯到原始来源
- Context Hub 的 Token 预算、实际估算、截断和省略数量在 manifest 中一致

## Open Questions

- 是否把 exporter 子命令最终整合进 Context Hub CLI
- 项目别名规则应只保存在用户目录，还是允许仓库提供可提交的映射文件
- 是否需要可选模型摘要接口，进一步提炼决策、命令和待办
- 是否需要保存和恢复 Curator 的多套选择方案
- 是否需要为 API Key Proxy 增加 Windows Credential Manager/DPAPI 密钥存储
- 是否需要配置热重载、SOCKS5 出口和持久化用量统计
