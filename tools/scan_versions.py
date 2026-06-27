import argparse
import json

import tinytuya
from tinytuya import scanner as tinytuya_scanner

from app.devices import DEVICES


DEFAULT_BASE = "192.168.0"
DEFAULT_SUFFIXES = [41, 166, 183, 38, 81, 31, 188, 97, 13, 60, 227]


def configured_devices():
    return [
        {
            "id": device.id,
            "name": device.name,
            "key": device.local_key,
            "ip": device.ip,
            "version": device.version,
            "mac": "",
        }
        for device in DEVICES
    ]


def parse_targets(values, base):
    if not values:
        values = [str(suffix) for suffix in DEFAULT_SUFFIXES]

    targets = []
    for value in values:
        value = value.strip()
        if not value:
            continue
        if "." in value:
            targets.append(value)
        else:
            targets.append(f"{base}.{int(value)}")
    return targets


def scan_versions(targets, timeout, poll, debug):
    if debug:
        tinytuya.set_debug(True)

    return tinytuya_scanner.devices(
        verbose=False,
        color=False,
        poll=poll,
        byID=False,
        scantime=0,
        discover=False,
        forcescan=targets,
        tuyadevices=configured_devices(),
        maxdevices=len(targets),
    )


def print_table(targets, found):
    print(f"{'IP':<15} | {'Found':<5} | {'Version':<7} | {'Device ID':<25} | {'Name':<25} | Origin")
    print("-" * 101)

    for ip in targets:
        item = found.get(ip, {})
        device_id = item.get("gwId") or item.get("id") or ""
        version = item.get("version") or ""
        name = item.get("name") or ""
        origin = item.get("origin") or ""
        print(
            f"{ip:<15} | "
            f"{'yes' if item else 'no':<5} | "
            f"{str(version):<7} | "
            f"{device_id:<25} | "
            f"{name:<25} | "
            f"{origin}"
        )


def main():
    parser = argparse.ArgumentParser(
        description="Force-scan specific LAN IPs for Tuya protocol versions."
    )
    parser.add_argument(
        "ips",
        nargs="*",
        help="IP suffixes under --base, or full IP addresses. Defaults to the known router list.",
    )
    parser.add_argument("--base", default=DEFAULT_BASE, help="Base subnet for suffix-only targets.")
    parser.add_argument("--timeout", type=float, default=5.0, help="Reserved for future direct probes.")
    parser.add_argument("--poll", action="store_true", help="Poll devices after version discovery.")
    parser.add_argument("--debug", action="store_true", help="Enable TinyTuya debug logs.")
    parser.add_argument("--json", action="store_true", help="Print raw scanner result as JSON.")
    args = parser.parse_args()

    targets = parse_targets(args.ips, args.base)
    found = scan_versions(targets, args.timeout, args.poll, args.debug)

    if args.json:
        print(json.dumps(found, indent=2, default=str))
    else:
        print_table(targets, found)


if __name__ == "__main__":
    main()
