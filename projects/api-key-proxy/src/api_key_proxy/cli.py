from __future__ import annotations

import argparse
import logging
import os
import sys
from dataclasses import replace
from pathlib import Path

from .config import (
    AppConfig,
    ConfigError,
    KeyConfig,
    default_config,
    default_config_path,
    load_config,
    replace_keys,
    runtime_diagnostics,
    save_config,
)
from .server import serve


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="api-key-proxy", description="Local OpenAI-compatible multi-key gateway")
    parser.add_argument("--config", type=Path, default=default_config_path(), help="Path to config.json")
    subparsers = parser.add_subparsers(dest="command", required=True)

    subparsers.add_parser("init", help="Create an empty configuration")
    subparsers.add_parser("check", help="Validate configuration and environment variables")

    serve_parser = subparsers.add_parser("serve", help="Start the local forwarding proxy")
    serve_parser.add_argument("--log-level", choices=("DEBUG", "INFO", "WARNING", "ERROR"), default="INFO")

    keys_parser = subparsers.add_parser("keys", help="Manage API key references")
    key_commands = keys_parser.add_subparsers(dest="keys_command", required=True)
    key_commands.add_parser("list", help="List configured key references")

    add_parser = key_commands.add_parser("add", help="Add an API key environment-variable reference")
    add_parser.add_argument("id")
    add_parser.add_argument("--env", required=True, dest="secret_env")
    add_parser.add_argument("--priority", type=int, default=100)
    add_parser.add_argument("--base-url")
    add_parser.add_argument("--egress-proxy-env")
    add_parser.add_argument("--disabled", action="store_true")

    for action in ("enable", "disable", "remove"):
        action_parser = key_commands.add_parser(action, help=f"{action.capitalize()} a key reference")
        action_parser.add_argument("id")

    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    path = args.config.expanduser()
    try:
        if args.command == "init":
            save_config(path, default_config(), overwrite=False)
            print(f"Created {path.resolve()}")
            return 0

        config = load_config(path)
        if args.command == "check":
            return _check(config, path)
        if args.command == "serve":
            errors, warnings = runtime_diagnostics(config)
            for warning in warnings:
                print(f"warning: {warning}", file=sys.stderr)
            if errors:
                for error in errors:
                    print(f"error: {error}", file=sys.stderr)
                return 2
            logging.basicConfig(
                level=getattr(logging, args.log_level),
                format="%(asctime)s %(levelname)s %(name)s %(message)s",
            )
            serve(config)
            return 0
        if args.command == "keys":
            return _keys(args, config, path)
    except ConfigError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    except OSError as exc:
        print(f"error: unable to start or update the proxy: {exc}", file=sys.stderr)
        return 2
    return 2


def _check(config: AppConfig, path: Path) -> int:
    errors, warnings = runtime_diagnostics(config)
    print(f"Config: {path.resolve()}")
    print(f"Enabled keys: {sum(1 for key in config.keys if key.enabled)}")
    print(f"Ready keys: {sum(1 for key in config.keys if key.enabled and os.environ.get(key.secret_env, '').strip())}")
    print(f"Client auth: {'required' if config.client_auth.required else 'disabled'}")
    print(f"Routing: {config.routing.strategy}, max_attempts={config.routing.max_attempts}")
    for warning in warnings:
        print(f"warning: {warning}")
    for error in errors:
        print(f"error: {error}")
    return 2 if errors else 0


def _keys(args, config: AppConfig, path: Path) -> int:
    if args.keys_command == "list":
        if not config.keys:
            print("No API key references configured.")
            return 0
        print("ID\tENABLED\tREADY\tPRIORITY\tSECRET_ENV\tBASE_URL\tEGRESS_PROXY_ENV")
        for key in sorted(config.keys, key=lambda item: (item.priority, item.id)):
            print(
                f"{key.id}\t{str(key.enabled).lower()}\t"
                f"{str(bool(os.environ.get(key.secret_env, '').strip())).lower()}\t"
                f"{key.priority}\t{key.secret_env}\t{key.base_url or '-'}\t{key.egress_proxy_env or '-'}"
            )
        return 0

    keys = list(config.keys)
    existing = next((key for key in keys if key.id == args.id), None)
    if args.keys_command == "add":
        if existing:
            raise ConfigError(f"Key id already exists: {args.id}")
        keys.append(
            KeyConfig(
                id=args.id,
                secret_env=args.secret_env,
                enabled=not args.disabled,
                priority=args.priority,
                base_url=args.base_url,
                egress_proxy_env=args.egress_proxy_env,
            )
        )
    else:
        if not existing:
            raise ConfigError(f"Unknown key id: {args.id}")
        if args.keys_command == "remove":
            keys = [key for key in keys if key.id != args.id]
        else:
            enabled = args.keys_command == "enable"
            keys = [replace(key, enabled=enabled) if key.id == args.id else key for key in keys]

    save_config(path, replace_keys(config, keys))
    print(f"Updated {path.resolve()}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
