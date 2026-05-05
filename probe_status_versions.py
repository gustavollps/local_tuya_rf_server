import argparse
import concurrent.futures
import json
import socket
from dataclasses import dataclass

import tinytuya
from tinytuya import scanner as tinytuya_scanner

from scanner import API_KEY, API_SECRET, DEVICE_ID, REGION


DEFAULT_BASE = "192.168.0"
DEFAULT_SUFFIXES = [41, 166, 183, 38, 81, 31, 188, 97, 13, 60, 227]
VERSIONS = [3.3, 3.4, 3.5]


@dataclass(frozen=True)
class ProbeTarget:
    ip: str
    name: str
    device_id: str
    local_key: str
    version: float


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


def load_cloud_devices():
    cloud = tinytuya.Cloud(
        apiRegion=REGION,
        apiKey=API_KEY,
        apiSecret=API_SECRET,
        devId=DEVICE_ID,
    )
    devices = cloud.getdevices()
    return [
        {
            "name": device.get("name", ""),
            "id": device.get("id", ""),
            "key": device.get("key", ""),
        }
        for device in devices
        if device.get("id") and device.get("key")
    ]


def discover_known_devices(timeout, devices):
    scan_devices = [
        {
            "id": device["id"],
            "name": device["name"],
            "key": device["key"],
            "mac": "",
        }
        for device in devices
    ]
    return tinytuya_scanner.devices(
        verbose=False,
        color=False,
        poll=False,
        byID=False,
        scantime=timeout,
        tuyadevices=scan_devices,
    )


def tcp_open(ip, port, timeout):
    try:
        with socket.create_connection((ip, port), timeout=timeout):
            return True
    except OSError:
        return False


def probe_status(target, timeout, debug):
    if debug:
        tinytuya.set_debug(True)

    device = tinytuya.Device(
        target.device_id,
        address=target.ip,
        local_key=target.local_key,
        version=target.version,
        connection_timeout=timeout,
    )
    device.set_version(target.version)
    device.set_socketTimeout(timeout)
    device.set_retry(False)

    try:
        status = device.status()
    except Exception as exc:
        return {
            "ip": target.ip,
            "name": target.name,
            "id": target.device_id,
            "version": target.version,
            "ok": False,
            "error": repr(exc),
        }

    ok = (
        isinstance(status, dict)
        and "Err" not in status
        and (
            isinstance(status.get("dps"), dict)
            or isinstance(status.get("data", {}).get("dps"), dict)
        )
    )

    return {
        "ip": target.ip,
        "name": target.name,
        "id": target.device_id,
        "key": target.local_key,
        "version": target.version,
        "ok": ok,
        "status": status if ok else None,
        "error": None if ok else status,
    }


def make_probe_targets(ips, devices):
    for ip in ips:
        for cloud_device in devices:
            for version in VERSIONS:
                yield ProbeTarget(
                    ip=ip,
                    name=cloud_device["name"],
                    device_id=cloud_device["id"],
                    local_key=cloud_device["key"],
                    version=version,
                )


def print_matches(ips, port, port_results, matches):
    by_ip = {ip: [] for ip in ips}
    for match in matches:
        by_ip[match["ip"]].append(match)

    print(f"{'IP':<15} | {'TCP':<4} | {'Version':<7} | {'Name':<25} | {'Device ID':<25} | Local Key")
    print("-" * 123)
    for ip in ips:
        rows = by_ip[ip]
        if not rows:
            print(f"{ip:<15} | {str(port_results[ip]):<4} | {'':<7} | {'NO MATCH':<25} | {'':<25} |")
            continue

        for row in rows:
            print(
                f"{ip:<15} | "
                f"{str(port_results[ip]):<4} | "
                f"{row['version']:<7} | "
                f"{row['name']:<25} | "
                f"{row['id']:<25} | "
                f"{row['key']}"
            )


def main():
    parser = argparse.ArgumentParser(
        description="Try Tuya status reads across known local keys and versions 3.3/3.4/3.5."
    )
    parser.add_argument("ips", nargs="*", help="IP suffixes or full IPs to probe.")
    parser.add_argument("--base", default=DEFAULT_BASE)
    parser.add_argument("--port", type=int, default=6668)
    parser.add_argument("--timeout", type=float, default=1.5)
    parser.add_argument("--scan-time", type=int, default=8)
    parser.add_argument("--workers", type=int, default=24)
    parser.add_argument("--brute-unknown", action="store_true")
    parser.add_argument(
        "--include-discovered-keys",
        action="store_true",
        help="Also brute-force cloud devices already matched by UDP discovery.",
    )
    parser.add_argument(
        "--probe-closed-tcp",
        action="store_true",
        help="Try status probes even when TCP 6668 pre-check fails.",
    )
    parser.add_argument("--debug", action="store_true")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()

    ips = parse_targets(args.ips, args.base)
    devices = load_cloud_devices()

    print(f"Loaded {len(devices)} cloud device IDs/local keys.")
    print(f"Running UDP discovery for {args.scan_time}s...")
    discovered = discover_known_devices(args.scan_time, devices)
    discovered_ids = {
        item.get("gwId") or item.get("id")
        for item in discovered.values()
        if item.get("gwId") or item.get("id")
    }

    matches = []
    matched_ips = set()
    cloud_by_id = {device["id"]: device for device in devices}

    for ip, item in discovered.items():
        if ip not in ips:
            continue
        device_id = item.get("gwId") or item.get("id")
        cloud_device = cloud_by_id.get(device_id, {})
        key = item.get("key") or cloud_device.get("key", "")
        match = {
            "ip": ip,
            "name": item.get("name") or cloud_device.get("name", ""),
            "id": device_id or "",
            "key": key,
            "version": float(item.get("version") or 0),
            "ok": True,
            "status": None,
            "source": "scanner",
        }
        matches.append(match)
        matched_ips.add(ip)

    print(f"Checking TCP {args.port} on {len(ips)} IPs...")
    port_results = {
        ip: tcp_open(ip, args.port, args.timeout)
        for ip in ips
    }
    open_ips = [ip for ip, is_open in port_results.items() if is_open]
    print(f"TCP open: {len(open_ips)} / {len(ips)}")

    probe_ips = [ip for ip in ips if args.brute_unknown or ip not in matched_ips]
    if not args.probe_closed_tcp:
        probe_ips = [ip for ip in probe_ips if port_results[ip]]
    brute_devices = devices
    if not args.include_discovered_keys:
        brute_devices = [
            device for device in devices
            if device["id"] not in discovered_ids
        ]
    print(f"Brute-force key candidates: {len(brute_devices)} / {len(devices)}")

    probe_targets = list(make_probe_targets(probe_ips, brute_devices))
    if probe_targets:
        print(f"Trying {len(probe_targets)} status probes...")
        with concurrent.futures.ThreadPoolExecutor(max_workers=args.workers) as executor:
            futures = [
                executor.submit(probe_status, target, args.timeout, args.debug)
                for target in probe_targets
            ]
            for future in concurrent.futures.as_completed(futures):
                result = future.result()
                if result["ok"]:
                    result["source"] = "status"
                    matches.append(result)
    else:
        print("No status brute-force probes needed.")

    matches.sort(key=lambda row: (ips.index(row["ip"]), row["name"], row["version"]))

    if args.json:
        print(json.dumps({"ports": port_results, "matches": matches}, indent=2, default=str))
    else:
        print_matches(ips, args.port, port_results, matches)


if __name__ == "__main__":
    main()
