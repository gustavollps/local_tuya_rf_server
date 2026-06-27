import threading
import time
from dataclasses import dataclass
from typing import Any

from app.devices import TuyaDeviceConfig


@dataclass
class CachedRelayState:
    state: bool | None = None
    updated_at: float | None = None
    error: str | None = None
    raw: dict[str, Any] | None = None

    def public(self) -> dict[str, Any]:
        return {
            "state": self.state,
            "updated_at": self.updated_at,
            "age_seconds": None if self.updated_at is None else round(time.time() - self.updated_at, 3),
            "error": self.error,
        }


class DeviceStateCache:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._states: dict[tuple[str, int], CachedRelayState] = {}

    def get(self, config: TuyaDeviceConfig, dps: int) -> CachedRelayState | None:
        with self._lock:
            cached = self._states.get((config.key_name, dps))
            if cached is None:
                return None
            return CachedRelayState(
                state=cached.state,
                updated_at=cached.updated_at,
                error=cached.error,
                raw=cached.raw,
            )

    def update(
        self,
        config: TuyaDeviceConfig,
        dps: int,
        state: bool | None,
        raw: dict[str, Any] | None,
        error: str | None = None,
    ) -> CachedRelayState:
        cached = CachedRelayState(
            state=state,
            updated_at=time.time(),
            error=error,
            raw=raw,
        )
        with self._lock:
            self._states[(config.key_name, dps)] = cached
        return cached

    def update_error(self, config: TuyaDeviceConfig, dps: int, error: str) -> CachedRelayState:
        cached = self.get(config, dps) or CachedRelayState()
        cached.updated_at = time.time()
        cached.error = error
        with self._lock:
            self._states[(config.key_name, dps)] = cached
        return cached

    @property
    def states(self):
        return self._states

    def print_states(self):
        for state in self._states:
            print(f"{state}: {self._states[state].state}")
