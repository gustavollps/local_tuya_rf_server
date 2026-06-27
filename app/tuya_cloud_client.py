from typing import Any

import tinytuya

from app.device_registry import public_device
from app.devices import TuyaDeviceConfig
from app.errors import DeviceCommunicationError


class CloudDeviceAdapter:
    def __init__(self, cloud: Any, device_id: str):
        self._cloud = cloud
        self._device_id = device_id

    def getstatus(self):
        return self._cloud.getstatus(self._device_id)

    def sendcommand(self, commands):
        return self._cloud.sendcommand(self._device_id, commands)


def _config_value(config: Any, *names: str) -> Any:
    for name in names:
        value = getattr(config, name, None)
        if value not in (None, ""):
            return value
    return None


def _cloud_device_id(config: Any) -> str | None:
    value = _config_value(config, "id", "device_id", "api_device_id", "apiDeviceID")
    return value if isinstance(value, str) else None


def build_cloud_client(config: TuyaDeviceConfig):
    kwargs: dict[str, Any] = {}

    region = _config_value(config, "api_region", "apiRegion", "region", "cloud_region")
    api_key = _config_value(config, "api_key", "apiKey", "cloud_api_key")
    api_secret = _config_value(config, "api_secret", "apiSecret", "cloud_api_secret")
    api_device_id = _config_value(
        config, "api_device_id", "apiDeviceID", "device_id", "id"
    )
    new_sign_algorithm = _config_value(
        config, "new_sign_algorithm", "newSignAlgorithm", "new_sign"
    )

    if region is not None:
        kwargs["apiRegion"] = region
    if api_key is not None:
        kwargs["apiKey"] = api_key
    if api_secret is not None:
        kwargs["apiSecret"] = api_secret
    if api_device_id is not None:
        kwargs["apiDeviceID"] = api_device_id
    if new_sign_algorithm is not None:
        kwargs["new_sign_algorithm"] = new_sign_algorithm

    cloud = tinytuya.Cloud(**kwargs) if kwargs else tinytuya.Cloud()
    device_id = _cloud_device_id(config)
    if not device_id:
        raise DeviceCommunicationError("Cloud device ID is missing from the configuration")
    return CloudDeviceAdapter(cloud, device_id)


def _status_list_to_dps(status_list: Any) -> dict[str, Any]:
    if not isinstance(status_list, list):
        return {}

    dps: dict[str, Any] = {}
    for item in status_list:
        if not isinstance(item, dict):
            continue
        code = item.get("code")
        if code is None:
            continue
        dps[str(code)] = item.get("value")
    return dps


def get_dps_data(status: Any) -> dict[str, Any]:
    if not isinstance(status, dict):
        return {}

    dps_data = status.get("dps") or status.get("data", {}).get("dps") or {}
    if isinstance(dps_data, dict):
        return dps_data

    result = status.get("result")
    if isinstance(result, dict):
        dps_data = result.get("dps") or result.get("data", {}).get("dps") or {}
        if isinstance(dps_data, dict):
            return dps_data
        status_data = result.get("status")
        dps_data = _status_list_to_dps(status_data)
        if dps_data:
            return dps_data

    if isinstance(result, list):
        return _status_list_to_dps(result)

    return {}


def current_relay_state(device, dps: int) -> tuple[bool | None, dict[str, Any]]:
    try:
        status = device.getstatus()
    except Exception as exc:
        raise DeviceCommunicationError(f"Failed to read device status: {exc}") from exc

    if not isinstance(status, dict):
        raise DeviceCommunicationError("TinyTuya Cloud returned a non-JSON status response")
    if status.get("success") is False or "Err" in status:
        raise DeviceCommunicationError(f"TinyTuya Cloud status error: {status}")

    value = get_dps_data(status).get(str(dps))
    return value if isinstance(value, bool) else None, status


def current_relay_state_for_config(
    config: TuyaDeviceConfig,
    dps: int,
    timeout: float,
) -> tuple[bool | None, dict[str, Any]]:
    return current_relay_state(build_cloud_client(config), dps)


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


def _cloud_command_code(dps: int) -> str:
    return f"switch_{dps}"


def write_state(
    config: TuyaDeviceConfig,
    requested_state: bool | str,
    dps: int,
    timeout: float,
) -> dict[str, Any]:
    cloud = build_cloud_client(config)
    before, before_status = current_relay_state(cloud, dps)

    if requested_state == "toggle":
        if before is None:
            raise DeviceCommunicationError(
                f"Cannot toggle because DPS {dps} is not a readable boolean"
            )
        target = not before
    else:
        target = requested_state

    commands = {
        "commands": [
            {"code": _cloud_command_code(dps), "value": target},
        ]
    }

    try:
        write_result = cloud.sendcommand(commands)
    except Exception as exc:
        raise DeviceCommunicationError(f"Failed to write device state: {exc}") from exc

    if isinstance(write_result, dict) and (
        write_result.get("success") is False or "Err" in write_result
    ):
        raise DeviceCommunicationError(f"TinyTuya Cloud write error: {write_result}")

    after, after_status = current_relay_state(cloud, dps)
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
