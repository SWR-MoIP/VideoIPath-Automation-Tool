from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest
from pydantic import ValidationError

from videoipath_automation_tool.apps.preferences.uac.api import UacAPI
from videoipath_automation_tool.apps.preferences.uac.api import uac_api as uac_api_module
from videoipath_automation_tool.apps.preferences.uac.errors import (
    UacCommitConflictError,
    UacEntityNotFoundError,
    UacError,
    UacMalformedResponseError,
    UacRequestError,
)
from videoipath_automation_tool.apps.preferences.uac.model import (
    UacAdhocPermissions,
    UacApiUserWrite,
    UacAuthMethod,
    UacLdapSelection,
    UacTemplatePermissions,
)
from videoipath_automation_tool.connector.errors import ApiHttpError, ApiResponseError
from videoipath_automation_tool.connector.models.request_rest_v2 import Action, RequestV2Patch

from .conftest import FakeRest


@pytest.fixture
def api(rest: FakeRest) -> UacAPI:
    return UacAPI(SimpleNamespace(rest=rest))  # type: ignore[arg-type]


# --- Reads ---


def test_reads_users_as_skeleton_projection(api: UacAPI, rest: FakeRest) -> None:
    rest.user("user-a")["ldapServers"] = {"all": False, "servers": ["ldap-a"]}

    users = api.get_users()

    assert [user.name for user in users] == ["user-a", "user-b"]
    assert users[0].auth_method is UacAuthMethod.LOCAL
    assert users[0].ldap_servers.model_dump() == {"all": False, "servers": ["ldap-a"]}
    assert isinstance(users[1].permissions, UacTemplatePermissions)
    assert "/.../" in rest.get_calls[0] and "/ldapServers/**" in rest.get_calls[0]
    assert users[0].app_preferences == {}  # not part of the skeleton


def test_reads_full_users_with_detail(api: UacAPI, rest: FakeRest) -> None:
    rest.user("user-a")["appPrefs"] = {"theme": "dark"}

    users = api.get_users(detail=True)

    assert rest.get_calls == ["/rest/v2/data/status/userman/users/**"]
    assert users[0].app_preferences == {"theme": "dark"}


def test_reads_other_uac_sections(api: UacAPI) -> None:
    assert api.get_roles()[0].permissions.by_resource_type["device"].verbs == ["read"]
    assert api.get_permission_templates()[0].id == "template-read"
    assert api.get_ldap_servers()[0].host == "ldap.example"
    assert api.get_password_policy().min_length == 12


def test_auth_method_rejects_unknown_value() -> None:
    with pytest.raises(ValidationError):
        UacApiUserWrite(authMethod="kerberos")


# --- Scoped queries ---


def test_scoped_read_encodes_the_where_clause(api: UacAPI, rest: FakeRest) -> None:
    api.get_users(user_ids=["user-a", "user b"])

    assert rest.raw_get_paths == [
        "/rest/v2/data/status/userman/users/*%20where%20_id='user-a'%20or%20_id='user%20b'%20/**"
    ]


@pytest.mark.parametrize(
    ("reader", "expected_path"),
    [
        (
            lambda api: api.get_roles(entity_ids=["role-read"]),
            "/rest/v2/data/config/security/users/roles/*%20where%20_id='role-read'%20/**",
        ),
        (
            lambda api: api.get_permission_templates(entity_ids=["template:read"]),
            "/rest/v2/data/config/security/users/permissionTemplates/*%20where%20_id='template%3Aread'%20/**",
        ),
    ],
)
def test_collection_reads_can_be_scoped(api: UacAPI, rest: FakeRest, reader: Any, expected_path: str) -> None:
    reader(api)

    assert rest.raw_get_paths == [expected_path]


def test_scoped_read_rejects_ids_with_single_quotes(api: UacAPI, rest: FakeRest) -> None:
    with pytest.raises(ValueError, match="single quote"):
        api.get_users(user_ids=["user-a", "o'brien"])

    assert rest.get_calls == []


def test_scoped_read_splits_long_id_lists(
    api: UacAPI, rest: FakeRest, uac_payloads: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(uac_api_module, "MAX_QUERY_LENGTH", 120)
    items = uac_payloads["users"]["status"]["userman"]["users"]["_items"]
    for index in range(8):
        items.append({"_id": f"user-{index}", "_rev": "1-rev", "name": f"user-{index}"})
    wanted = [f"user-{index}" for index in range(8)]

    users = api.get_users(user_ids=wanted)

    assert sorted(user.id for user in users) == sorted(wanted)
    assert len(rest.raw_get_paths) > 1
    assert all(len(path) <= 120 for path in rest.raw_get_paths)


def test_scoped_read_without_ids_sends_nothing(api: UacAPI, rest: FakeRest) -> None:
    assert api.get_users(user_ids=[]) == []
    assert api.get_roles(entity_ids=[]) == []
    assert rest.get_calls == []


def test_scoped_read_without_matches_is_empty(api: UacAPI) -> None:
    assert api.get_users(user_ids=["user-missing"]) == []


def test_malformed_collection_response_is_rejected(api: UacAPI, uac_payloads: dict[str, Any]) -> None:
    uac_payloads["roles"]["config"]["security"]["users"]["roles"]["_items"] = "not-a-list"

    with pytest.raises(UacMalformedResponseError, match="_items"):
        api.get_roles()


def test_missing_password_policy_is_rejected(api: UacAPI, uac_payloads: dict[str, Any]) -> None:
    uac_payloads["passwordPolicy"] = {}

    with pytest.raises(UacMalformedResponseError, match="status"):
        api.get_password_policy()


# --- User writes ---


def test_add_user_sends_empty_password_for_sso(api: UacAPI, rest: FakeRest) -> None:
    api.add_user("user-sso", UacApiUserWrite(authMethod=UacAuthMethod.SSO))

    _, data = rest.post_calls[0]
    assert data == {"key": "user-sso", "value": {"authMethod": "sso", "password": ""}}


def test_update_user_sends_only_set_fields(api: UacAPI, rest: FakeRest) -> None:
    revision = rest.user("user-a")["_rev"]

    api.update_user("user-a", revision, UacApiUserWrite(fullName="Updated User", password="test-password"))

    path, data = rest.post_calls[0]
    assert path.endswith("/actions/userman/updateUser")
    assert data == {
        "key": "user-a",
        "rev": revision,
        "value": {"fullName": "Updated User", "password": "test-password"},
    }
    assert "test-password" not in repr(UacApiUserWrite(password="test-password"))


@pytest.mark.parametrize(
    ("permissions", "expected"),
    [
        (UacTemplatePermissions(template_id="template-read"), {"type": "template", "templateId": "template-read"}),
        (
            UacAdhocPermissions(),
            {
                "type": "adhoc",
                "permissions": {
                    "global": {"roleIds": [], "direct": None},
                    "home": {"roleIds": [], "direct": None},
                    "specific": {},
                },
            },
        ),
    ],
)
def test_update_user_sends_complete_permissions(
    api: UacAPI,
    rest: FakeRest,
    permissions: UacAdhocPermissions | UacTemplatePermissions,
    expected: dict[str, Any],
) -> None:
    api.update_user("user-a", rest.user("user-a")["_rev"], UacApiUserWrite(permissions=permissions))

    assert rest.post_calls[0][1]["value"] == {"permissions": expected}


@pytest.mark.parametrize(
    ("selection", "expected"),
    [
        (UacLdapSelection(), {"all": True, "servers": []}),
        (UacLdapSelection(servers=["ldap-a"]), {"all": True, "servers": ["ldap-a"]}),
        (UacLdapSelection(all=False, servers=["ldap-a"]), {"all": False, "servers": ["ldap-a"]}),
    ],
)
def test_update_user_sends_complete_ldap_selection(
    api: UacAPI,
    rest: FakeRest,
    selection: UacLdapSelection,
    expected: dict[str, Any],
) -> None:
    api.update_user(
        "user-a",
        rest.user("user-a")["_rev"],
        UacApiUserWrite(ldapServers=selection),
    )

    assert rest.post_calls[0][1]["value"] == {"ldapServers": expected}


def test_server_revision_error_becomes_a_conflict(api: UacAPI, rest: FakeRest) -> None:
    current = rest.user("user-a")["_rev"]

    with pytest.raises(UacCommitConflictError) as error:
        api.update_user("user-a", "0-stale", UacApiUserWrite(fullName="Updated User"))

    assert isinstance(error.value, UacError)
    conflict = error.value.conflicts[0]
    assert (conflict.entity_id, conflict.kind) == ("user-a", "user")
    assert conflict.field_diffs == {"_rev": ("0-stale", current)}


def test_unknown_user_becomes_not_found(api: UacAPI) -> None:
    with pytest.raises(UacEntityNotFoundError, match="user 'user-missing'"):
        api.delete_user("user-missing", "1-rev")


def test_other_http_errors_become_request_errors(api: UacAPI, rest: FakeRest) -> None:
    rest.fail_user["user-c"] = ApiHttpError(
        method="POST",
        url="https://vip-server.example/rest/v2/actions/userman/addUser",
        status_code=400,
        reason="Bad Request",
        response_body={"header": {"code": "VALIDATION_ERROR", "msg": ["Synthetic validation error"]}},
    )

    with pytest.raises(UacRequestError, match="Synthetic validation error") as error:
        api.add_user("user-c", UacApiUserWrite(authMethod=UacAuthMethod.SSO))

    assert error.value.status_code == 400
    assert error.value.code == "VALIDATION_ERROR"


# --- Collection writes ---


def test_patch_error_is_attributed_only_for_a_single_action(api: UacAPI, rest: FakeRest) -> None:
    rest.fail_patch = ApiResponseError("/roles", "VALIDATION_ERROR", ["Expected revision '2-a', got '1-b'"])
    request = RequestV2Patch(actions=[Action(_action="remove", _id="role-read", _rev="1-b")])

    with pytest.raises(UacCommitConflictError):
        api.apply_role_actions(request, entity_id="role-read")
    with pytest.raises(UacRequestError, match="Expected revision"):
        api.apply_role_actions(request)
