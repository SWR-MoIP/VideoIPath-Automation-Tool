from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest

from videoipath_automation_tool.apps.preferences.uac.app import UacApp
from videoipath_automation_tool.apps.preferences.uac.errors import UacRequestError
from videoipath_automation_tool.apps.preferences.uac.model import UacAuthMethod
from videoipath_automation_tool.utils.cross_app_errors import ApiCommitConflictError


class StatefulRest:
    def __init__(self, payloads: dict[str, dict[str, Any]]) -> None:
        self.payloads = payloads
        self.post_calls: list[tuple[str, Any]] = []
        self.fail_user_refresh = False
        self.user_write_completed = False
        self.fail_user_write = False
        self.get_calls: list[str] = []

    def get(self, path: str, **_: Any) -> SimpleNamespace:
        self.get_calls.append(path)
        section = _section_for_path(path)
        if section == "users" and self.fail_user_refresh and self.user_write_completed:
            raise UacRequestError("Synthetic refresh failure")
        return SimpleNamespace(data=self.payloads[section], header=_header())

    def post(self, path: str, body: Any, **_: Any) -> SimpleNamespace:
        self.post_calls.append((path, body))
        if self.fail_user_write:
            raise UacRequestError("Synthetic write failure")
        if path.endswith("/updateUser"):
            record = self._user(body.data["key"])
            record.update(body.data["value"])
            record["_rev"] = "2-00000000-0000-4000-8000-000000000010"
            self.user_write_completed = True
        return SimpleNamespace(data=None, header=_header())

    def patch(self, path: str, body: Any, **_: Any) -> SimpleNamespace:
        action = body.model_dump(mode="json", by_alias=True)["actions"][0]
        if path.endswith("/domains") and action["_action"] == "add":
            item = {
                "_id": "grp:domain-b",
                "_rev": "0-00000000-0000-4000-8000-000000000011",
                "_vid": "grp:domain-b",
                "desc": action["desc"],
            }
            self.payloads["domains"]["config"]["domainman"]["domains"]["_items"].append(item)
            return SimpleNamespace(
                header=_header(),
                result=SimpleNamespace(
                    items=[
                        SimpleNamespace(
                            id=item["_id"],
                            rev=item["_rev"],
                            actionRef={"idx": 0},
                            msg="",
                            res="added",
                        )
                    ]
                ),
            )
        raise AssertionError(f"Unexpected PATCH: {path}")

    def _user(self, name: str) -> dict[str, Any]:
        items = self.payloads["users"]["status"]["userman"]["users"]["_items"]
        return next(item for item in items if item["name"] == name)


def test_collection_getters_expose_every_uac_read_section(
    uac_payloads: dict[str, dict[str, Any]],
) -> None:
    app = UacApp(SimpleNamespace(rest=StatefulRest(uac_payloads)))  # type: ignore[arg-type]

    assert [domain.id for domain in app.get_domains()] == ["grp:domain-a"]
    assert [role.id for role in app.get_roles()] == ["role-read"]
    assert [template.id for template in app.get_permission_templates()] == ["template-read"]
    assert [server.id for server in app.get_ldap_servers()] == ["ldap.config"]
    assert app.get_password_policy().min_length == 12


def test_user_update_uses_snapshot_revision_and_refreshes(
    uac_payloads: dict[str, dict[str, Any]],
) -> None:
    rest = StatefulRest(uac_payloads)
    app = UacApp(SimpleNamespace(rest=rest))  # type: ignore[arg-type]
    user = app.get_user("user-a")
    assert user is not None

    result = app.update_user(user, full_name="Updated User A")

    assert result.ok is True
    assert user.full_name == "Updated User A"
    assert user.revision.endswith("0010")


def test_keyword_update_preserves_independent_setter_edit(
    uac_payloads: dict[str, dict[str, Any]],
) -> None:
    app = UacApp(SimpleNamespace(rest=StatefulRest(uac_payloads)))  # type: ignore[arg-type]
    user = app.get_user("user-a")
    assert user is not None

    user.active = False
    app.update_user(user, full_name="Updated separately")

    assert user.active is False
    result = app.update(user)
    assert result.ok is True


def test_user_setters_auto_commit_with_update(
    uac_payloads: dict[str, dict[str, Any]],
) -> None:
    rest = StatefulRest(uac_payloads)
    app = UacApp(SimpleNamespace(rest=rest))  # type: ignore[arg-type]
    user = app.get_user("user-a")
    assert user is not None

    user.auth_method = UacAuthMethod.LDAP
    user.active = False
    result = app.update(user)

    assert result.ok is True
    assert rest.post_calls[0][1].data["value"] == {
        "authMethod": "ldap",
        "active": False,
    }
    assert app.get_user("user-a") is user
    assert user.auth_method is UacAuthMethod.LDAP
    assert user.active is False


def test_auto_update_performs_one_pre_write_detail_read(
    uac_payloads: dict[str, dict[str, Any]],
) -> None:
    rest = StatefulRest(uac_payloads)
    app = UacApp(SimpleNamespace(rest=rest))  # type: ignore[arg-type]
    user = app.get_user("user-a")
    assert user is not None
    initial_gets = len(rest.get_calls)

    user.active = False
    app.update(user)

    update_gets = rest.get_calls[initial_gets:]
    assert update_gets == [
        "/rest/v2/data/status/userman/users/* where _id='user-a' /**",
        "/rest/v2/data/status/userman/users/* where _id='user-a' /**",
    ]


def test_domain_create_returns_refreshed_domain(
    uac_payloads: dict[str, dict[str, Any]],
) -> None:
    app = UacApp(SimpleNamespace(rest=StatefulRest(uac_payloads)))  # type: ignore[arg-type]

    result = app.create_domain("Site B", "Synthetic domain B")
    domain = app.get_domain("grp:domain-b")

    assert result.ok is True
    assert domain is not None
    assert domain.id == "grp:domain-b"
    assert domain.name == "Site B"
    assert domain.description == "Synthetic domain B"


def test_user_update_rejects_empty_change_set(uac_payloads: dict[str, dict[str, Any]]) -> None:
    app = UacApp(SimpleNamespace(rest=StatefulRest(uac_payloads)))  # type: ignore[arg-type]

    with pytest.raises(ValueError, match="At least one user field"):
        app.update_user("user-a")


def test_auto_update_raises_failure_and_preserves_pending_edit(
    uac_payloads: dict[str, dict[str, Any]],
) -> None:
    rest = StatefulRest(uac_payloads)
    app = UacApp(SimpleNamespace(rest=rest))  # type: ignore[arg-type]
    user = app.get_user("user-a")
    assert user is not None

    user.active = False
    rest.fail_user_write = True

    with pytest.raises(UacRequestError, match="Synthetic write failure"):
        app.update(user)

    assert user.active is False
    assert len(rest.post_calls) == 1


def test_post_write_refresh_failure_does_not_fail_confirmed_write(
    uac_payloads: dict[str, dict[str, Any]],
) -> None:
    rest = StatefulRest(uac_payloads)
    rest.fail_user_refresh = True
    app = UacApp(SimpleNamespace(rest=rest))  # type: ignore[arg-type]
    app.get_user("user-a")

    result = app.update_user("user-a", full_name="Updated User A")

    assert result.ok is True
    assert len(result.refresh_errors) == 1
    assert len(rest.post_calls) == 1


def test_user_update_detects_server_changes_before_write(
    uac_payloads: dict[str, dict[str, Any]],
) -> None:
    rest = StatefulRest(uac_payloads)
    app = UacApp(SimpleNamespace(rest=rest))  # type: ignore[arg-type]
    user = app.get_user("user-a")
    assert user is not None
    transaction = app.transaction()
    transaction.update_user(user, full_name="Updated User A")
    uac_payloads["users"]["status"]["userman"]["users"]["_items"][0]["email"] = "changed@example.invalid"

    result = transaction.commit()

    assert result.failed
    error = result.failed[0].error
    assert isinstance(error, ApiCommitConflictError)
    assert error.conflicts[0].field_diffs["email"] == (
        "user-a@example.invalid",
        "changed@example.invalid",
    )
    assert rest.post_calls == []


def test_user_update_uses_fresh_revision_when_content_is_unchanged(
    uac_payloads: dict[str, dict[str, Any]],
) -> None:
    rest = StatefulRest(uac_payloads)
    app = UacApp(SimpleNamespace(rest=rest))  # type: ignore[arg-type]
    user = app.get_user("user-a")
    assert user is not None
    fresh_revision = "7-00000000-0000-4000-8000-000000000007"
    uac_payloads["users"]["status"]["userman"]["users"]["_items"][0]["_rev"] = fresh_revision

    app.update_user(user, full_name="Updated User A")

    assert rest.post_calls[0][1].data["rev"] == fresh_revision


def test_user_update_can_explicitly_skip_conflict_comparison(
    uac_payloads: dict[str, dict[str, Any]],
) -> None:
    rest = StatefulRest(uac_payloads)
    app = UacApp(SimpleNamespace(rest=rest))  # type: ignore[arg-type]
    user = app.get_user("user-a")
    assert user is not None
    current = uac_payloads["users"]["status"]["userman"]["users"]["_items"][0]
    current["email"] = "changed@example.invalid"
    fresh_revision = "8-00000000-0000-4000-8000-000000000008"
    current["_rev"] = fresh_revision

    app.update_user(user, full_name="Updated User A", check_conflicts=False)

    assert rest.post_calls[0][1].data["rev"] == fresh_revision


def _section_for_path(path: str) -> str:
    if "/userman/users/" in path:
        return "users"
    if "/domains/" in path:
        return "domains"
    if "/roles/" in path:
        return "roles"
    if "/permissionTemplates/" in path:
        return "permissionTemplates"
    if "/ldapservers/" in path:
        return "ldapServers"
    if "/passwordPolicy/" in path:
        return "passwordPolicy"
    raise AssertionError(f"Unexpected GET: {path}")


def _header() -> SimpleNamespace:
    return SimpleNamespace(
        ok=True,
        code="OK",
        caption="Operation Successful",
        msg=[],
        errorDetails=[],
    )
