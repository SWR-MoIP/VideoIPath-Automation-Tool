from __future__ import annotations

import logging
import warnings
from types import SimpleNamespace

import pytest

from videoipath_automation_tool.apps.preferences.uac import UacApp, UacCommitConflictError, UacPendingEditsError

from .conftest import FakeRest


def test_uac_app_emits_beta_user_warning(rest: FakeRest) -> None:
    with pytest.warns(UserWarning, match="UacApp is in beta") as record:
        UacApp(SimpleNamespace(rest=rest))  # type: ignore[arg-type]

    assert len(record) == 1


def test_uac_app_logs_beta_warning(rest: FakeRest, caplog: pytest.LogCaptureFixture) -> None:
    logger = logging.getLogger("test_uac_beta_warning")
    with caplog.at_level(logging.WARNING, logger=logger.name), warnings.catch_warnings():
        warnings.simplefilter("ignore", UserWarning)
        UacApp(SimpleNamespace(rest=rest), logger=logger)  # type: ignore[arg-type]

    assert any("UacApp is in beta" in message for message in caplog.messages)


def test_collection_getters_expose_every_uac_section(app: UacApp) -> None:
    assert [user.id for user in app.users] == ["user-a", "user-b"]
    assert [role.id for role in app.roles] == ["role-read"]
    assert [template.id for template in app.permission_templates] == ["template-read"]
    assert [server.host for server in app.ldap_servers] == ["ldap.example"]
    assert app.password_policy.min_length == 12
    assert app.find_user_by_name("user-b") is app.get_user("user-b")
    assert app.find_role_by_name("Read Access") is app.get_role("role-read")


def test_update_user_returns_result_and_refreshes_view(app: UacApp, rest: FakeRest) -> None:
    user = app.get_user("user-a")
    assert user is not None

    result = app.update_user(user, full_name="Updated User A")

    assert result.applied_ids == ["user-a"]
    assert user.full_name == "Updated User A"
    assert user.revision == rest.user("user-a")["_rev"]


def test_admin_keyword_and_property_share_the_server_field(app: UacApp, rest: FakeRest) -> None:
    user = app.get_user("user-a")
    assert user is not None
    user.admin = True

    app.update(user)

    assert user.admin is True
    assert rest.post_calls[0][1]["value"] == {"isAdmin": True}

    app.update_user(user, admin=False)

    assert user.admin is False
    assert rest.post_calls[1][1]["value"] == {"isAdmin": False}


def test_keyword_update_keeps_an_independent_setter_edit(app: UacApp, rest: FakeRest) -> None:
    user = app.get_user("user-a")
    assert user is not None
    user.active = False

    app.update_user(user, full_name="Updated separately")

    assert user.active is False
    assert app.update(user).ok
    assert rest.user("user-a")["active"] is False


def test_update_without_pending_edits_is_rejected(app: UacApp) -> None:
    user = app.get_user("user-a")
    assert user is not None

    with pytest.raises(ValueError, match="No pending edits"):
        app.update(user)


def test_update_rejects_objects_of_another_app(app: UacApp, rest: FakeRest) -> None:
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", UserWarning)
        other = UacApp(SimpleNamespace(rest=rest))  # type: ignore[arg-type]
    user = other.get_user("user-a")
    assert user is not None
    user.active = False

    with pytest.raises(ValueError, match="different app instance"):
        app.update(user)


def test_keyword_update_rejects_empty_change_set(app: UacApp) -> None:
    with pytest.raises(ValueError, match="At least one user field"):
        app.update_user("user-a")


def test_convenience_methods_raise_conflicts(app: UacApp, rest: FakeRest) -> None:
    role = app.get_role("role-read")
    assert role is not None
    role.description = "Updated role"
    rest.bump(rest.role("role-read"), type="globalRole")

    with pytest.raises(UacCommitConflictError):
        app.update(role)

    assert role.description == "Updated role"
    assert role.type == "globalRole"


def test_refresh_is_guarded_by_pending_edits(app: UacApp) -> None:
    user = app.get_user("user-a")
    assert user is not None
    user.active = False

    with pytest.raises(UacPendingEditsError):
        app.refresh()

    app.refresh(discard_pending=True)
    assert user.active is True


def test_changing_a_returned_value_in_place_does_not_change_the_snapshot(app: UacApp, rest: FakeRest) -> None:
    role = app.get_role("role-read")
    template = app.get_permission_template("template-read")
    resource = app.get_resource("device", "device1")
    assert role is not None and template is not None

    role.permissions.by_resource_type.clear()
    template.domain_permissions.home.role_ids.append("role-other")
    resource.domains.clear()

    assert set(role.permissions.by_resource_type) == {"device"}
    assert template.domain_permissions.home.role_ids == ["role-read"]
    assert resource.domains == ["grp:default", "grp:00000000-0000-4000-8000-00000000000a"]

    permissions = role.permissions  # a copy: editing it and setting it back is a normal update
    permissions.by_resource_type["profile"] = permissions.by_resource_type["device"]
    role.permissions = permissions
    app.update(role)  # no false conflict: the baseline was not changed in place
    assert set(rest.role("role-read")["permissions"]["byResourceType"]) == {"device", "profile"}
