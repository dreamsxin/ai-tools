import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from api_key_proxy.config import (
    AppConfig,
    ConfigError,
    KeyConfig,
    ListenConfig,
    RoutingConfig,
    UpstreamConfig,
    load_config,
    resolve_egress_proxy,
    save_config,
    validate_config,
)
from api_key_proxy.transport import build_target_url, mask_url, prepare_upstream_headers, safe_response_headers


class ConfigTests(unittest.TestCase):
    def test_config_round_trip_does_not_store_secret_values(self):
        config = AppConfig(keys=(KeyConfig(id="primary", secret_env="TEST_KEY"),))
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "config.json"
            save_config(path, config)
            loaded = load_config(path)
            text = path.read_text(encoding="utf-8")

        self.assertEqual(loaded, config)
        self.assertIn("TEST_KEY", text)
        self.assertNotIn("sk-secret-value", text)

    def test_retry_statuses_reject_rate_limit_and_auth_failures(self):
        for status in (401, 403, 429):
            config = AppConfig(routing=RoutingConfig(retry_statuses=(status,)))
            with self.subTest(status=status):
                with self.assertRaises(ConfigError):
                    validate_config(config)

    def test_non_loopback_listener_requires_client_auth(self):
        from api_key_proxy.config import ClientAuthConfig

        config = AppConfig(
            listen=ListenConfig(host="0.0.0.0", port=15722),
            client_auth=ClientAuthConfig(required=False),
        )
        with self.assertRaises(ConfigError):
            validate_config(config)

    def test_egress_proxy_loop_is_rejected_and_credentials_are_masked(self):
        config = AppConfig(
            listen=ListenConfig(port=15722),
            upstream=UpstreamConfig(egress_proxy_env="TEST_EGRESS_PROXY"),
        )
        key = KeyConfig(id="primary", secret_env="TEST_KEY")
        with patch.dict(os.environ, {"TEST_EGRESS_PROXY": "http://user:pass@127.0.0.1:15722"}):
            with self.assertRaises(ConfigError):
                resolve_egress_proxy(config, key)
        self.assertEqual(mask_url("http://user:pass@proxy.example:7890"), "http://proxy.example:7890")

    def test_configured_egress_proxy_must_be_present(self):
        config = AppConfig(upstream=UpstreamConfig(egress_proxy_env="TEST_EGRESS_PROXY"))
        key = KeyConfig(id="primary", secret_env="TEST_KEY")
        with patch.dict(os.environ, {}, clear=True):
            with self.assertRaises(ConfigError):
                resolve_egress_proxy(config, key)

    def test_remote_plain_http_upstream_is_rejected(self):
        config = AppConfig(upstream=UpstreamConfig(base_url="http://api.example.com/v1"))
        with self.assertRaises(ConfigError):
            validate_config(config)

    def test_invalid_upstream_and_proxy_ports_are_reported_as_config_errors(self):
        with self.assertRaises(ConfigError):
            validate_config(AppConfig(upstream=UpstreamConfig(base_url="https://api.example.com:not-a-port/v1")))

        config = AppConfig(upstream=UpstreamConfig(egress_proxy_env="TEST_EGRESS_PROXY"))
        key = KeyConfig(id="primary", secret_env="TEST_KEY")
        with patch.dict(os.environ, {"TEST_EGRESS_PROXY": "http://127.0.0.1:not-a-port"}):
            with self.assertRaises(ConfigError):
                resolve_egress_proxy(config, key)

    def test_target_url_does_not_duplicate_v1(self):
        self.assertEqual(
            build_target_url("https://api.example.com/v1", "/v1/responses?stream=true"),
            "https://api.example.com/v1/responses?stream=true",
        )
        self.assertEqual(
            build_target_url("https://api.example.com/gateway", "/v1/responses"),
            "https://api.example.com/gateway/v1/responses",
        )

    def test_connection_scoped_headers_are_not_forwarded(self):
        request_headers = prepare_upstream_headers(
            {"Connection": "keep-alive, X-Remove", "X-Remove": "private", "X-Keep": "ok"},
            "secret",
            0,
        )
        response_headers = safe_response_headers(
            [("Connection", "X-Remove"), ("X-Remove", "private"), ("X-Keep", "ok")]
        )
        self.assertNotIn("X-Remove", request_headers)
        self.assertIn(("X-Keep", "ok"), response_headers)
        self.assertNotIn(("X-Remove", "private"), response_headers)


if __name__ == "__main__":
    unittest.main()
