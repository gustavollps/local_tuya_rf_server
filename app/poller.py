import sys
import threading
import time
from contextlib import contextmanager
from typing import Iterator

from app.devices import TuyaDeviceConfig
from app.history import StateHistory
from app.operations import DeviceOperationRunner
from app.state_cache import DeviceStateCache


class DeviceStatePoller:
    def __init__(
        self,
        devices: list[TuyaDeviceConfig],
        cache: DeviceStateCache,
        runner: DeviceOperationRunner,
        interval: float,
        timeout: float,
        quiet: bool,
        state_history: StateHistory | None = None,
    ) -> None:
        self.devices = devices
        self.cache = cache
        self.runner = runner
        self.interval = interval
        self.timeout = timeout
        self.quiet = quiet
        self.state_history = state_history
        self._stop_event = threading.Event()
        self._condition = threading.Condition()
        self._foreground_requests = 0
        self._thread = threading.Thread(target=self._run, name="tuya-state-poller", daemon=True)

    def start(self) -> None:
        self._thread.start()

    def stop(self) -> None:
        self._stop_event.set()
        with self._condition:
            self._condition.notify_all()
        self._thread.join(timeout=2)

    @contextmanager
    def foreground_request(self) -> Iterator[None]:
        with self._condition:
            self._foreground_requests += 1
            self._condition.notify_all()
        try:
            yield
        finally:
            with self._condition:
                self._foreground_requests -= 1
                self._condition.notify_all()

    def _run(self) -> None:
        while not self._stop_event.is_set():
            started = time.monotonic()
            self.poll_once()
            elapsed = time.monotonic() - started
            wait_seconds = max(0.0, self.interval - elapsed)
            self._stop_event.wait(wait_seconds)

    def poll_once(self) -> None:
        for config in self.devices:
            if self._stop_event.is_set():
                return
            self._wait_for_foreground_requests()
            if self._stop_event.is_set():
                return

            dps = config.relay_dps
            try:
                state, raw = self.runner.current_relay_state(
                    config,
                    dps,
                    self.timeout,
                    dedupe=True,
                )
                self.cache.update(config, dps, state, raw)
                if self.state_history is not None:
                    self.state_history.record(config, state)
            except Exception as exc:
                self.cache.update_error(config, dps, str(exc))
                if not self.quiet:
                    print(f"Poll failed for {config.key_name}: {exc}", file=sys.stderr)

    def _wait_for_foreground_requests(self) -> None:
        with self._condition:
            while self._foreground_requests > 0 and not self._stop_event.is_set():
                self._condition.wait(timeout=0.25)
