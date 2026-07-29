import os
import unittest
from unittest.mock import patch

from api_key_proxy.config import AppConfig, KeyConfig, RoutingConfig
from api_key_proxy.router import KeyPool


class KeyPoolTests(unittest.TestCase):
    def test_round_robin_rotates_first_candidate(self):
        config = AppConfig(
            routing=RoutingConfig(strategy="round_robin", max_attempts=2),
            keys=(
                KeyConfig(id="one", secret_env="KEY_ONE", priority=10),
                KeyConfig(id="two", secret_env="KEY_TWO", priority=20),
            ),
        )
        with patch.dict(os.environ, {"KEY_ONE": "secret-one", "KEY_TWO": "secret-two"}):
            pool = KeyPool(config)
            self.assertEqual([item.config.id for item in pool.select()], ["one", "two"])
            self.assertEqual([item.config.id for item in pool.select()], ["two", "one"])

    def test_failed_key_enters_cooldown(self):
        now = [100.0]
        config = AppConfig(
            routing=RoutingConfig(failure_threshold=1, cooldown_seconds=30),
            keys=(KeyConfig(id="one", secret_env="KEY_ONE"),),
        )
        with patch.dict(os.environ, {"KEY_ONE": "secret-one"}):
            pool = KeyPool(config, clock=lambda: now[0])
            self.assertEqual(len(pool.select()), 1)
            pool.record_failure("one", "network error")
            self.assertEqual(pool.select(), [])
            now[0] += 31
            self.assertEqual(len(pool.select()), 1)

    def test_missing_environment_secret_is_not_available(self):
        config = AppConfig(keys=(KeyConfig(id="one", secret_env="KEY_THAT_IS_NOT_SET"),))
        with patch.dict(os.environ, {}, clear=True):
            pool = KeyPool(config)
            self.assertEqual(pool.select(), [])
            snapshot = pool.snapshot()
            self.assertFalse(snapshot["keys"][0]["secret_ready"])


if __name__ == "__main__":
    unittest.main()
