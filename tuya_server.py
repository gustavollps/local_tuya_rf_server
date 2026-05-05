import argparse
import json
import sys
import traceback
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from urllib.parse import parse_qs, unquote, urlparse

import tinytuya

from devices import DEVICES, TuyaDeviceConfig, find_device

DEFAULT_HOST = "0.0.0.0"
DEFAULT_PORT = 8080
DEFAULT_TIMEOUT = 5.0


class TuyaServerError(Exception):
    status = HTTPStatus.BAD_REQUEST


class DeviceNotFoundError(TuyaServerError):
    status = HTTPStatus.NOT_FOUND


class BadRequestError(TuyaServerError):
    status = HTTPStatus.BAD_REQUEST


class DeviceCommunicationError(TuyaServerError):
    status = HTTPStatus.BAD_GATEWAY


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


def read_state(config: TuyaDeviceConfig, dps: int, timeout: float) -> dict[str, Any]:
    device = build_device(config, timeout)
    state, status = current_relay_state(device, dps)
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
            self.write_json(response, status)
        except TuyaServerError as exc:
            self.write_error(exc.status, str(exc))
        except Exception as exc:
            if self.server.show_tracebacks:
                traceback.print_exc()
            self.write_error(HTTPStatus.INTERNAL_SERVER_ERROR, str(exc))

    def route(self, method: str) -> tuple[dict[str, Any], HTTPStatus]:
        parsed = urlparse(self.path)
        parts = [unquote(part) for part in parsed.path.split("/") if part]
        query = parse_qs(parsed.query)

        if method == "GET" and parts in ([], ["health"]):
            return {"ok": True}, HTTPStatus.OK

        if method == "GET" and parts == ["devices"]:
            return {"devices": [public_device(device) for device in DEVICES]}, HTTPStatus.OK

        if len(parts) < 2 or parts[0] != "devices":
            raise DeviceNotFoundError("Endpoint not found")

        config = get_device_or_raise(parts[1])

        if method == "GET" and len(parts) == 2:
            return {"device": public_device(config)}, HTTPStatus.OK

        if method == "GET" and len(parts) == 3 and parts[2] in ("state", "status"):
            body = self.read_json_body(optional=True)
            dps = parse_dps(body.get("dps", first_query_value(query, "dps")), config.relay_dps)
            return read_state(config, dps, self.server.tuya_timeout), HTTPStatus.OK

        if method == "POST" and len(parts) == 3 and parts[2] in ("state", "status"):
            body = self.read_json_body(optional=False)
            requested_state = parse_bool_state(body.get("state", body.get("on")))
            dps = parse_dps(body.get("dps"), config.relay_dps)
            return write_state(config, requested_state, dps, self.server.tuya_timeout), HTTPStatus.OK

        if method == "POST" and len(parts) == 3 and parts[2] in ("on", "off", "toggle"):
            body = self.read_json_body(optional=True)
            dps = parse_dps(body.get("dps"), config.relay_dps)
            requested_state = parse_bool_state(parts[2])
            return write_state(config, requested_state, dps, self.server.tuya_timeout), HTTPStatus.OK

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

    def write_error(self, status: HTTPStatus, message: str):
        self.write_json({"ok": False, "error": message}, status)

    def send_cors_headers(self):
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")

    def log_message(self, format: str, *args):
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
    ):
        super().__init__(server_address, handler_class)
        self.tuya_timeout = tuya_timeout
        self.quiet = quiet
        self.show_tracebacks = show_tracebacks


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Serve local HTTP endpoints for configured TinyTuya plug devices."
    )
    parser.add_argument("--host", default=DEFAULT_HOST)
    parser.add_argument("--port", type=int, default=DEFAULT_PORT)
    parser.add_argument("--timeout", type=float, default=DEFAULT_TIMEOUT)
    parser.add_argument("--debug", action="store_true", help="Enable TinyTuya debug logging.")
    parser.add_argument("--quiet", action="store_true", help="Disable request logs.")
    parser.add_argument(
        "--tracebacks",
        action="store_true",
        help="Print unexpected exception tracebacks to stderr.",
    )
    args = parser.parse_args()

    if args.debug:
        tinytuya.set_debug(True)

    server = TuyaHTTPServer(
        (args.host, args.port),
        TuyaRequestHandler,
        tuya_timeout=args.timeout,
        quiet=args.quiet,
        show_tracebacks=args.tracebacks,
    )

    print(f"Serving Tuya HTTP API on http://{args.host}:{args.port}", file=sys.stderr)
    print("GET  /devices", file=sys.stderr)
    print("GET  /devices/{key-or-id-or-name}/state", file=sys.stderr)
    print("POST /devices/{key-or-id-or-name}/state  {\"state\":\"on|off|toggle\"}", file=sys.stderr)

    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nShutting down.", file=sys.stderr)
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
