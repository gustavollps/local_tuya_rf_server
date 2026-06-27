import time
import traceback
from http import HTTPStatus
from http.server import ThreadingHTTPServer

from app.config import ServerConfig
from app.devices import TuyaDeviceConfig
from app.errors import TuyaServerError
from app.history import CommandHistory, StateHistory
from app.operations import DeviceOperationRunner
from app.poller import DeviceStatePoller
from app.routes import TuyaRequestHandler
from app.services import TuyaService
from app.state_cache import DeviceStateCache


class TuyaHTTPServer(ThreadingHTTPServer):
    def __init__(
        self,
        config: ServerConfig,
        poll_devices: list[TuyaDeviceConfig],
        handler_class=TuyaRequestHandler,
    ):
        super().__init__((config.host, config.port), handler_class)
        self.config = config
        self.quiet = config.quiet
        self.show_tracebacks = config.show_tracebacks
        self.log_health_checks = config.log_health_checks
        self.started_at = time.monotonic()

        state_cache = DeviceStateCache()
        operation_runner = DeviceOperationRunner(config.tuya_workers)
        state_history = StateHistory(config.state_history_file)
        command_history = CommandHistory(config.command_history_file)
        state_poller = (
            DeviceStatePoller(
                devices=poll_devices,
                cache=state_cache,
                runner=operation_runner,
                interval=config.poll_interval,
                timeout=config.poll_timeout,
                quiet=config.quiet,
                state_history=state_history,
            )
            if config.enable_state_poller and poll_devices
            else None
        )
        self.operation_runner = operation_runner
        self.state_poller = state_poller
        self.service = TuyaService(
            tuya_timeout=config.tuya_timeout,
            write_timeout=config.write_timeout,
            write_retries=config.write_retries,
            raw_rf_timeout=config.raw_rf_timeout,
            raw_rf_retries=config.raw_rf_retries,
            quiet=config.quiet,
            show_tracebacks=config.show_tracebacks,
            state_cache=state_cache,
            operation_runner=operation_runner,
            state_history=state_history,
            command_history=command_history,
            state_poller=state_poller,
        )
        if self.state_poller is not None:
            self.state_poller.start()

    def write_exception(self, handler: TuyaRequestHandler, exc: Exception) -> None:
        if isinstance(exc, TuyaServerError):
            handler.write_error(exc.status, str(exc))
            return

        if self.show_tracebacks:
            traceback.print_exc()
        handler.write_error(HTTPStatus.INTERNAL_SERVER_ERROR, str(exc))

    def server_close(self):
        if self.state_poller is not None:
            self.state_poller.stop()
        self.operation_runner.shutdown()
        super().server_close()
