from __future__ import annotations

import os
import threading
import time
from dataclasses import dataclass

from .config import AppConfig, KeyConfig


@dataclass
class KeyState:
    consecutive_failures: int = 0
    cooldown_until: float = 0.0
    total_requests: int = 0
    last_status: int | None = None
    last_error: str | None = None


@dataclass(frozen=True)
class SelectedKey:
    config: KeyConfig
    secret: str


class KeyPool:
    def __init__(self, config: AppConfig, *, clock=time.monotonic):
        self._config = config
        self._clock = clock
        self._states = {key.id: KeyState() for key in config.keys}
        self._cursor = 0
        self._lock = threading.Lock()

    def select(self) -> list[SelectedKey]:
        with self._lock:
            now = self._clock()
            ready: list[SelectedKey] = []
            for key in self._config.keys:
                state = self._states[key.id]
                secret = os.environ.get(key.secret_env, "").strip()
                if key.enabled and secret and state.cooldown_until <= now:
                    ready.append(SelectedKey(key, secret))

            ready.sort(key=lambda item: (item.config.priority, item.config.id))
            if self._config.routing.strategy == "round_robin" and ready:
                start = self._cursor % len(ready)
                ready = ready[start:] + ready[:start]
                self._cursor = (start + 1) % len(ready)

            return ready[: self._config.routing.max_attempts]

    def record_success(self, key_id: str, status: int) -> None:
        with self._lock:
            state = self._states[key_id]
            state.consecutive_failures = 0
            state.cooldown_until = 0.0
            state.total_requests += 1
            state.last_status = status
            state.last_error = None

    def record_non_retryable(self, key_id: str, status: int) -> None:
        with self._lock:
            state = self._states[key_id]
            state.total_requests += 1
            state.last_status = status
            state.last_error = f"upstream returned HTTP {status}"

    def record_failure(self, key_id: str, error: str, status: int | None = None) -> None:
        with self._lock:
            state = self._states[key_id]
            state.total_requests += 1
            state.consecutive_failures += 1
            state.last_status = status
            state.last_error = error
            if state.consecutive_failures >= self._config.routing.failure_threshold:
                state.cooldown_until = self._clock() + self._config.routing.cooldown_seconds

    def snapshot(self) -> dict[str, object]:
        with self._lock:
            now = self._clock()
            keys = []
            for key in self._config.keys:
                state = self._states[key.id]
                secret_ready = bool(os.environ.get(key.secret_env, "").strip())
                keys.append(
                    {
                        "id": key.id,
                        "enabled": key.enabled,
                        "secret_ready": secret_ready,
                        "priority": key.priority,
                        "available": key.enabled and secret_ready and state.cooldown_until <= now,
                        "consecutive_failures": state.consecutive_failures,
                        "cooldown_remaining_seconds": max(0, round(state.cooldown_until - now)),
                        "total_requests": state.total_requests,
                        "last_status": state.last_status,
                        "last_error": state.last_error,
                    }
                )
            return {"strategy": self._config.routing.strategy, "keys": keys}
