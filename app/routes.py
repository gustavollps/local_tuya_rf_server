import json
import time
from dataclasses import dataclass
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, unquote, urlparse

from app.device_registry import get_device_or_raise, public_device
from app.devices import DEVICES
from app.errors import BadRequestError, DeviceNotFoundError
from app.parsing import first_query_value, parse_bool_state, parse_dps, parse_rf_codes

STATIC_DIR = Path(__file__).resolve().parent / "static"
CONTENT_TYPES = {
    ".css": "text/css; charset=utf-8",
    ".html": "text/html; charset=utf-8",
    ".js": "application/javascript; charset=utf-8",
}


@dataclass(frozen=True)
class StaticResponse:
    data: bytes
    content_type: str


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
            if isinstance(response, StaticResponse):
                self.write_bytes(response.data, status, response.content_type)
            elif isinstance(response, str):
                self.write_text(response, status)
            else:
                self.write_json(response, status)
        except Exception as exc:
            self.server.write_exception(self, exc)

    def route(self, method: str) -> tuple[dict[str, Any] | str | StaticResponse, HTTPStatus]:
        parsed = urlparse(self.path)
        parts = [unquote(part) for part in parsed.path.split("/") if part]
        query = parse_qs(parsed.query)
        print(f"got {method}")

        if method == "GET" and parts == []:
            return self.read_static_file("index.html"), HTTPStatus.OK

        if method == "GET" and parts[:1] == ["static"]:
            if len(parts) != 2:
                raise DeviceNotFoundError("Endpoint not found")
            return self.read_static_file(parts[1]), HTTPStatus.OK

        if method == "GET" and parts == ["health"]:
            return {
                "ok": True,
                "uptime_seconds": round(time.monotonic() - self.server.started_at, 3),
            }, HTTPStatus.OK

        if method == "GET" and parts == ["devices"]:
            return {"devices": [public_device(device) for device in DEVICES]}, HTTPStatus.OK

        if method == "GET" and parts == ["state_history"]:
            return self.server.service.read_state_history(), HTTPStatus.OK

        if method == "GET" and parts == ["command_history"]:
            return self.server.service.read_command_history(), HTTPStatus.OK

        if method == "POST" and parts == ["raw_rf"]:
            body = self.read_json_body(optional=False)
            print(f"got body {body}")
            rf_codes = parse_rf_codes(body)
            return self.server.service.handle_raw_rf(rf_codes, body), HTTPStatus.ACCEPTED

        if len(parts) < 2 or parts[0] != "devices":
            raise DeviceNotFoundError("Endpoint not found")

        config = get_device_or_raise(parts[1])

        if method == "GET" and len(parts) == 2:
            return {"device": public_device(config)}, HTTPStatus.OK

        if method == "GET" and len(parts) == 3 and parts[2] in ("state", "status"):
            body = self.read_json_body(optional=True)
            dps = parse_dps(body.get("dps", first_query_value(query, "dps")), config.relay_dps)
            return self.server.service.read_state(config, dps), HTTPStatus.OK

        if method == "POST" and len(parts) == 3 and parts[2] in ("state", "status"):
            body = self.read_json_body(optional=False)
            requested_state = parse_bool_state(body.get("state", body.get("on")))
            dps = parse_dps(body.get("dps"), config.relay_dps)
            return self.server.service.write_state(config, requested_state, dps), HTTPStatus.OK

        if method == "POST" and len(parts) == 3 and parts[2] in ("on", "off", "toggle"):
            body = self.read_json_body(optional=True)
            dps = parse_dps(body.get("dps"), config.relay_dps)
            requested_state = parse_bool_state(parts[2])
            return self.server.service.write_state(config, requested_state, dps), HTTPStatus.OK

        raise DeviceNotFoundError("Endpoint not found")

    def read_static_file(self, filename: str) -> StaticResponse:
        if "/" in filename or "\\" in filename or filename in ("", ".", ".."):
            raise DeviceNotFoundError("Endpoint not found")

        path = STATIC_DIR / filename
        try:
            resolved = path.resolve(strict=True)
        except FileNotFoundError as exc:
            raise DeviceNotFoundError("Endpoint not found") from exc

        if STATIC_DIR not in resolved.parents:
            raise DeviceNotFoundError("Endpoint not found")

        return StaticResponse(
            data=resolved.read_bytes(),
            content_type=CONTENT_TYPES.get(resolved.suffix, "application/octet-stream"),
        )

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
        self.write_bytes(data, status, "text/plain; charset=utf-8")

    def write_bytes(self, data: bytes, status: HTTPStatus, content_type: str):
        self.send_response(status)
        self.send_cors_headers()
        self.send_header("Content-Type", content_type)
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
