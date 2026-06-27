import threading
from datetime import datetime
from pathlib import Path

from app.devices import TuyaDeviceConfig


def local_timestamp() -> str:
    return datetime.now().strftime("%Y-%m-%dT%H:%M:%S")


class SimpleLineHistory:
    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        self._lock = threading.Lock()

    def append_line(self, line: str) -> None:
        with self._lock:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with self.path.open("a", encoding="utf-8") as history_file:
                history_file.write(line + "\n")

    def read_text(self) -> str:
        if not self.path.exists():
            return ""
        with self._lock:
            return self.path.read_text(encoding="utf-8")


class StateHistory(SimpleLineHistory):
    def __init__(self, path: str | Path) -> None:
        super().__init__(path)
        self._last_states = self._load_last_states()

    def record(self, config: TuyaDeviceConfig, state: bool | None) -> None:
        if not isinstance(state, bool):
            return

        key = config.key_name
        with self._lock:
            if self._last_states.get(key) == state:
                return
            self._last_states[key] = state
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with self.path.open("a", encoding="utf-8") as history_file:
                history_file.write(f"{config.key_name}, {config.ip}, {state}, {local_timestamp()}\n")

    def _load_last_states(self) -> dict[str, bool]:
        if not self.path.exists():
            return {}

        last_states: dict[str, bool] = {}
        for line in self.path.read_text(encoding="utf-8").splitlines():
            parts = [part.strip() for part in line.split(",")]
            if len(parts) < 3:
                continue
            if parts[2] == "True":
                last_states[parts[0]] = True
            elif parts[2] == "False":
                last_states[parts[0]] = False
        return last_states


class CommandHistory(SimpleLineHistory):
    def record(self, command_code: int) -> None:
        self.append_line(f"{command_code}, {local_timestamp()}")
