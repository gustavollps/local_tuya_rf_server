import sys
import threading
import traceback
from contextlib import contextmanager
from typing import Any, Iterator

from app.device_registry import find_rf_binding, public_device, public_rf_binding
from app.devices import RfDeviceBinding, TuyaDeviceConfig
from app.errors import DeviceCommunicationError
from app.history import CommandHistory, StateHistory
from app.operations import DeviceOperationRunner
from app.poller import DeviceStatePoller
from app.state_cache import DeviceStateCache
from app.tuya_client import read_state


def write_state_fast(
    config: TuyaDeviceConfig,
    requested_state: bool | str,
    dps: int,
    cache: DeviceStateCache,
    runner: DeviceOperationRunner,
    read_timeout: float,
    write_timeout: float,
    write_retries: int,
) -> dict[str, Any]:
    cached = cache.get(config, dps)
    before = cached.state if cached else None
    before_cache = cached.public() if cached else None
    used_cached_toggle = False

    if requested_state == "toggle":
        if isinstance(before, bool):
            target = not before
            used_cached_toggle = True
        else:
            before, before_status = runner.current_relay_state(
                config,
                dps,
                read_timeout,
                dedupe=True,
            )
            cache.update(config, dps, before, before_status)
            if before is None:
                raise DeviceCommunicationError(
                    f"Cannot toggle because DPS {dps} is not a readable boolean"
                )
            target = not before
    else:
        target = requested_state

    write_result = None
    last_error: Exception | None = None
    for attempt in range(1, write_retries + 1):
        try:
            write_result = runner.write_relay_state(config, dps, target, write_timeout)
            if isinstance(write_result, dict) and "Err" in write_result:
                raise DeviceCommunicationError(f"TinyTuya write error: {write_result}")
            break
        except Exception as exc:
            last_error = exc
            if attempt == write_retries:
                raise DeviceCommunicationError(
                    f"Failed to write device state after {write_retries} attempts: {exc}"
                ) from exc

    cache.update(config, dps, target, raw=None)
    return {
        "device": public_device(config),
        "dps": dps,
        "requested_state": requested_state,
        "target_state": target,
        "before_state": before,
        "after_state": target,
        "ok": True,
        "verified": False,
        "cache_used_for_toggle": used_cached_toggle,
        "before_cache": before_cache,
        "write_attempts": attempt,
        "write_timeout": write_timeout,
        "write_result": write_result,
        "last_error": str(last_error) if last_error else None,
    }


class TuyaService:
    def __init__(
        self,
        *,
        tuya_timeout: float,
        write_timeout: float,
        write_retries: int,
        raw_rf_timeout: float,
        raw_rf_retries: int,
        quiet: bool,
        show_tracebacks: bool,
        state_cache: DeviceStateCache,
        operation_runner: DeviceOperationRunner,
        state_history: StateHistory,
        command_history: CommandHistory,
        state_poller: DeviceStatePoller | None,
    ) -> None:
        self.tuya_timeout = tuya_timeout
        self.write_timeout = write_timeout
        self.write_retries = write_retries
        self.raw_rf_timeout = raw_rf_timeout
        self.raw_rf_retries = raw_rf_retries
        self.quiet = quiet
        self.show_tracebacks = show_tracebacks
        self.state_cache = state_cache
        self.operation_runner = operation_runner
        self.state_history = state_history
        self.command_history = command_history
        self.state_poller = state_poller

    @contextmanager
    def foreground_device_request(self) -> Iterator[None]:
        if self.state_poller is None:
            yield
            return
        with self.state_poller.foreground_request():
            yield

    def read_state_history(self) -> str:
        return self.state_history.read_text()

    def read_command_history(self) -> str:
        return self.command_history.read_text()

    def record_state_history(
        self,
        *,
        config: TuyaDeviceConfig,
        state: bool | None,
    ) -> None:
        self.state_history.record(config, state)

    def read_state(self, config: TuyaDeviceConfig, dps: int) -> dict[str, Any]:
        with self.foreground_device_request():
            response = read_state(config, dps, self.tuya_timeout, self.operation_runner)
        self.state_cache.update(config, dps, response["state"], response["raw"])
        self.record_state_history(
            config=config,
            state=response["state"],
        )
        response["cache"] = self.state_cache.get(config, dps).public()
        return response

    def write_state(
        self,
        config: TuyaDeviceConfig,
        requested_state: bool | str,
        dps: int,
    ) -> dict[str, Any]:
        with self.foreground_device_request():
            response = write_state_fast(
                config=config,
                requested_state=requested_state,
                dps=dps,
                cache=self.state_cache,
                runner=self.operation_runner,
                read_timeout=self.tuya_timeout,
                write_timeout=self.write_timeout,
                write_retries=self.write_retries,
            )
        response["cache"] = self.state_cache.get(config, dps).public()
        self.record_state_history(
            config=config,
            state=response["after_state"],
        )
        return response

    def handle_raw_rf(self, rf_codes: list[int], raw_payload: dict[str, Any]) -> dict[str, Any]:
        accepted = []
        ignored = []
        for rf_code in rf_codes:
            binding = find_rf_binding(rf_code)
            if binding is None:
                ignored.append({"code": rf_code, "matched": False})
                continue

            thread = threading.Thread(
                target=self.run_raw_rf_command,
                args=(rf_code, binding),
                name=f"raw-rf-{rf_code}",
                daemon=True,
            )
            thread.start()
            accepted.append(
                {
                    "code": rf_code,
                    "matched": True,
                    "binding": public_rf_binding(binding),
                    "action": "toggle",
                }
            )

        response = {
            "ok": True,
            "accepted": accepted,
            "ignored": ignored,
            "raw_count": len(rf_codes),
            "raw": raw_payload,
        }
        for rf_code in rf_codes:
            self.command_history.record(rf_code)
        return response

    def run_raw_rf_command(self, rf_code: int, binding: RfDeviceBinding) -> None:
        try:
            with self.foreground_device_request():
                response = write_state_fast(
                    config=binding.device,
                    requested_state="toggle",
                    dps=binding.device.relay_dps,
                    cache=self.state_cache,
                    runner=self.operation_runner,
                    read_timeout=self.raw_rf_timeout,
                    write_timeout=self.raw_rf_timeout,
                    write_retries=self.raw_rf_retries,
                )
            self.record_state_history(
                config=binding.device,
                state=response["after_state"],
            )
            if not self.quiet:
                print(
                    f"RF {rf_code} ({binding.label}) toggled {binding.device.key_name}: "
                    f"ok={response['ok']}",
                    file=sys.stderr,
                )
        except Exception as exc:
            if self.show_tracebacks:
                traceback.print_exc()
            if not self.quiet:
                print(
                    f"RF {rf_code} ({binding.label}) failed for {binding.device.key_name}: {exc}",
                    file=sys.stderr,
                )
