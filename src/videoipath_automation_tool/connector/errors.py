"""Typed errors raised by the VideoIPath API connector.

All errors derive from :class:`Exception` (as the untyped errors they replace did), so existing
``except Exception`` handlers keep working. The messages keep their previous wording.
"""

from __future__ import annotations

from typing import Any


class ApiError(Exception):
    """Base class for errors reported by the VideoIPath API connector."""


class ApiHttpError(ApiError):
    """The server answered with a non-success HTTP status before the body could be processed."""

    def __init__(
        self,
        *,
        method: str,
        url: str,
        status_code: int,
        reason: str,
        response_body: Any = None,
    ) -> None:
        self.method = method
        self.url = url
        self.status_code = status_code
        self.reason = reason
        self.response_body = response_body
        super().__init__(f"Error in API response for path {url}: {status_code}, {reason}")


class ApiResponseError(ApiError):
    """The HTTP transport succeeded, but the VideoIPath response header reports an error."""

    def __init__(self, path: str, code: str, messages: list[str] | None, details: Any = None) -> None:
        self.path = path
        self.code = code
        self.messages = list(messages or [])
        self.details = details
        super().__init__(f"Error in API response: {code}, {messages}")


__all__ = [
    "ApiError",
    "ApiHttpError",
    "ApiResponseError",
]
