from typing import Any

from app.devices import (
    DEVICES,
    DEVICES_BY_ID,
    DEVICES_BY_KEY,
    DEVICES_BY_NAME,
    RF_BINDINGS_BY_CODE,
    RfDeviceBinding,
    TuyaDeviceConfig,
)
from app.errors import BadRequestError, DeviceNotFoundError


def find_device(value: str) -> TuyaDeviceConfig | None:
    normalized = value.strip()
    return (
        DEVICES_BY_KEY.get(normalized)
        or DEVICES_BY_ID.get(normalized)
        or DEVICES_BY_NAME.get(normalized.lower())
    )


def find_rf_binding(rf_code: int) -> RfDeviceBinding | None:
    return RF_BINDINGS_BY_CODE.get(rf_code)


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
