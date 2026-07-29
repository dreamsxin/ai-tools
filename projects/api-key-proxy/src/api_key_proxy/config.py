from __future__ import annotations

import json
import os
import re
import tempfile
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit


SCHEMA_VERSION = 1
_ID_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
_ENV_PATTERN = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


class ConfigError(ValueError):
    pass


def default_config_path() -> Path:
    configured_home = os.environ.get("AI_KEY_PROXY_HOME")
    root = Path(configured_home).expanduser() if configured_home else Path.home() / ".ai-tools" / "api-key-proxy"
    return root / "config.json"


@dataclass(frozen=True)
class ListenConfig:
    host: str = "127.0.0.1"
    port: int = 15722


@dataclass(frozen=True)
class ClientAuthConfig:
    required: bool = True
    token_env: str = "AI_TOOLS_PROXY_TOKEN"


@dataclass(frozen=True)
class RoutingConfig:
    strategy: str = "priority"
    max_attempts: int = 1
    retry_statuses: tuple[int, ...] = (502, 503, 504)
    failure_threshold: int = 2
    cooldown_seconds: int = 60


@dataclass(frozen=True)
class UpstreamConfig:
    base_url: str = "https://api.openai.com/v1"
    egress_proxy_env: str | None = None
    timeout_seconds: int = 600
    max_body_bytes: int = 64 * 1024 * 1024


@dataclass(frozen=True)
class KeyConfig:
    id: str
    secret_env: str
    enabled: bool = True
    priority: int = 100
    base_url: str | None = None
    egress_proxy_env: str | None = None


@dataclass(frozen=True)
class AppConfig:
    schema_version: int = SCHEMA_VERSION
    listen: ListenConfig = field(default_factory=ListenConfig)
    client_auth: ClientAuthConfig = field(default_factory=ClientAuthConfig)
    routing: RoutingConfig = field(default_factory=RoutingConfig)
    upstream: UpstreamConfig = field(default_factory=UpstreamConfig)
    keys: tuple[KeyConfig, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data["routing"]["retry_statuses"] = list(self.routing.retry_statuses)
        data["keys"] = [asdict(item) for item in self.keys]
        return data


def default_config() -> AppConfig:
    return AppConfig()


def load_config(path: Path) -> AppConfig:
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError as exc:
        raise ConfigError(f"Config file does not exist: {path}") from exc
    except json.JSONDecodeError as exc:
        raise ConfigError(f"Invalid JSON in {path}: {exc}") from exc
    except OSError as exc:
        raise ConfigError(f"Unable to read {path}: {exc}") from exc

    if not isinstance(raw, dict):
        raise ConfigError("Config root must be a JSON object")

    try:
        listen_raw = _mapping(raw.get("listen"), "listen")
        auth_raw = _mapping(raw.get("client_auth"), "client_auth")
        routing_raw = _mapping(raw.get("routing"), "routing")
        upstream_raw = _mapping(raw.get("upstream"), "upstream")
        keys_raw = raw.get("keys", [])
        if not isinstance(keys_raw, list):
            raise ConfigError("keys must be a JSON array")

        config = AppConfig(
            schema_version=int(raw.get("schema_version", SCHEMA_VERSION)),
            listen=ListenConfig(
                host=str(listen_raw.get("host", "127.0.0.1")),
                port=int(listen_raw.get("port", 15722)),
            ),
            client_auth=ClientAuthConfig(
                required=_bool(auth_raw.get("required", True), "client_auth.required"),
                token_env=str(auth_raw.get("token_env", "AI_TOOLS_PROXY_TOKEN")),
            ),
            routing=RoutingConfig(
                strategy=str(routing_raw.get("strategy", "priority")),
                max_attempts=int(routing_raw.get("max_attempts", 1)),
                retry_statuses=tuple(int(item) for item in routing_raw.get("retry_statuses", [502, 503, 504])),
                failure_threshold=int(routing_raw.get("failure_threshold", 2)),
                cooldown_seconds=int(routing_raw.get("cooldown_seconds", 60)),
            ),
            upstream=UpstreamConfig(
                base_url=str(upstream_raw.get("base_url", "https://api.openai.com/v1")),
                egress_proxy_env=_optional_string(upstream_raw.get("egress_proxy_env")),
                timeout_seconds=int(upstream_raw.get("timeout_seconds", 600)),
                max_body_bytes=int(upstream_raw.get("max_body_bytes", 64 * 1024 * 1024)),
            ),
            keys=tuple(_parse_key(item, index) for index, item in enumerate(keys_raw)),
        )
    except (TypeError, ValueError) as exc:
        if isinstance(exc, ConfigError):
            raise
        raise ConfigError(f"Invalid config value: {exc}") from exc

    validate_config(config)
    return config


def save_config(path: Path, config: AppConfig, *, overwrite: bool = True) -> None:
    validate_config(config)
    path = path.expanduser().resolve()
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists() and not overwrite:
        raise ConfigError(f"Config file already exists: {path}")

    payload = json.dumps(config.to_dict(), ensure_ascii=False, indent=2) + "\n"
    temp_name: str | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            newline="\n",
            dir=path.parent,
            prefix=f".{path.name}.",
            suffix=".tmp",
            delete=False,
        ) as handle:
            handle.write(payload)
            temp_name = handle.name
        os.replace(temp_name, path)
    finally:
        if temp_name:
            try:
                Path(temp_name).unlink(missing_ok=True)
            except OSError:
                pass


def validate_config(config: AppConfig) -> None:
    if config.schema_version != SCHEMA_VERSION:
        raise ConfigError(f"Unsupported schema_version: {config.schema_version}")
    if not config.listen.host.strip():
        raise ConfigError("listen.host cannot be empty")
    if not 0 <= config.listen.port <= 65535:
        raise ConfigError("listen.port must be between 0 and 65535")
    if config.listen.host in {"0.0.0.0", "::"} and not config.client_auth.required:
        raise ConfigError("client authentication is required when listening on a non-loopback address")
    _validate_env(config.client_auth.token_env, "client_auth.token_env")
    if config.routing.strategy not in {"priority", "round_robin"}:
        raise ConfigError("routing.strategy must be 'priority' or 'round_robin'")
    if config.routing.max_attempts < 1:
        raise ConfigError("routing.max_attempts must be at least 1")
    if not config.routing.retry_statuses:
        raise ConfigError("routing.retry_statuses cannot be empty")
    if any(status < 500 or status > 599 for status in config.routing.retry_statuses):
        raise ConfigError("routing.retry_statuses may contain only 5xx statuses")
    if config.routing.failure_threshold < 1:
        raise ConfigError("routing.failure_threshold must be at least 1")
    if config.routing.cooldown_seconds < 0:
        raise ConfigError("routing.cooldown_seconds cannot be negative")
    if config.upstream.timeout_seconds < 1:
        raise ConfigError("upstream.timeout_seconds must be at least 1")
    if config.upstream.max_body_bytes < 1:
        raise ConfigError("upstream.max_body_bytes must be at least 1")
    _validate_base_url(config.upstream.base_url, "upstream.base_url")
    if config.upstream.egress_proxy_env:
        _validate_env(config.upstream.egress_proxy_env, "upstream.egress_proxy_env")

    seen: set[str] = set()
    for key in config.keys:
        if not _ID_PATTERN.fullmatch(key.id):
            raise ConfigError(f"Invalid key id: {key.id!r}")
        if key.id in seen:
            raise ConfigError(f"Duplicate key id: {key.id}")
        seen.add(key.id)
        _validate_env(key.secret_env, f"keys[{key.id}].secret_env")
        if config.client_auth.required and key.secret_env == config.client_auth.token_env:
            raise ConfigError(f"keys[{key.id}].secret_env must differ from client_auth.token_env")
        if key.priority < 0:
            raise ConfigError(f"keys[{key.id}].priority cannot be negative")
        if key.base_url:
            _validate_base_url(key.base_url, f"keys[{key.id}].base_url")
        if key.egress_proxy_env:
            _validate_env(key.egress_proxy_env, f"keys[{key.id}].egress_proxy_env")


def resolve_egress_proxy(config: AppConfig, key: KeyConfig) -> str | None:
    env_name = key.egress_proxy_env or config.upstream.egress_proxy_env
    if not env_name:
        return None
    value = os.environ.get(env_name, "").strip()
    if not value:
        raise ConfigError(f"egress proxy environment variable is missing: {env_name}")
    parsed = urlsplit(value)
    if parsed.scheme != "http" or not parsed.hostname:
        raise ConfigError(f"{env_name} must contain an http:// proxy URL")
    if parsed.path not in {"", "/"} or parsed.query or parsed.fragment:
        raise ConfigError(f"{env_name} proxy URL cannot contain a path, query, or fragment")
    try:
        proxy_port = parsed.port or 80
    except ValueError as exc:
        raise ConfigError(f"{env_name} contains an invalid proxy port") from exc
    if parsed.hostname in {"127.0.0.1", "localhost", "::1"} and proxy_port == config.listen.port:
        raise ConfigError(f"{env_name} points back to this proxy and would create a loop")
    return value


def replace_keys(config: AppConfig, keys: list[KeyConfig] | tuple[KeyConfig, ...]) -> AppConfig:
    updated = AppConfig(
        schema_version=config.schema_version,
        listen=config.listen,
        client_auth=config.client_auth,
        routing=config.routing,
        upstream=config.upstream,
        keys=tuple(keys),
    )
    validate_config(updated)
    return updated


def runtime_diagnostics(config: AppConfig) -> tuple[list[str], list[str]]:
    errors: list[str] = []
    warnings: list[str] = []
    if config.client_auth.required and not os.environ.get(config.client_auth.token_env, "").strip():
        errors.append(f"client token environment variable is missing: {config.client_auth.token_env}")

    enabled = [key for key in config.keys if key.enabled]
    if not enabled:
        errors.append("no enabled API keys are configured")
    for key in enabled:
        if not os.environ.get(key.secret_env, "").strip():
            warnings.append(f"key {key.id} is enabled but {key.secret_env} is not set")
        try:
            resolve_egress_proxy(config, key)
        except ConfigError as exc:
            errors.append(str(exc))

    if enabled and not any(os.environ.get(key.secret_env, "").strip() for key in enabled):
        errors.append("none of the enabled API key environment variables are available")
    if config.routing.max_attempts > 1:
        warnings.append("automatic retry is enabled; a failed POST may have reached the upstream before retry")
    return errors, warnings


def _parse_key(raw: Any, index: int) -> KeyConfig:
    item = _mapping(raw, f"keys[{index}]")
    try:
        key_id = str(item["id"])
        secret_env = str(item["secret_env"])
    except KeyError as exc:
        raise ConfigError(f"keys[{index}] is missing {exc.args[0]}") from exc
    return KeyConfig(
        id=key_id,
        secret_env=secret_env,
        enabled=_bool(item.get("enabled", True), f"keys[{index}].enabled"),
        priority=int(item.get("priority", 100)),
        base_url=_optional_string(item.get("base_url")),
        egress_proxy_env=_optional_string(item.get("egress_proxy_env")),
    )


def _mapping(value: Any, name: str) -> dict[str, Any]:
    if value is None:
        return {}
    if not isinstance(value, dict):
        raise ConfigError(f"{name} must be a JSON object")
    return value


def _bool(value: Any, name: str) -> bool:
    if not isinstance(value, bool):
        raise ConfigError(f"{name} must be true or false")
    return value


def _optional_string(value: Any) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def _validate_env(value: str, name: str) -> None:
    if not _ENV_PATTERN.fullmatch(value):
        raise ConfigError(f"{name} is not a valid environment variable name")


def _validate_base_url(value: str, name: str) -> None:
    parsed = urlsplit(value)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        raise ConfigError(f"{name} must be an http:// or https:// URL")
    if parsed.username or parsed.password:
        raise ConfigError(f"{name} cannot contain credentials")
    if parsed.query or parsed.fragment:
        raise ConfigError(f"{name} cannot contain a query or fragment")
    try:
        parsed.port
    except ValueError as exc:
        raise ConfigError(f"{name} contains an invalid port") from exc
    if parsed.scheme == "http" and parsed.hostname not in {"127.0.0.1", "localhost", "::1"}:
        raise ConfigError(f"{name} must use https:// unless it targets loopback")
