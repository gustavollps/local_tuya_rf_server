import argparse
import json
import sys

import tinytuya

from devices import DEVICES, TuyaDeviceConfig, find_device


def parse_state(value: str) -> str:
    normalized = value.lower()
    if normalized in ("on", "true", "1", "off", "false", "0", "toggle"):
        return normalized
    raise argparse.ArgumentTypeError("state must be on, off, or toggle")


def state_to_bool(value: str) -> bool:
    return value in ("on", "true", "1")


def build_device(config: TuyaDeviceConfig, timeout: float, debug: bool):
    if debug:
        tinytuya.set_debug(True)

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


def current_relay_state(device, dps: int):
    result = device.status()
    if not isinstance(result, dict):
        return None, result

    dps_data = result.get("dps") or result.get("data", {}).get("dps") or {}
    value = dps_data.get(str(dps))
    if isinstance(value, bool):
        return value, result
    return None, result


def print_devices():
    print(f"{'Key':<28} | {'Name':<25} | {'ID':<25} | {'IP':<15} | DPS")
    print("-" * 109)
    for device in DEVICES:
        print(
            f"{device.key_name:<28} | "
            f"{device.name:<25} | "
            f"{device.id:<25} | "
            f"{device.ip:<15} | "
            f"{device.relay_dps}"
        )


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Test local Tuya relay writes with TinyTuya."
    )
    parser.add_argument(
        "device",
        nargs="?",
        help="Device key name, device ID, or exact device name from devices.py.",
    )
    parser.add_argument(
        "state",
        nargs="?",
        type=parse_state,
        help="Target state: on, off, or toggle.",
    )
    parser.add_argument("--dps", type=int, help="Override relay DPS index.")
    parser.add_argument("--timeout", type=float, default=5.0)
    parser.add_argument("--debug", action="store_true", help="Enable TinyTuya debug logging.")
    parser.add_argument("--list", action="store_true", help="List configured local devices.")
    parser.add_argument(
        "--status-only",
        action="store_true",
        help="Read status without writing a new relay state.",
    )
    args = parser.parse_args()

    if args.list:
        print_devices()
        return 0

    if not args.device:
        parser.error("device is required unless --list is used")

    config = find_device(args.device)
    if not config:
        print(f"Unknown device: {args.device}", file=sys.stderr)
        print_devices()
        return 2

    dps = args.dps if args.dps is not None else config.relay_dps
    device = build_device(config, args.timeout, args.debug)

    print(f"Device: {config.name} ({config.id})")
    print(f"Address: {config.ip}:{config.port}  Version: {config.version}  DPS: {dps}")

    before, status = current_relay_state(device, dps)
    print("Status response:")
    print(json.dumps(status, indent=2, default=str))

    if args.status_only:
        return 0 if before is not None else 1

    if args.state is None:
        parser.error("state is required unless --status-only is used")

    if args.state == "toggle":
        if before is None:
            print("Cannot toggle because current relay state was not readable.", file=sys.stderr)
            return 1
        target = not before
    else:
        target = state_to_bool(args.state)

    print(f"Writing relay DPS {dps} -> {target}")
    write_result = device.set_status(target, switch=dps)
    print("Write response:")
    print(json.dumps(write_result, indent=2, default=str))

    after, after_status = current_relay_state(device, dps)
    print("Status after write:")
    print(json.dumps(after_status, indent=2, default=str))

    return 0 if after == target else 1


if __name__ == "__main__":
    raise SystemExit(main())
