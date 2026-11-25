from __future__ import annotations

from typing import Any

from videoipath_automation_tool.apps.preferences.uac.errors import UacRequestError
from videoipath_automation_tool.apps.preferences.uac.model import (
    UacApiDomain,
    UacApiLdapServer,
    UacApiPasswordPolicy,
    UacApiPermissionTemplate,
    UacApiRole,
    UacApiUser,
    UacAuthMethod,
)
from videoipath_automation_tool.apps.preferences.uac.snapshot import UacSnapshot


class FakeUacAPI:
    def __init__(self, payloads: dict[str, dict[str, Any]]) -> None:
        self.payloads = payloads
        self.calls: list[str] = []
        self.fail_users = False

    def get_users(
        self,
        *,
        detail: bool = False,
        user_ids: list[str] | None = None,
    ) -> list[UacApiUser]:
        if self.fail_users:
            raise UacRequestError("Synthetic users failure")
        self.calls.append("users:detail" if detail else "users")
        items = self.payloads["users"]["status"]["userman"]["users"]["_items"]
        records = [UacApiUser.model_validate(item) for item in items]
        return [record for record in records if user_ids is None or record.id in user_ids]

    def get_domains(self) -> list[UacApiDomain]:
        self.calls.append("domains")
        items = self.payloads["domains"]["config"]["domainman"]["domains"]["_items"]
        return [UacApiDomain.model_validate(item) for item in items]

    def get_roles(self) -> list[UacApiRole]:
        self.calls.append("roles")
        items = self.payloads["roles"]["config"]["security"]["users"]["roles"]["_items"]
        return [UacApiRole.model_validate(item) for item in items]

    def get_permission_templates(self) -> list[UacApiPermissionTemplate]:
        self.calls.append("permission_templates")
        items = self.payloads["permissionTemplates"]["config"]["security"]["users"]["permissionTemplates"]["_items"]
        return [UacApiPermissionTemplate.model_validate(item) for item in items]

    def get_ldap_servers(self) -> list[UacApiLdapServer]:
        self.calls.append("ldap_servers")
        items = self.payloads["ldapServers"]["config"]["userman"]["ldapservers"]["_items"]
        return [UacApiLdapServer.model_validate(item) for item in items]

    def get_password_policy(self) -> UacApiPasswordPolicy:
        self.calls.append("password_policy")
        value = self.payloads["passwordPolicy"]["status"]["userman"]["passwordPolicy"]
        return UacApiPasswordPolicy.model_validate(value)


def test_sections_load_lazily_and_are_cached(uac_payloads: dict[str, dict[str, Any]]) -> None:
    api = FakeUacAPI(uac_payloads)
    snapshot = UacSnapshot(api)  # type: ignore[arg-type]

    assert snapshot.get_user("user-a") is not None
    assert snapshot.get_user("user-a") is snapshot.get_user("user-a")
    assert api.calls == ["users"]

    assert snapshot.roles[0].name == "Read Access"
    assert api.calls == ["users", "roles"]


def test_domain_view_resolves_refreshed_revision(uac_payloads: dict[str, dict[str, Any]]) -> None:
    api = FakeUacAPI(uac_payloads)
    snapshot = UacSnapshot(api)  # type: ignore[arg-type]
    user = snapshot.get_user("user-a")
    assert user is not None
    assert user.revision.endswith("0001")

    uac_payloads["users"]["status"]["userman"]["users"]["_items"][0]["_rev"] = "2-00000000-0000-4000-8000-000000000006"
    snapshot.refresh("users")

    assert user.revision.endswith("0006")
    assert api.calls == ["users", "users"]


def test_stale_section_self_heals_on_lazy_read(uac_payloads: dict[str, dict[str, Any]]) -> None:
    api = FakeUacAPI(uac_payloads)
    snapshot = UacSnapshot(api)  # type: ignore[arg-type]
    user = snapshot.get_user("user-a")
    assert user is not None

    api.fail_users = True
    assert len(snapshot.apply_post_commit({"users"}, entity_ids={"users": {"user-a"}})) == 1
    uac_payloads["users"]["status"]["userman"]["users"]["_items"][0]["fullName"] = "Refreshed User"

    api.fail_users = False
    assert snapshot.get_user("user-a") is user
    assert user.full_name == "Refreshed User"


def test_user_detail_is_loaded_on_demand(uac_payloads: dict[str, dict[str, Any]]) -> None:
    api = FakeUacAPI(uac_payloads)
    snapshot = UacSnapshot(api)  # type: ignore[arg-type]

    assert snapshot.get_users()
    assert snapshot.get_users(detail=True)

    assert api.calls == ["users", "users:detail"]


def test_editable_views_stage_changes_for_read_your_writes(
    uac_payloads: dict[str, dict[str, Any]],
) -> None:
    snapshot = UacSnapshot(FakeUacAPI(uac_payloads))  # type: ignore[arg-type]
    user = snapshot.get_user("user-a")
    domain = snapshot.get_domain("grp:domain-a")
    role = snapshot.get_role("role-read")
    template = snapshot.get_permission_template("template-read")
    assert user is not None and domain is not None and role is not None and template is not None

    user.auth_method = UacAuthMethod.LDAP
    user.active = False
    user.password = "test-password"
    domain.name = "Renamed domain"
    role.description = "Updated role"
    template.description = "Updated template"

    assert user.auth_method is UacAuthMethod.LDAP
    assert user.active is False
    assert user.password is None
    assert domain.name == "Renamed domain"
    assert role.description == "Updated role"
    assert template.description == "Updated template"
    assert snapshot.get_staged_edits("user", user.id) == {
        "authMethod": UacAuthMethod.LDAP,
        "active": False,
        "password": "test-password",
    }


def test_read_only_sections_parse_without_exposing_ldap_password(
    uac_payloads: dict[str, dict[str, Any]],
) -> None:
    snapshot = UacSnapshot(FakeUacAPI(uac_payloads))  # type: ignore[arg-type]

    server = snapshot.ldap_servers[0]
    policy = snapshot.password_policy

    assert server.host == "ldap.example"
    assert "password" not in repr(server)
    assert policy.min_length == 12
