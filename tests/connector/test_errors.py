"""Connector error behaviour: typed errors keep the previous messages and catch-all semantics."""

from __future__ import annotations

import logging
from types import SimpleNamespace
from typing import Any

import pytest
import requests

from videoipath_automation_tool.connector import vip_base_connector
from videoipath_automation_tool.connector.errors import ApiError, ApiHttpError, ApiResponseError
from videoipath_automation_tool.connector.vip_base_connector import VideoIPathBaseConnectorTimeouts
from videoipath_automation_tool.connector.vip_rest_connector import VideoIPathRestConnector


@pytest.fixture
def connector(monkeypatch: pytest.MonkeyPatch) -> VideoIPathRestConnector:
    monkeypatch.setattr(VideoIPathRestConnector, "_validate_and_initialize_connector", lambda self: None)
    return VideoIPathRestConnector(
        server_address="vip-server.example",
        username="test-user",
        password="test-password",
        logger=logging.getLogger("test_connector_errors"),
        timeouts=VideoIPathBaseConnectorTimeouts(),
    )


def test_unexpected_transport_errors_are_wrapped(
    connector: VideoIPathRestConnector, monkeypatch: pytest.MonkeyPatch
) -> None:
    def explode(**_: Any) -> None:
        raise RuntimeError("synthetic failure")

    monkeypatch.setattr(vip_base_connector.requests, "get", explode)

    with pytest.raises(requests.RequestException, match="synthetic failure"):
        connector._execute_request("GET", "https://vip-server.example/rest/v2/data/*", timeout=1)


def test_http_error_keeps_message_and_body(connector: VideoIPathRestConnector, monkeypatch: pytest.MonkeyPatch) -> None:
    response = SimpleNamespace(
        ok=False,
        status_code=422,
        reason="Unprocessable Entity",
        json=lambda: {"header": {"msg": ["Synthetic validation error"]}},
        text="",
        headers={},
        url="https://vip-server.example/rest/v2/data/*",
    )
    monkeypatch.setattr(vip_base_connector.requests, "get", lambda **_: response)
    monkeypatch.setattr(connector, "_log_response", lambda _: None)

    with pytest.raises(ApiHttpError) as error:
        connector._execute_request("GET", "https://vip-server.example/rest/v2/data/*", timeout=1)

    assert str(error.value) == (
        "Error in API response for path https://vip-server.example/rest/v2/data/*: 422, Unprocessable Entity"
    )
    assert error.value.response_body == {"header": {"msg": ["Synthetic validation error"]}}


def test_is_connected_reports_unexpected_errors_as_disconnected(
    connector: VideoIPathRestConnector, monkeypatch: pytest.MonkeyPatch
) -> None:
    def explode(*_: Any, **__: Any) -> None:
        raise KeyError("synthetic failure")

    monkeypatch.setattr(connector, "get", explode)

    assert connector.is_connected() is False


def test_response_error_keeps_message() -> None:
    error = ApiResponseError("/rest/v2/data/*", "SERVER_ERROR", ["first", "second"])

    assert str(error) == "Error in API response: SERVER_ERROR, ['first', 'second']"
    assert error.messages == ["first", "second"]


def test_typed_errors_are_still_plain_exceptions() -> None:
    assert issubclass(ApiHttpError, ApiError)
    assert issubclass(ApiResponseError, ApiError)
    assert issubclass(ApiError, Exception)
    assert not issubclass(ApiError, (ValueError, requests.RequestException))
