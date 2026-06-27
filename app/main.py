import argparse
import sys
from pathlib import Path

import tinytuya

from app.config import (
    DEFAULT_COMMAND_HISTORY_FILE,
    DEFAULT_HEALTH_LOGGING,
    DEFAULT_HOST,
    DEFAULT_POLL_DEVICE_KEYS,
    DEFAULT_POLL_INTERVAL,
    DEFAULT_POLL_TIMEOUT,
    DEFAULT_PORT,
    DEFAULT_RAW_RF_RETRIES,
    DEFAULT_RAW_RF_TIMEOUT,
    DEFAULT_STATE_HISTORY_FILE,
    DEFAULT_TIMEOUT,
    DEFAULT_TUYA_WORKERS,
    DEFAULT_WRITE_RETRIES,
    DEFAULT_WRITE_TIMEOUT,
    ServerConfig,
)
from app.device_registry import parse_device_keys
from app.errors import BadRequestError
from app.http_server import TuyaHTTPServer


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Serve local HTTP endpoints for configured TinyTuya plug devices."
    )
    parser.add_argument("--host", default=DEFAULT_HOST)
    parser.add_argument("--port", type=int, default=DEFAULT_PORT)
    parser.add_argument("--timeout", type=float, default=DEFAULT_TIMEOUT)
    parser.add_argument("--poll-interval", type=float, default=DEFAULT_POLL_INTERVAL)
    parser.add_argument("--poll-timeout", type=float, default=DEFAULT_POLL_TIMEOUT)
    parser.add_argument(
        "--poll-devices",
        default=",".join(DEFAULT_POLL_DEVICE_KEYS),
        help="Comma-separated device keys to poll in the background.",
    )
    parser.add_argument(
        "--disable-state-poller",
        action="store_true",
        help="Disable background state polling and cached toggles.",
    )
    parser.add_argument("--write-timeout", type=float, default=DEFAULT_WRITE_TIMEOUT)
    parser.add_argument("--write-retries", type=int, default=DEFAULT_WRITE_RETRIES)
    parser.add_argument("--tuya-workers", type=int, default=DEFAULT_TUYA_WORKERS)
    parser.add_argument("--raw-rf-timeout", type=float, default=DEFAULT_RAW_RF_TIMEOUT)
    parser.add_argument("--raw-rf-retries", type=int, default=DEFAULT_RAW_RF_RETRIES)
    parser.add_argument(
        "--state-history-file",
        default=DEFAULT_STATE_HISTORY_FILE,
        help="Text file used by /state_history.",
    )
    parser.add_argument(
        "--command-history-file",
        default=DEFAULT_COMMAND_HISTORY_FILE,
        help="Text file used by /command_history.",
    )
    parser.add_argument("--debug", action="store_true", help="Enable TinyTuya debug logging.")
    parser.add_argument("--quiet", action="store_true", help="Disable request logs.")
    parser.add_argument(
        "--log-health",
        action="store_true",
        default=DEFAULT_HEALTH_LOGGING,
        help="Include /health keep-awake requests in the server logs.",
    )
    parser.add_argument(
        "--tracebacks",
        action="store_true",
        help="Print unexpected exception tracebacks to stderr.",
    )
    return parser


def validate_args(parser: argparse.ArgumentParser, args: argparse.Namespace) -> None:
    if args.poll_interval <= 0:
        parser.error("--poll-interval must be greater than zero")
    if args.poll_timeout <= 0:
        parser.error("--poll-timeout must be greater than zero")
    if args.write_timeout <= 0:
        parser.error("--write-timeout must be greater than zero")
    if args.write_retries <= 0:
        parser.error("--write-retries must be greater than zero")
    if args.raw_rf_timeout <= 0:
        parser.error("--raw-rf-timeout must be greater than zero")
    if args.raw_rf_retries <= 0:
        parser.error("--raw-rf-retries must be greater than zero")
    if args.tuya_workers <= 0:
        parser.error("--tuya-workers must be greater than zero")


def config_from_args(args: argparse.Namespace) -> ServerConfig:
    return ServerConfig(
        host=args.host,
        port=args.port,
        tuya_timeout=args.timeout,
        quiet=args.quiet,
        show_tracebacks=args.tracebacks,
        log_health_checks=args.log_health,
        poll_interval=args.poll_interval,
        poll_timeout=args.poll_timeout,
        write_timeout=args.write_timeout,
        write_retries=args.write_retries,
        enable_state_poller=not args.disable_state_poller,
        tuya_workers=args.tuya_workers,
        raw_rf_timeout=args.raw_rf_timeout,
        raw_rf_retries=args.raw_rf_retries,
        state_history_file=Path(args.state_history_file),
        command_history_file=Path(args.command_history_file),
    )


def main() -> int:
    parser = build_parser()
    args = parser.parse_args()
    validate_args(parser, args)

    if args.debug:
        tinytuya.set_debug(True)

    try:
        poll_devices = parse_device_keys(args.poll_devices)
    except BadRequestError as exc:
        parser.error(str(exc))

    config = config_from_args(args)
    server = TuyaHTTPServer(config, poll_devices)

    print(f"Serving Tuya HTTP API on http://{args.host}:{args.port}", file=sys.stderr)
    print("GET  /health", file=sys.stderr)
    print("GET  /devices", file=sys.stderr)
    print("GET  /state_history", file=sys.stderr)
    print("GET  /command_history", file=sys.stderr)
    print("POST /raw_rf  {\"code\":123456} or {\"codes\":[123456,789012]}", file=sys.stderr)
    print("GET  /devices/{key-or-id-or-name}/state", file=sys.stderr)
    print("POST /devices/{key-or-id-or-name}/state  {\"state\":\"on|off|toggle\"}", file=sys.stderr)
    if server.state_poller is not None:
        print(
            "Polling state cache every "
            f"{args.poll_interval:g}s for: {', '.join(device.key_name for device in poll_devices)}",
            file=sys.stderr,
        )

    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nShutting down.", file=sys.stderr)
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
