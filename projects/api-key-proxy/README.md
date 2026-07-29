# API Key Proxy

一个面向 Codex 和 OpenAI 兼容客户端的本地转发网关。它集中管理多个 API Key 引用，把客户端请求转发到上游，并允许为全部 Key 或单个 Key 配置 HTTP 出口代理。

## 能力范围

- 透传 `/v1/responses`、`/v1/chat/completions`、`/v1/models` 以及其他 OpenAI 兼容路径
- `priority` 或 `round_robin` 多 Key 路由
- 可选网络错误和 `5xx` 故障切换、失败冷却与运行状态
- HTTP/SSE 流式响应透传
- 全局或单 Key 的 `http://` 出口代理，支持 Basic Auth
- Key 和出口代理地址均通过环境变量读取，不把密钥值写入配置或日志
- `/health` 无密钥健康检查，`/status` 需本地客户端令牌

这个工具用于管理你有权使用的 API Key，以及企业出口、固定网络出口或连接稳定性场景。它不实现账号封禁、地域限制或服务端限流规避。配置校验明确禁止把 `401`、`403`、`429` 放入自动切换状态码。

## Quick Start

```powershell
cd D:\work\ai-tools\projects\api-key-proxy
$env:PYTHONPATH = "src"

python -m api_key_proxy init
python -m api_key_proxy keys add primary --env OPENAI_API_KEY_PRIMARY --priority 10

$env:OPENAI_API_KEY_PRIMARY = "your-authorized-api-key"
$env:AI_TOOLS_PROXY_TOKEN = "choose-a-local-client-token"

python -m api_key_proxy check
python -m api_key_proxy serve
```

默认配置位于 `%USERPROFILE%\.ai-tools\api-key-proxy\config.json`，服务监听 `http://127.0.0.1:15722`。也可以在所有命令前使用 `--config D:\path\config.json` 指定其他位置。

## Codex 接入

在 Codex `config.toml` 中增加一个本地 provider。网关只提供 HTTP/SSE，不声明 WebSocket：

```toml
model_provider = "ai-tools-proxy"

[model_providers.ai-tools-proxy]
name = "AI Tools Proxy"
base_url = "http://127.0.0.1:15722/v1"
wire_api = "responses"
env_key = "AI_TOOLS_PROXY_TOKEN"
supports_websockets = false
```

启动 Codex 的进程需要继承 `AI_TOOLS_PROXY_TOKEN`。该值只用于访问本地网关，网关转发前会移除它，并注入当前选中 Key 对应的上游密钥。

本项目不会自动修改或恢复 Codex 配置，避免覆盖用户已有 provider。修改配置后重新启动 Codex。

## Key 管理

```powershell
python -m api_key_proxy keys list
python -m api_key_proxy keys add secondary --env OPENAI_API_KEY_SECONDARY --priority 20
python -m api_key_proxy keys disable secondary
python -m api_key_proxy keys enable secondary
python -m api_key_proxy keys remove secondary
```

配置只保存 Key ID、优先级和环境变量名。`keys list` 只显示对应环境变量是否就绪，不打印密钥值。

路由策略：

- `priority`：按较小的 `priority` 优先，默认策略
- `round_robin`：每个请求轮换首选 Key；只应用于你有权统一调度的 Key

`max_attempts` 默认是 `1`。设为大于 `1` 后，网络异常或 `retry_statuses` 中的 `5xx` 可尝试下一个 Key。生成请求可能已被上游接收，因此开启重试存在重复执行或重复计费风险。

## 出口代理

全局配置：

```json
{
  "upstream": {
    "egress_proxy_env": "AI_TOOLS_EGRESS_PROXY"
  }
}
```

```powershell
$env:AI_TOOLS_EGRESS_PROXY = "http://127.0.0.1:7890"
```

也可以在 `keys add` 时指定单 Key 出口：

```powershell
python -m api_key_proxy keys add overseas --env OPENAI_API_KEY_OVERSEAS --egress-proxy-env OVERSEAS_HTTP_PROXY
```

代理认证可以写在环境变量值中，例如 `http://user:password@proxy.example.com:8080`；日志只记录协议、主机和端口。配置了 `egress_proxy_env` 但对应环境变量缺失时，服务会拒绝启动，不会静默直连。MVP 只支持 HTTP CONNECT 出口，不支持 SOCKS。

## 安全默认值

- 默认仅监听 loopback；监听 `0.0.0.0` 或 `::` 时禁止关闭客户端认证
- 不记录请求体、Authorization、API Key 或出口代理认证信息
- 不读取 Codex OAuth、ChatGPT 登录缓存或其他账号令牌
- 不对 `401`、`403`、`429` 自动切换 Key
- 防止出口代理指回本服务端口形成递归
- 远程上游必须使用 HTTPS，只有 loopback 测试上游允许 HTTP
- 配置变更需要重启服务后生效

完整配置结构见 [config.example.json](config.example.json)。设计来源说明见 [NOTICE.md](NOTICE.md)。

## Tests

```powershell
$env:PYTHONPATH = "src"
python -m unittest discover -s tests -v
```
