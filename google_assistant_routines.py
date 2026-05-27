from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


DEFAULT_API_ENDPOINT = "embeddedassistant.googleapis.com"
DEFAULT_LANGUAGE_CODE = "en-US"
DEFAULT_AUDIO_SAMPLE_RATE = 16000
DEFAULT_VOLUME_PERCENTAGE = 0


class GoogleAssistantError(Exception):
    """Base error for Google Assistant routine requests."""


class GoogleAssistantConfigurationError(GoogleAssistantError):
    """Raised when SDK dependencies or credentials are not configured."""


class GoogleAssistantRequestError(GoogleAssistantError):
    """Raised when the Assistant request fails."""


@dataclass(frozen=True)
class GoogleAssistantRoutineResult:
    query: str
    response_count: int
    event_types: list[str] = field(default_factory=list)
    speech_results: list[dict[str, Any]] = field(default_factory=list)
    display_text: str | None = None
    device_actions: list[dict[str, Any]] = field(default_factory=list)
    conversation_state: bytes | None = None

    @property
    def ok(self) -> bool:
        return self.response_count > 0

    def as_dict(self) -> dict[str, Any]:
        return {
            "ok": self.ok,
            "query": self.query,
            "response_count": self.response_count,
            "event_types": self.event_types,
            "speech_results": self.speech_results,
            "display_text": self.display_text,
            "device_actions": self.device_actions,
            "has_conversation_state": bool(self.conversation_state),
        }


class GoogleAssistantRoutineClient:
    """Sends text commands to the Google Assistant SDK to trigger routines.

    The credential file should be the authorized user credentials generated for
    the Google Assistant SDK, not the OAuth client secret JSON.
    """

    def __init__(
        self,
        *,
        credentials_path: str,
        project_id: str,
        device_model_id: str,
        device_id: str,
        routine_phrases: dict[str, str] | None = None,
        language_code: str = DEFAULT_LANGUAGE_CODE,
        api_endpoint: str = DEFAULT_API_ENDPOINT,
        grpc_deadline_seconds: float = 30.0,
        volume_percentage: int = DEFAULT_VOLUME_PERCENTAGE,
        audio_sample_rate: int = DEFAULT_AUDIO_SAMPLE_RATE,
    ) -> None:
        self.credentials_path = credentials_path
        self.project_id = project_id
        self.device_model_id = device_model_id
        self.device_id = device_id
        self.routine_phrases = routine_phrases or {}
        self.language_code = language_code
        self.api_endpoint = api_endpoint
        self.grpc_deadline_seconds = grpc_deadline_seconds
        self.volume_percentage = volume_percentage
        self.audio_sample_rate = audio_sample_rate
        self._conversation_state: bytes | None = None

    def trigger_routine(self, routine: str) -> GoogleAssistantRoutineResult:
        query = self.routine_phrases.get(routine, routine)
        return self.send_query(query)

    def send_query(self, query: str) -> GoogleAssistantRoutineResult:
        normalized_query = query.strip()
        if not normalized_query:
            raise GoogleAssistantConfigurationError("Google Assistant query cannot be empty")

        sdk = self._import_sdk()
        credentials = self._load_credentials(sdk)
        config = self._build_assist_config(sdk, normalized_query)
        request = sdk["embedded_assistant_pb2"].AssistRequest(config=config)

        try:
            channel = sdk["auth_transport_grpc"].secure_authorized_channel(
                credentials,
                sdk["auth_request"].Request(),
                self.api_endpoint,
            )
            assistant = sdk["embedded_assistant_pb2_grpc"].EmbeddedAssistantStub(channel)
            responses = assistant.Assist(
                iter([request]),
                timeout=self.grpc_deadline_seconds,
            )
            return self._collect_responses(sdk, normalized_query, responses)
        except Exception as exc:
            raise GoogleAssistantRequestError(f"Google Assistant request failed: {exc}") from exc

    def _build_assist_config(self, sdk: dict[str, Any], query: str):
        pb2 = sdk["embedded_assistant_pb2"]
        return pb2.AssistConfig(
            audio_out_config=pb2.AudioOutConfig(
                encoding=pb2.AudioOutConfig.LINEAR16,
                sample_rate_hertz=self.audio_sample_rate,
                volume_percentage=self.volume_percentage,
            ),
            dialog_state_in=pb2.DialogStateIn(
                language_code=self.language_code,
                conversation_state=self._conversation_state or b"",
            ),
            device_config=pb2.DeviceConfig(
                device_id=self.device_id,
                device_model_id=self.device_model_id,
            ),
            text_query=query,
        )

    def _collect_responses(
        self,
        sdk: dict[str, Any],
        query: str,
        responses,
    ) -> GoogleAssistantRoutineResult:
        pb2 = sdk["embedded_assistant_pb2"]
        json_format = sdk["json_format"]
        response_count = 0
        event_types: list[str] = []
        speech_results: list[dict[str, Any]] = []
        device_actions: list[dict[str, Any]] = []
        display_text: str | None = None
        conversation_state: bytes | None = None

        for response in responses:
            response_count += 1

            if response.event_type:
                event_types.append(pb2.AssistResponse.EventType.Name(response.event_type))

            for speech_result in response.speech_results:
                speech_results.append(json_format.MessageToDict(speech_result))

            if response.dialog_state_out.supplemental_display_text:
                display_text = response.dialog_state_out.supplemental_display_text

            if response.dialog_state_out.conversation_state:
                conversation_state = response.dialog_state_out.conversation_state

            if response.device_action.device_request_json:
                device_actions.append(
                    {
                        "device_request_json": response.device_action.device_request_json,
                    }
                )

        self._conversation_state = conversation_state
        return GoogleAssistantRoutineResult(
            query=query,
            response_count=response_count,
            event_types=event_types,
            speech_results=speech_results,
            display_text=display_text,
            device_actions=device_actions,
            conversation_state=conversation_state,
        )

    def _load_credentials(self, sdk: dict[str, Any]):
        try:
            credentials = sdk["credentials"].Credentials.from_authorized_user_file(
                self.credentials_path
            )
            credentials.refresh(sdk["auth_request"].Request())
            return credentials
        except Exception as exc:
            raise GoogleAssistantConfigurationError(
                f"Failed to load Google Assistant credentials from {self.credentials_path}: {exc}"
            ) from exc

    @staticmethod
    def _import_sdk() -> dict[str, Any]:
        try:
            import google.auth.transport.grpc as auth_transport_grpc
            import google.auth.transport.requests as auth_request
            from google.assistant.embedded.v1alpha2 import embedded_assistant_pb2
            from google.assistant.embedded.v1alpha2 import embedded_assistant_pb2_grpc
            from google.oauth2 import credentials
            from google.protobuf import json_format
        except ImportError as exc:
            raise GoogleAssistantConfigurationError(
                "Google Assistant SDK dependencies are missing. Install the SDK packages "
                "before enabling routine triggers."
            ) from exc

        return {
            "auth_transport_grpc": auth_transport_grpc,
            "auth_request": auth_request,
            "embedded_assistant_pb2": embedded_assistant_pb2,
            "embedded_assistant_pb2_grpc": embedded_assistant_pb2_grpc,
            "credentials": credentials,
            "json_format": json_format,
        }
