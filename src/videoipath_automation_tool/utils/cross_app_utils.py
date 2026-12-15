import logging
import re
import urllib.parse
import uuid
from typing import Any

from typing_extensions import deprecated

from videoipath_automation_tool.validators.device_id import validate_device_id
from videoipath_automation_tool.validators.virtual_device_id import validate_virtual_device_id


# --- Fallback Logger ---
def create_fallback_logger(name: str) -> logging.Logger:
    logger = logging.getLogger(name)
    logger.debug(f"No logger provided. Creating fallback logger: '{name}'.")
    return logger


# --- Generate UUID4 ---
def generate_uuid_4():
    return str(uuid.uuid4())


# --- Natural Sort Device ID list ---
def extract_natural_sort_key(s: str):
    return [int(text) if text.isdigit() else text.lower() for text in re.split(r"(\d+)", s)]


# --- Helpers shared by several apps (Inspect, Preferences/UAC) ---

# Conservative URI length ceiling (path only). Longer request paths (e.g. a full UI projection)
# are rejected with HTTP 414 behind the proxy, so callers must stay below it.
MAX_QUERY_LENGTH = 4000

# Characters that are meaningful in the REST v2 projection/query grammar and must survive encoding.
# Everything else (spaces, double quotes, ...) is percent-encoded.
_QUERY_SAFE_CHARACTERS = "/*,'=()"


def encode_req_path(path: str) -> str:
    """Percent-encode a REST v2 request path, preserving projection/query grammar characters."""
    return urllib.parse.quote(path, safe=_QUERY_SAFE_CHARACTERS)


def parse_videoipath_version(version: str) -> tuple[int, int] | None:
    """``(major, minor)`` of a VideoIPath version such as ``2025.4.9``; ``None`` if it cannot be parsed."""
    parts = version.split(".")
    if len(parts) < 2:
        return None
    try:
        return int(parts[0]), int(parts[1])
    except ValueError:
        return None


def field_diffs(baseline: dict[str, Any], current: dict[str, Any]) -> dict[str, tuple[object, object]]:
    """Top-level fields whose value differs, as ``field -> (baseline_value, current_value)``."""
    diffs: dict[str, tuple[object, object]] = {}
    for key in set(baseline) | set(current):
        before = baseline.get(key)
        after = current.get(key)
        if before != after:
            diffs[key] = (before, after)
    return diffs


def format_repr(obj: object, /, **fields: Any) -> str:
    """Concise ``ClassName(k=v, ...)`` repr. Callable values are evaluated defensively
    (skipped on error); None values are omitted. Never raises."""
    parts: list[str] = []
    for key, value in fields.items():
        if callable(value):
            try:
                value = value()
            except Exception:
                continue
        if value is None:
            continue
        parts.append(f"{key}={value!r}")
    return f"{type(obj).__name__}({', '.join(parts)})"


# --- Deprecated Functions for Device ID Validation ---
# --- Device ID string validation ---
@deprecated("Use 'validate_device_id' from 'videoipath_automation_tool.validators.device_id' instead.")
def _validate_device_id_string(device_id: str) -> bool:
    """Validate the device_id string."""
    try:
        validate_device_id(device_id)
        return True
    except ValueError:
        return False


@deprecated("Use 'validate_virtual_device_id' from 'videoipath_automation_tool.validators.virtual_device_id' instead.")
def _validate_virtual_device_id_string(device_id: str) -> bool:
    """Validate the virtual device_id string."""
    try:
        validate_virtual_device_id(device_id)
        return True
    except ValueError:
        return False


@deprecated(
    "This function is deprecated. Use 'validate_device_id' and 'validate_virtual_device_id' from "
    "'videoipath_automation_tool.validators' instead."
)
def validate_device_id_string(device_id: str, include_virtual: bool = False) -> bool:
    """Validate the device_id string. Optionally include virtual device_id strings."""
    if include_virtual:
        return _validate_device_id_string(device_id) or _validate_virtual_device_id_string(device_id)
    return _validate_device_id_string(device_id)
