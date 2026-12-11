from __future__ import annotations

import warnings
from types import SimpleNamespace

from videoipath_automation_tool.apps import preferences
from videoipath_automation_tool.apps.preferences import uac
from videoipath_automation_tool.apps.preferences.preferences_app import PreferencesApp


def test_preferences_uac_is_lazy() -> None:
    app = PreferencesApp(SimpleNamespace())  # type: ignore[arg-type]

    assert app._uac is None
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", UserWarning)
        assert isinstance(app.uac, uac.UacApp)
    assert app.uac is app.uac
    assert isinstance(app.uac.transaction(), uac.UacTransaction)


def test_public_exports_resolve() -> None:
    for name in uac.__all__:
        assert hasattr(uac, name), name
        assert hasattr(preferences, name), name


def test_error_hierarchy() -> None:
    for name in (
        "UacCommitConflictError",
        "UacCommitError",
        "UacEntityNotFoundError",
        "UacMalformedResponseError",
        "UacPendingEditsError",
        "UacRequestError",
    ):
        assert issubclass(getattr(uac, name), uac.UacError), name


def test_no_domain_types_are_exported() -> None:
    assert not [name for name in uac.__all__ if "Domain" in name and name != "UacDomainPermissions"]
