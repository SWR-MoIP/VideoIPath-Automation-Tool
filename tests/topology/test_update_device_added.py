"""TopologyApp.update_device: reading back a device it has just added to the topology."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest

from videoipath_automation_tool.apps.topology import topology_app as topology_app_module
from videoipath_automation_tool.apps.topology.topology_app import TopologyApp


def test_waits_until_the_added_device_is_listed(monkeypatch: pytest.MonkeyPatch) -> None:
    """A busy server lists a just-added device late; the read-back waits instead of failing."""
    sleeps = _no_sleep(monkeypatch)
    app, api = _app(listed=[False, False, False, True])

    result = app.update_device(_device("device7"))

    assert result == "fetched device7"
    assert api.added == ["device7"]
    assert sleeps == [topology_app_module._ADDED_DEVICE_LOOKUP_DELAY] * 2


def test_gives_up_after_the_last_attempt_and_reads_anyway(monkeypatch: pytest.MonkeyPatch) -> None:
    sleeps = _no_sleep(monkeypatch)
    monkeypatch.setattr(topology_app_module, "_ADDED_DEVICE_LOOKUP_ATTEMPTS", 3)
    app, api = _app(listed=[False] * 10)

    app.update_device(_device("device7"))

    assert api.listing_checks == 4  # one before the add, three while waiting
    assert len(sleeps) == 2


# --- Internal ---


class _FakeTopologyAPI:
    def __init__(self, listed: list[bool]) -> None:
        self._listed = iter(listed)
        self.listing_checks = 0
        self.added: list[str] = []

    def check_device_in_topology_available(self, device_id: str) -> bool:
        self.listing_checks += 1
        return next(self._listed)

    def add_device_initially(self, device: Any) -> None:
        self.added.append(device.configuration.base_device.id)

    def get_device_from_topology(self, device_id: str) -> str:
        return f"fetched {device_id}"


def _app(listed: list[bool]) -> tuple[TopologyApp, _FakeTopologyAPI]:
    app = TopologyApp(vip_connector=SimpleNamespace(videoipath_version="2024.4.30"))  # type: ignore[arg-type]
    api = _FakeTopologyAPI(listed)
    app._topology_api = api  # type: ignore[assignment]
    return app, api


def _device(device_id: str) -> SimpleNamespace:
    base = SimpleNamespace(id=device_id, label="E2E-DEVICE-A", factory_label="Mock device")
    return SimpleNamespace(configuration=SimpleNamespace(base_device=base))


def _no_sleep(monkeypatch: pytest.MonkeyPatch) -> list[float]:
    sleeps: list[float] = []
    monkeypatch.setattr(topology_app_module.time, "sleep", sleeps.append)
    return sleeps
