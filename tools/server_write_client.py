import json
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen


SERVER_HOST = "192.168.0.151"
SERVER_PORT = 8080
DEVICE = "OFFICE_LIGHTS"
STATE = "toggle"  # "on", "off", or "toggle"
DPS = None  # Use None for the device default, or set an int like 1.
TIMEOUT_SECONDS = 10


def build_url() -> str:
    return f"http://{SERVER_HOST}:{SERVER_PORT}/devices/{DEVICE}/state"


def build_payload() -> bytes:
    payload = {"state": STATE}
    if DPS is not None:
        payload["dps"] = DPS
    return json.dumps(payload).encode("utf-8")


def main() -> int:
    request = Request(
        build_url(),
        data=build_payload(),
        headers={"Content-Type": "application/json"},
        method="POST",
    )

    try:
        with urlopen(request, timeout=TIMEOUT_SECONDS) as response:
            body = response.read().decode("utf-8")
            print(f"HTTP {response.status}")
            print(body)
            return 0 if 200 <= response.status < 300 else 1
    except HTTPError as exc:
        print(f"HTTP {exc.code}")
        print(exc.read().decode("utf-8", errors="replace"))
        return 1
    except URLError as exc:
        print(f"Request failed: {exc}")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
