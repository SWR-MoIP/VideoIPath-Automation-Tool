"""InventoryAPI.add_device: finding the just-added device by its tracking uuid."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest

from videoipath_automation_tool.apps.inventory import inventory_api as inventory_api_module
from videoipath_automation_tool.apps.inventory.inventory_api import InventoryAPI


def test_lookup_retries_until_the_device_is_listed(monkeypatch: pytest.MonkeyPatch) -> None:
    """A busy server lists a just-added device late; the uuid lookup retries instead of failing."""
    sleeps = _no_sleep(monkeypatch)
    api, rest = _api([[], [], [{"_id": "device7"}]])

    device = api._fetch_device_config_by_uuid("uuid-a")

    assert device.configuration.id == "device7"
    assert len(rest.get_calls) == 3
    assert all("meta.uuid='uuid-a'" in url for url in rest.get_calls)
    assert sleeps == [inventory_api_module._UUID_LOOKUP_DELAY] * 2


def test_lookup_gives_up_after_the_last_attempt(monkeypatch: pytest.MonkeyPatch) -> None:
    _no_sleep(monkeypatch)
    monkeypatch.setattr(inventory_api_module, "_UUID_LOOKUP_ATTEMPTS", 3)
    api, rest = _api([[], [], [], [{"_id": "device7"}]])

    with pytest.raises(ValueError, match="No device with uuid 'uuid-a' found"):
        api._fetch_device_config_by_uuid("uuid-a")
    assert len(rest.get_calls) == 3


def test_lookup_rejects_several_matches_without_retrying(monkeypatch: pytest.MonkeyPatch) -> None:
    sleeps = _no_sleep(monkeypatch)
    api, rest = _api([[{"_id": "device7"}, {"_id": "device8"}]])

    with pytest.raises(ValueError, match="Multiple devices with uuid 'uuid-a' found"):
        api._fetch_device_config_by_uuid("uuid-a")
    assert len(rest.get_calls) == 1
    assert sleeps == []


# --- Internal ---


class _FakeRest:
    """Answers each devices-by-meta lookup with the next item list."""

    def __init__(self, answers: list[list[dict[str, Any]]]) -> None:
        self._answers = iter(answers)
        self.get_calls: list[str] = []

    def get(self, url_path: str, **kwargs: Any) -> SimpleNamespace:
        self.get_calls.append(url_path)
        items = next(self._answers)
        return SimpleNamespace(data={"config": {"devman": {"devices": {"_items": items}}}})


def _api(answers: list[list[dict[str, Any]]]) -> tuple[InventoryAPI, _FakeRest]:
    rest = _FakeRest(answers)
    api = InventoryAPI(vip_connector=SimpleNamespace(rest=rest))  # type: ignore[arg-type]
    api._fetch_device_config = lambda device_id: SimpleNamespace(  # type: ignore[method-assign]
        configuration=SimpleNamespace(id=device_id)
    )
    return api, rest


def _no_sleep(monkeypatch: pytest.MonkeyPatch) -> list[float]:
    sleeps: list[float] = []
    monkeypatch.setattr(inventory_api_module.time, "sleep", sleeps.append)
    return sleeps
