"""InventoryAPI: a label / description the server does not keep (VideoIPath 2026 sets them itself)."""

from __future__ import annotations

import logging
from types import SimpleNamespace

import pytest

from videoipath_automation_tool.apps.inventory.inventory_api import InventoryAPI


def test_warns_when_the_server_replaced_label_and_description(caplog: pytest.LogCaptureFixture) -> None:
    api = _api()

    with caplog.at_level(logging.WARNING, logger="test"):
        api._warn_if_descriptor_not_kept(
            _device("", "E2E-DEVICE-A", "rack 1"), _device("device7", "mock [10.99.0.1]", "")
        )

    assert "did not keep the label 'E2E-DEVICE-A' (now 'mock [10.99.0.1]')" in caplog.text
    assert "description 'rack 1' (now '') of device 'device7'" in caplog.text
    assert "label_search_mode='canonical_label'" in caplog.text


def test_warning_names_only_the_field_not_kept(caplog: pytest.LogCaptureFixture) -> None:
    api = _api()

    with caplog.at_level(logging.WARNING, logger="test"):
        api._warn_if_descriptor_not_kept(_device("device7", "A", "rack 1"), _device("device7", "A", ""))

    assert "did not keep the description 'rack 1' (now '')" in caplog.text
    assert "label '" not in caplog.text


@pytest.mark.parametrize(
    ("sent", "stored"),
    [(("A", "rack 1"), ("A", "rack 1")), (("", ""), ("mock [10.99.0.1]", ""))],
    ids=["kept", "none-sent"],
)
def test_no_warning_when_kept_or_none_sent(
    sent: tuple[str, str], stored: tuple[str, str], caplog: pytest.LogCaptureFixture
) -> None:
    api = _api()

    with caplog.at_level(logging.WARNING, logger="test"):
        api._warn_if_descriptor_not_kept(_device("device7", *sent), _device("device7", *stored))

    assert caplog.text == ""


# --- Internal ---


def _api() -> InventoryAPI:
    return InventoryAPI(vip_connector=SimpleNamespace(), logger=logging.getLogger("test"))  # type: ignore[arg-type]


def _device(device_id: str, label: str, description: str) -> SimpleNamespace:
    return SimpleNamespace(configuration=SimpleNamespace(id=device_id, label=label, description=description))
