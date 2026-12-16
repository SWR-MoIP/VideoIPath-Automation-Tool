"""SecurityApp is deprecated on VideoIPath 2025 and later, where UacApp covers it; it stays for 2024."""

from __future__ import annotations

import warnings
from types import SimpleNamespace

import pytest

from videoipath_automation_tool.apps.security.security_app import SecurityApp


def _fake_connector(version: str) -> SimpleNamespace:
    return SimpleNamespace(videoipath_version=version)


@pytest.mark.parametrize("version", ["2024.4.30", "2024.1.4", "unknown"])
def test_security_app_is_not_deprecated_before_2025(version: str) -> None:
    with warnings.catch_warnings(record=True) as record:
        warnings.simplefilter("always")
        app = SecurityApp(vip_connector=_fake_connector(version))  # type: ignore[arg-type]

    assert not [warning for warning in record if issubclass(warning.category, DeprecationWarning)]
    assert app.domains is not None
    assert app.resources is not None


@pytest.mark.parametrize("version", ["2025.4.9", "2026.1.0"])
def test_security_app_is_deprecated_but_usable_from_2025(version: str) -> None:
    with pytest.warns(DeprecationWarning, match="app.preferences.uac") as record:
        app = SecurityApp(vip_connector=_fake_connector(version))  # type: ignore[arg-type]

    assert len(record) == 1
    assert "VideoIPath 2024" in str(record[0].message)
    assert app.domains is not None
    assert app.resources is not None
