from dataclasses import dataclass
from pathlib import Path

DEFAULT_HOST = "0.0.0.0"
DEFAULT_PORT = 8080
DEFAULT_TIMEOUT = 5.0
DEFAULT_HEALTH_LOGGING = False
DEFAULT_POLL_INTERVAL = 20.0
DEFAULT_POLL_TIMEOUT = 3.0
DEFAULT_WRITE_TIMEOUT = 2.0
DEFAULT_WRITE_RETRIES = 3
DEFAULT_RAW_RF_TIMEOUT = 1.0
DEFAULT_RAW_RF_RETRIES = 3
DEFAULT_TUYA_WORKERS = 8
DEFAULT_STATE_HISTORY_FILE = "state_history.txt"
DEFAULT_COMMAND_HISTORY_FILE = "command_history.txt"
DEFAULT_POLL_DEVICE_KEYS = (
    "BUG_TRAP",
    "POOL_LIGHTS",
    "BEDROOM_LIGHTS",
    "PORCH_LIGHTS",
    "LIVING_ROOM_LIGHTS",
    "KITCHEN_LIGHTS",
)


@dataclass(frozen=True)
class ServerConfig:
    host: str
    port: int
    tuya_timeout: float
    quiet: bool
    show_tracebacks: bool
    log_health_checks: bool
    poll_interval: float
    poll_timeout: float
    write_timeout: float
    write_retries: int
    enable_state_poller: bool
    tuya_workers: int
    raw_rf_timeout: float
    raw_rf_retries: int
    state_history_file: Path
    command_history_file: Path
