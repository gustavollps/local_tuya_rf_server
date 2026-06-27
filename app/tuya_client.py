from typing import Any

import tinytuya

from app.device_registry import public_device
from app.devices import TuyaDeviceConfig
from app.errors import DeviceCommunicationError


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


def read_state(
    config: TuyaDeviceConfig,
    dps: int,
    timeout: float,
    runner=None,
) -> dict[str, Any]:
    if runner is None:
        state, status = current_relay_state_for_config(config, dps, timeout)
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
