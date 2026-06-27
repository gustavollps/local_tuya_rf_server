import concurrent.futures
import multiprocessing
import queue
import threading
from typing import Any

from app.devices import TuyaDeviceConfig
from app.errors import DeviceCommunicationError, DeviceOperationTimeoutError
from app.tuya_client import build_device, current_relay_state_for_config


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
