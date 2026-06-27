import argparse
import concurrent.futures
import json
import multiprocessing
import queue
import sys
import threading
import time
import traceback
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Iterator
from urllib.parse import parse_qs, unquote, urlparse

import tinytuya

from devices import DEVICES, RfDeviceBinding, TuyaDeviceConfig, find_device, find_rf_binding

DEFAULT_HOST = "0.0.0.0"
DEFAULT_PORT = 8080
DEFAULT_TIMEOUT = 5.0
DEFAULT_HEALTH_LOGGING = False
DEFAULT_POLL_INTERVAL = 20.0
DEFAULT_POLL_TIMEOUT = 3.0
DEFAULT_WRITE_TIMEOUT = 2.0
DEFAULT_WRITE_RETRIES = 3
DEFAULT_RAW_RF_TIMEOUT = 1.0
DEFAULT_RAW_RF_RETRIES = 3
DEFAULT_TUYA_WORKERS = 8
DEFAULT_STATE_HISTORY_FILE = "state_history.txt"
DEFAULT_COMMAND_HISTORY_FILE = "command_history.txt"
DEFAULT_POLL_DEVICE_KEYS = (
    "BUG_TRAP",
    "POOL_LIGHTS",
    "BEDROOM_LIGHTS",
    "PORCH_LIGHTS",
    "LIVING_ROOM_LIGHTS",
    "KITCHEN_LIGHTS"
)

class TuyaServerError(Exception):
    status = HTTPStatus.BAD_REQUEST


class DeviceNotFoundError(TuyaServerError):
    status = HTTPStatus.NOT_FOUND


class BadRequestError(TuyaServerError):
    status = HTTPStatus.BAD_REQUEST


class DeviceCommunicationError(TuyaServerError):
    status = HTTPStatus.BAD_GATEWAY


class DeviceOperationTimeoutError(DeviceCommunicationError):
    pass


def local_timestamp() -> str:
    return datetime.now().strftime("%Y-%m-%dT%H:%M:%S")


class SimpleLineHistory:
    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        self._lock = threading.Lock()

    def append_line(self, line: str) -> None:
        with self._lock:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with self.path.open("a", encoding="utf-8") as history_file:
                history_file.write(line + "\n")

    def read_text(self) -> str:
        if not self.path.exists():
            return ""
        with self._lock:
            return self.path.read_text(encoding="utf-8")


class StateHistory(SimpleLineHistory):
    def __init__(self, path: str | Path) -> None:
        super().__init__(path)
        self._last_states = self._load_last_states()

    def record(self, config: TuyaDeviceConfig, state: bool | None) -> None:
        if not isinstance(state, bool):
            return

        key = config.key_name
        with self._lock:
            if self._last_states.get(key) == state:
                return
            self._last_states[key] = state
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with self.path.open("a", encoding="utf-8") as history_file:
                history_file.write(f"{config.key_name}, {config.ip}, {state}, {local_timestamp()}\n")

    def _load_last_states(self) -> dict[str, bool]:
        if not self.path.exists():
            return {}

        last_states: dict[str, bool] = {}
        for line in self.path.read_text(encoding="utf-8").splitlines():
            parts = [part.strip() for part in line.split(",")]
            if len(parts) < 3:
                continue
            if parts[2] == "True":
                last_states[parts[0]] = True
            elif parts[2] == "False":
                last_states[parts[0]] = False
        return last_states


class CommandHistory(SimpleLineHistory):
    def record(self, command_code: int) -> None:
        self.append_line(f"{command_code}, {local_timestamp()}")


def build_device(config: TuyaDeviceConfig, timeout: float):
    device = tinytuya.Device(
        config.id,
        address=config.ip,
        local_key=config.local_key,
        version=config.version,
        connection_timeout=timeout,
    )
    device.set_version(config.version)
    device.set_socketTimeout(timeout)
    device.set_retry(True)
    return device


def public_device(config: TuyaDeviceConfig) -> dict[str, Any]:
    return {
        "key": config.key_name,
        "name": config.name,
        "id": config.id,
        "ip": config.ip,
        "version": config.version,
        "relay_dps": config.relay_dps,
        "port": config.port,
    }


def public_rf_binding(binding: RfDeviceBinding) -> dict[str, Any]:
    return {
        "label": binding.label,
        "rf_code": binding.rf_code,
        "device": public_device(binding.device),
    }


def get_dps_data(status: Any) -> dict[str, Any]:
    if not isinstance(status, dict):
        return {}
    dps_data = status.get("dps") or status.get("data", {}).get("dps") or {}
    return dps_data if isinstance(dps_data, dict) else {}


def current_relay_state(device, dps: int) -> tuple[bool | None, dict[str, Any]]:
    try:
        status = device.status()
    except Exception as exc:
        raise DeviceCommunicationError(f"Failed to read device status: {exc}") from exc

    if not isinstance(status, dict):
        raise DeviceCommunicationError("TinyTuya returned a non-JSON status response")
    if "Err" in status:
        raise DeviceCommunicationError(f"TinyTuya status error: {status}")

    value = get_dps_data(status).get(str(dps))
    return value if isinstance(value, bool) else None, status


def current_relay_state_for_config(
    config: TuyaDeviceConfig,
    dps: int,
    timeout: float,
) -> tuple[bool | None, dict[str, Any]]:
    return current_relay_state(build_device(config, timeout), dps)


def run_status_operation(queue_out, config: TuyaDeviceConfig, dps: int, timeout: float) -> None:
    try:
        queue_out.put(("ok", current_relay_state_for_config(config, dps, timeout)))
    except Exception as exc:
        queue_out.put(("error", str(exc)))


def current_relay_state_with_process_timeout(
    config: TuyaDeviceConfig,
    dps: int,
    timeout: float,
) -> tuple[bool | None, dict[str, Any]]:
    ctx = multiprocessing.get_context()
    result_queue = ctx.Queue(maxsize=1)
    process = ctx.Process(
        target=run_status_operation,
        args=(result_queue, config, dps, timeout),
        daemon=True,
    )
    process.start()
    process.join(timeout)

    if process.is_alive():
        process.terminate()
        process.join(timeout=0.5)
        if process.is_alive() and hasattr(process, "kill"):
            process.kill()
            process.join(timeout=0.5)
        raise DeviceOperationTimeoutError(
            f"Timed out after {timeout:g}s waiting for status on {config.key_name}"
        )

    try:
        status, payload = result_queue.get_nowait()
    except queue.Empty as exc:
        raise DeviceCommunicationError(
            f"Status process exited without a response for {config.key_name}"
        ) from exc

    if status == "ok":
        return payload
    raise DeviceCommunicationError(payload)


class DeviceOperationRunner:
    def __init__(self, max_workers: int) -> None:
        self._executor = concurrent.futures.ThreadPoolExecutor(
            max_workers=max_workers,
            thread_name_prefix="tuya-op",
        )
        self._lock = threading.Lock()
        self._in_flight: dict[tuple[str, str, int], concurrent.futures.Future] = {}

    def shutdown(self) -> None:
        self._executor.shutdown(wait=False, cancel_futures=True)

    def current_relay_state(
        self,
        config: TuyaDeviceConfig,
        dps: int,
        timeout: float,
        *,
        dedupe: bool,
    ) -> tuple[bool | None, dict[str, Any]]:
        key = ("status", config.key_name, dps)
        if dedupe:
            with self._lock:
                existing = self._in_flight.get(key)
                if existing is not None and not existing.done():
                    return self._result(existing, key, timeout)

                future = self._executor.submit(
                    current_relay_state_with_process_timeout,
                    config,
                    dps,
                    timeout,
                )
                self._in_flight[key] = future
                future.add_done_callback(lambda done_future: self._clear_finished(key, done_future))
        else:
            future = self._executor.submit(
                current_relay_state_with_process_timeout,
                config,
                dps,
                timeout,
            )
        return self._result(future, key, timeout + 1.0)

    def write_relay_state(
        self,
        config: TuyaDeviceConfig,
        dps: int,
        state: bool,
        timeout: float,
    ) -> Any:
        print(f"writing relay state to {config.key_name}")
        key = ("write", config.key_name, dps)
        future = self._submit(
            key,
            lambda: build_device(config, timeout).set_status(state, switch=dps),
            dedupe=False,
        )
        return self._result(future, key, timeout)

    def _submit(self, key, operation, *, dedupe: bool):
        with self._lock:
            existing = self._in_flight.get(key)
            if dedupe and existing is not None and not existing.done():
                return existing

            future = self._executor.submit(operation)
            self._in_flight[key] = future
            future.add_done_callback(lambda done_future: self._clear_finished(key, done_future))
            return future

    def _result(self, future, key, timeout: float):
        try:
            return future.result(timeout=timeout)
        except concurrent.futures.TimeoutError as exc:
            future.cancel()
            raise DeviceOperationTimeoutError(
                f"Timed out after {timeout:g}s waiting for {key[0]} on {key[1]}"
            ) from exc

    def _clear_finished(self, key, future) -> None:
        with self._lock:
            if self._in_flight.get(key) is future:
                self._in_flight.pop(key, None)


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
            # print(f"pooling for {config.key_name}")
            try:
                state, raw = self.runner.current_relay_state(
                    config,
                    dps,
                    self.timeout,
                    dedupe=True,
                )
                # print("pooled")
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


def parse_bool_state(value: Any) -> bool | str:
    if isinstance(value, bool):
        return value
    if isinstance(value, int) and value in (0, 1):
        return bool(value)
    if isinstance(value, str):
        normalized = value.strip().lower()
        if normalized in ("on", "true", "1"):
            return True
        if normalized in ("off", "false", "0"):
            return False
        if normalized == "toggle":
            return "toggle"
    raise BadRequestError("state must be on, off, true, false, 1, 0, or toggle")


def read_state(
    config: TuyaDeviceConfig,
    dps: int,
    timeout: float,
    runner: DeviceOperationRunner | None = None,
) -> dict[str, Any]:
    if runner is None:
        device = build_device(config, timeout)
        state, status = current_relay_state(device, dps)
    else:
        state, status = runner.current_relay_state(config, dps, timeout, dedupe=True)
    return {
        "device": public_device(config),
        "dps": dps,
        "state": state,
        "raw": status,
    }


def write_state(
    config: TuyaDeviceConfig,
    requested_state: bool | str,
    dps: int,
    timeout: float,
) -> dict[str, Any]:
    device = build_device(config, timeout)
    before, before_status = current_relay_state(device, dps)

    if requested_state == "toggle":
        if before is None:
            raise DeviceCommunicationError(
                f"Cannot toggle because DPS {dps} is not a readable boolean"
            )
        target = not before
    else:
        target = requested_state

    try:
        write_result = device.set_status(target, switch=dps)
    except Exception as exc:
        raise DeviceCommunicationError(f"Failed to write device state: {exc}") from exc

    if isinstance(write_result, dict) and "Err" in write_result:
        raise DeviceCommunicationError(f"TinyTuya write error: {write_result}")

    after, after_status = current_relay_state(device, dps)
    return {
        "device": public_device(config),
        "dps": dps,
        "requested_state": requested_state,
        "target_state": target,
        "before_state": before,
        "after_state": after,
        "ok": after == target,
        "write_result": write_result,
        "before_raw": before_status,
        "after_raw": after_status,
    }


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


def parse_dps(value: Any, default: int) -> int:
    if value is None:
        return default
    try:
        dps = int(value)
    except (TypeError, ValueError) as exc:
        raise BadRequestError("dps must be an integer") from exc
    if dps <= 0:
        raise BadRequestError("dps must be greater than zero")
    return dps


def parse_rf_code(value: Any) -> int:
    try:
        rf_code = int(value)
    except (TypeError, ValueError) as exc:
        raise BadRequestError("code must be an integer") from exc
    if rf_code <= 0:
        raise BadRequestError("code must be greater than zero")
    return rf_code


def parse_rf_codes(body: dict[str, Any]) -> list[int]:
    if "codes" in body:
        values = body["codes"]
        if not isinstance(values, list):
            raise BadRequestError("codes must be a list of integers")
        if not values:
            raise BadRequestError("codes must not be empty")
        return [parse_rf_code(value) for value in values]

    return [parse_rf_code(body.get("code", body.get("rf_code")))]


def first_query_value(query: dict[str, list[str]], key: str) -> str | None:
    values = query.get(key)
    if not values:
        return None
    return values[0]


def get_device_or_raise(value: str) -> TuyaDeviceConfig:
    device = find_device(value)
    if not device:
        raise DeviceNotFoundError(f"Unknown device: {value}")
    return device


def parse_device_keys(value: str) -> list[TuyaDeviceConfig]:
    keys = [key.strip() for key in value.split(",") if key.strip()]
    devices: list[TuyaDeviceConfig] = []
    unknown: list[str] = []
    for key in keys:
        device = find_device(key)
        if device is None:
            unknown.append(key)
        else:
            devices.append(device)
    if unknown:
        raise BadRequestError(f"Unknown poll device key(s): {', '.join(unknown)}")
    return devices


class TuyaRequestHandler(BaseHTTPRequestHandler):
    server: "TuyaHTTPServer"

    def do_GET(self):
        self.handle_request("GET")

    def do_POST(self):
        self.handle_request("POST")

    def do_OPTIONS(self):
        self.send_response(HTTPStatus.NO_CONTENT)
        self.send_cors_headers()
        self.send_header("Allow", "GET, POST, OPTIONS")
        self.end_headers()

    def handle_request(self, method: str):
        try:
            response, status = self.route(method)
            if isinstance(response, str):
                self.write_text(response, status)
            else:
                self.write_json(response, status)
        except TuyaServerError as exc:
            self.write_error(exc.status, str(exc))
        except Exception as exc:
            if self.server.show_tracebacks:
                traceback.print_exc()
            self.write_error(HTTPStatus.INTERNAL_SERVER_ERROR, str(exc))

    def route(self, method: str) -> tuple[dict[str, Any] | str, HTTPStatus]:
        parsed = urlparse(self.path)
        parts = [unquote(part) for part in parsed.path.split("/") if part]
        query = parse_qs(parsed.query)
        print(f"got {method}")

        if method == "GET" and parts in ([], ["health"]):
            return {
                "ok": True,
                "uptime_seconds": round(time.monotonic() - self.server.started_at, 3),
            }, HTTPStatus.OK

        if method == "GET" and parts == ["devices"]:
            return {"devices": [public_device(device) for device in DEVICES]}, HTTPStatus.OK

        if method == "GET" and parts == ["state_history"]:
            return self.server.read_state_history(), HTTPStatus.OK

        if method == "GET" and parts == ["command_history"]:
            return self.server.read_command_history(), HTTPStatus.OK

        if method == "POST" and parts == ["raw_rf"]:
            body = self.read_json_body(optional=False)
            print(f"got body {body}")
            rf_codes = parse_rf_codes(body)
            return self.server.handle_raw_rf(rf_codes, body), HTTPStatus.ACCEPTED

        if len(parts) < 2 or parts[0] != "devices":
            raise DeviceNotFoundError("Endpoint not found")

        config = get_device_or_raise(parts[1])

        if method == "GET" and len(parts) == 2:
            return {"device": public_device(config)}, HTTPStatus.OK

        if method == "GET" and len(parts) == 3 and parts[2] in ("state", "status"):
            body = self.read_json_body(optional=True)
            dps = parse_dps(body.get("dps", first_query_value(query, "dps")), config.relay_dps)
            return self.server.read_state(config, dps), HTTPStatus.OK

        if method == "POST" and len(parts) == 3 and parts[2] in ("state", "status"):
            body = self.read_json_body(optional=False)
            requested_state = parse_bool_state(body.get("state", body.get("on")))
            dps = parse_dps(body.get("dps"), config.relay_dps)
            return self.server.write_state(config, requested_state, dps), HTTPStatus.OK

        if method == "POST" and len(parts) == 3 and parts[2] in ("on", "off", "toggle"):
            body = self.read_json_body(optional=True)
            dps = parse_dps(body.get("dps"), config.relay_dps)
            requested_state = parse_bool_state(parts[2])
            return self.server.write_state(config, requested_state, dps), HTTPStatus.OK

        raise DeviceNotFoundError("Endpoint not found")

    def read_json_body(self, optional: bool) -> dict[str, Any]:
        length = int(self.headers.get("Content-Length") or 0)
        if length == 0:
            if optional:
                return {}
            raise BadRequestError("JSON body is required")

        raw = self.rfile.read(length)
        try:
            body = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise BadRequestError("Request body must be valid JSON") from exc

        if not isinstance(body, dict):
            raise BadRequestError("Request body must be a JSON object")
        return body

    def write_json(self, value: dict[str, Any], status: HTTPStatus):
        data = json.dumps(value, indent=2, default=str).encode("utf-8")
        self.send_response(status)
        self.send_cors_headers()
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def write_text(self, value: str, status: HTTPStatus):
        data = value.encode("utf-8")
        self.send_response(status)
        self.send_cors_headers()
        self.send_header("Content-Type", "text/plain; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def write_error(self, status: HTTPStatus, message: str):
        self.write_json({"ok": False, "error": message}, status)

    def send_cors_headers(self):
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")

    def log_message(self, format: str, *args):
        if not self.server.log_health_checks and self.path.split("?", 1)[0] in ("", "/", "/health"):
            return
        if not self.server.quiet:
            super().log_message(format, *args)


class TuyaHTTPServer(ThreadingHTTPServer):
    def __init__(
        self,
        server_address: tuple[str, int],
        handler_class,
        tuya_timeout: float,
        quiet: bool,
        show_tracebacks: bool,
        log_health_checks: bool,
        poll_devices: list[TuyaDeviceConfig],
        poll_interval: float,
        poll_timeout: float,
        write_timeout: float,
        write_retries: int,
        enable_state_poller: bool,
        tuya_workers: int,
        raw_rf_timeout: float = DEFAULT_RAW_RF_TIMEOUT,
        raw_rf_retries: int = DEFAULT_RAW_RF_RETRIES,
        state_history_file: str | Path = DEFAULT_STATE_HISTORY_FILE,
        command_history_file: str | Path = DEFAULT_COMMAND_HISTORY_FILE,
    ):
        super().__init__(server_address, handler_class)
        self.tuya_timeout = tuya_timeout
        self.quiet = quiet
        self.show_tracebacks = show_tracebacks
        self.log_health_checks = log_health_checks
        self.started_at = time.monotonic()
        self.state_cache = DeviceStateCache()
        self.operation_runner = DeviceOperationRunner(tuya_workers)
        self.write_timeout = write_timeout
        self.write_retries = write_retries
        self.raw_rf_timeout = raw_rf_timeout
        self.raw_rf_retries = raw_rf_retries
        self.state_history = StateHistory(state_history_file)
        self.command_history = CommandHistory(command_history_file)
        self.state_poller = (
            DeviceStatePoller(
                devices=poll_devices,
                cache=self.state_cache,
                runner=self.operation_runner,
                interval=poll_interval,
                timeout=poll_timeout,
                quiet=quiet,
                state_history=self.state_history,
            )
            if enable_state_poller and poll_devices
            else None
        )
        if self.state_poller is not None:
            self.state_poller.start()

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

    def server_close(self):
        if self.state_poller is not None:
            self.state_poller.stop()
        self.operation_runner.shutdown()
        super().server_close()


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Serve local HTTP endpoints for configured TinyTuya plug devices."
    )
    parser.add_argument("--host", default=DEFAULT_HOST)
    parser.add_argument("--port", type=int, default=DEFAULT_PORT)
    parser.add_argument("--timeout", type=float, default=DEFAULT_TIMEOUT)
    parser.add_argument("--poll-interval", type=float, default=DEFAULT_POLL_INTERVAL)
    parser.add_argument("--poll-timeout", type=float, default=DEFAULT_POLL_TIMEOUT)
    parser.add_argument(
        "--poll-devices",
        default=",".join(DEFAULT_POLL_DEVICE_KEYS),
        help="Comma-separated device keys to poll in the background.",
    )
    parser.add_argument(
        "--disable-state-poller",
        action="store_true",
        help="Disable background state polling and cached toggles.",
    )
    parser.add_argument("--write-timeout", type=float, default=DEFAULT_WRITE_TIMEOUT)
    parser.add_argument("--write-retries", type=int, default=DEFAULT_WRITE_RETRIES)
    parser.add_argument("--tuya-workers", type=int, default=DEFAULT_TUYA_WORKERS)
    parser.add_argument(
        "--state-history-file",
        default=DEFAULT_STATE_HISTORY_FILE,
        help="Text file used by /state_history.",
    )
    parser.add_argument(
        "--command-history-file",
        default=DEFAULT_COMMAND_HISTORY_FILE,
        help="Text file used by /command_history.",
    )
    parser.add_argument("--debug", action="store_true", help="Enable TinyTuya debug logging.")
    parser.add_argument("--quiet", action="store_true", help="Disable request logs.")
    parser.add_argument(
        "--log-health",
        action="store_true",
        default=DEFAULT_HEALTH_LOGGING,
        help="Include /health keep-awake requests in the server logs.",
    )
    parser.add_argument(
        "--tracebacks",
        action="store_true",
        help="Print unexpected exception tracebacks to stderr.",
    )
    args = parser.parse_args()

    if args.debug:
        tinytuya.set_debug(True)

    if args.poll_interval <= 0:
        parser.error("--poll-interval must be greater than zero")
    if args.poll_timeout <= 0:
        parser.error("--poll-timeout must be greater than zero")
    if args.write_timeout <= 0:
        parser.error("--write-timeout must be greater than zero")
    if args.write_retries <= 0:
        parser.error("--write-retries must be greater than zero")
    if args.tuya_workers <= 0:
        parser.error("--tuya-workers must be greater than zero")

    try:
        poll_devices = parse_device_keys(args.poll_devices)
    except BadRequestError as exc:
        parser.error(str(exc))

    server = TuyaHTTPServer(
        (args.host, args.port),
        TuyaRequestHandler,
        tuya_timeout=args.timeout,
        quiet=args.quiet,
        show_tracebacks=args.tracebacks,
        log_health_checks=args.log_health,
        poll_devices=poll_devices,
        poll_interval=args.poll_interval,
        poll_timeout=args.poll_timeout,
        write_timeout=args.write_timeout,
        write_retries=args.write_retries,
        enable_state_poller=not args.disable_state_poller,
        tuya_workers=args.tuya_workers,
        state_history_file=args.state_history_file,
        command_history_file=args.command_history_file,
    )

    print(f"Serving Tuya HTTP API on http://{args.host}:{args.port}", file=sys.stderr)
    print("GET  /health", file=sys.stderr)
    print("GET  /devices", file=sys.stderr)
    print("GET  /state_history", file=sys.stderr)
    print("GET  /command_history", file=sys.stderr)
    print("POST /raw_rf  {\"code\":123456} or {\"codes\":[123456,789012]}", file=sys.stderr)
    print("GET  /devices/{key-or-id-or-name}/state", file=sys.stderr)
    print("POST /devices/{key-or-id-or-name}/state  {\"state\":\"on|off|toggle\"}", file=sys.stderr)
    if server.state_poller is not None:
        print(
            "Polling state cache every "
            f"{args.poll_interval:g}s for: {', '.join(device.key_name for device in poll_devices)}",
            file=sys.stderr,
        )

    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nShutting down.", file=sys.stderr)
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
