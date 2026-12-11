from __future__ import annotations

from types import SimpleNamespace

import pytest

from videoipath_automation_tool.apps.preferences.uac import domain as uac_domain
from videoipath_automation_tool.apps.preferences.uac.api import UacAPI
from videoipath_automation_tool.apps.preferences.uac.errors import UacPendingEditsError
from videoipath_automation_tool.apps.preferences.uac.model import UacAuthMethod
from videoipath_automation_tool.apps.preferences.uac.snapshot import UacSnapshot

from .conftest import FakeRest


@pytest.fixture
def snapshot(rest: FakeRest) -> UacSnapshot:
    return UacSnapshot(UacAPI(SimpleNamespace(rest=rest)))  # type: ignore[arg-type]


def test_sections_load_lazily_and_are_cached(snapshot: UacSnapshot, rest: FakeRest) -> None:
    assert snapshot.get_user("user-a") is not None
    assert snapshot.get_user("user-a") is snapshot.get_user("user-a")
    assert len(rest.get_calls) == 1

    assert snapshot.roles[0].name == "Read Access"
    assert len(rest.get_calls) == 2


def test_views_are_built_once_per_entity(snapshot: UacSnapshot, monkeypatch: pytest.MonkeyPatch) -> None:
    built: list[str] = []

    class CountingUser(uac_domain.UacUser):
        def __init__(self, **data: object) -> None:
            built.append(str(data["id"]))
            super().__init__(**data)

    monkeypatch.setattr(uac_domain, "UacUser", CountingUser)

    for _ in range(3):
        snapshot.get_user("user-a")
    assert len(snapshot.users) == 2

    assert built == ["user-a", "user-b"]


def test_views_keep_identity_across_refresh(snapshot: UacSnapshot, rest: FakeRest) -> None:
    user = snapshot.get_user("user-a")
    assert user is not None
    rest.bump(rest.user("user-a"), fullName="Refreshed User")

    snapshot.refresh("users")

    assert snapshot.get_user("user-a") is user
    assert user.full_name == "Refreshed User"


def test_refresh_refuses_while_edits_are_pending(snapshot: UacSnapshot, rest: FakeRest) -> None:
    user = snapshot.get_user("user-a")
    assert user is not None
    user.active = False
    calls_before = len(rest.get_calls)

    with pytest.raises(UacPendingEditsError, match="user user-a") as error:
        snapshot.refresh()

    assert error.value.keys == [("user", "user-a")]
    assert len(rest.get_calls) == calls_before
    assert user.active is False


def test_refresh_of_other_sections_ignores_pending_user_edits(snapshot: UacSnapshot) -> None:
    user = snapshot.get_user("user-a")
    assert user is not None
    user.active = False

    snapshot.refresh("roles")

    assert user.active is False


def test_refresh_can_discard_pending_edits(snapshot: UacSnapshot) -> None:
    user = snapshot.get_user("user-a")
    assert user is not None
    user.active = False

    snapshot.refresh(discard_pending=True)

    assert user.active is True
    assert snapshot.pending_keys == []


def test_stale_section_self_heals_on_lazy_read(snapshot: UacSnapshot, rest: FakeRest) -> None:
    user = snapshot.get_user("user-a")
    assert user is not None
    rest.fail_get = "/userman/users/"
    assert len(snapshot.apply_post_commit({"users"}, entity_ids={"users": {"user-a"}})) == 1

    rest.fail_get = None
    rest.bump(rest.user("user-a"), fullName="Refreshed User")

    assert snapshot.get_user("user-a") is user
    assert user.full_name == "Refreshed User"


def test_users_load_as_skeleton_and_details_on_demand(snapshot: UacSnapshot, rest: FakeRest) -> None:
    rest.user("user-a")["appPrefs"] = {"theme": "dark"}
    user = snapshot.get_user("user-a")
    assert user is not None
    assert user.record.app_preferences == {}

    snapshot.ensure_user_details(["user-a", "user-b"])
    snapshot.ensure_user_details(["user-a"])

    assert user.record.app_preferences == {"theme": "dark"}
    assert rest.get_calls[1:] == [
        "/rest/v2/data/status/userman/users/* where _id='user-a' or _id='user-b' /**",
    ]


def test_full_user_load_marks_every_user_detailed(snapshot: UacSnapshot, rest: FakeRest) -> None:
    assert snapshot.get_users()
    assert snapshot.get_users(detail=True)
    snapshot.ensure_user_details(["user-a"])

    assert rest.get_calls == [
        "/rest/v2/data/status/userman/users/*/*/.../authState/**/.../.../permissions/**",
        "/rest/v2/data/status/userman/users/**",
    ]


def test_editable_views_stage_changes_for_read_your_writes(snapshot: UacSnapshot) -> None:
    user = snapshot.get_user("user-a")
    role = snapshot.get_role("role-read")
    template = snapshot.get_permission_template("template-read")
    assert user is not None and role is not None and template is not None

    user.auth_method = UacAuthMethod.LDAP
    user.active = False
    user.password = "test-password"
    role.description = "Updated role"
    template.description = "Updated template"

    assert user.auth_method is UacAuthMethod.LDAP
    assert user.active is False
    assert user.password is None
    assert role.description == "Updated role"
    assert template.description == "Updated template"
    assert snapshot.get_staged_edits("user", user.id) == {
        "authMethod": UacAuthMethod.LDAP,
        "active": False,
        "password": "test-password",
    }


def test_restage_keeps_newer_edits_and_unstage_keeps_changed_ones(snapshot: UacSnapshot) -> None:
    snapshot.stage_edit("user", "user-a", "active", True)

    snapshot.restage("user", "user-a", {"active": False, "fullName": "Retry"})
    assert snapshot.get_staged_edits("user", "user-a") == {"active": True, "fullName": "Retry"}

    snapshot.unstage("user", "user-a", {"active": False, "fullName": "Retry"})
    assert snapshot.get_staged_edits("user", "user-a") == {"active": True}


def test_read_only_sections_parse_without_exposing_ldap_password(snapshot: UacSnapshot) -> None:
    server = snapshot.ldap_servers[0]

    assert server.host == "ldap.example"
    assert "password" not in repr(server)
    assert snapshot.password_policy.min_length == 12


def test_snapshot_has_no_domain_section(snapshot: UacSnapshot) -> None:
    assert not any("domain" in name for name in dir(snapshot) if not name.startswith("_"))
