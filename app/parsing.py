from typing import Any

from app.errors import BadRequestError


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


def parse_rf_code(value: Any) -> int:
    try:
        rf_code = int(value)
    except (TypeError, ValueError) as exc:
        raise BadRequestError("code must be an integer") from exc
    if rf_code <= 0:
        raise BadRequestError("code must be greater than zero")
    return rf_code


def parse_rf_codes(body: dict[str, Any]) -> list[int]:
    if "codes" in body:
        values = body["codes"]
        if not isinstance(values, list):
            raise BadRequestError("codes must be a list of integers")
        if not values:
            raise BadRequestError("codes must not be empty")
        return [parse_rf_code(value) for value in values]

    return [parse_rf_code(body.get("code", body.get("rf_code")))]


def first_query_value(query: dict[str, list[str]], key: str) -> str | None:
    values = query.get(key)
    if not values:
        return None
    return values[0]
