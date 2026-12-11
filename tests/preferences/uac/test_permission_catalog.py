"""Role permissions, template / user references and membership types are checked against the server.

The permission catalog differs between VideoIPath versions, and VideoIPath silently drops role
permissions on resource types it does not know (verified on 2024.4.30, 2025.4.27 and 2026.4.2).
The fixture catalog is a trimmed copy of 2025.4.27's.
"""

from __future__ import annotations

import pytest

from videoipath_automation_tool.apps.preferences.uac import (
    UacAdhocPermissions,
    UacApp,
    UacAuthMethod,
    UacDomainPermissions,
    UacInvalidPermissionsError,
    UacMalformedResponseError,
    UacPermissionAssignment,
    UacPermissionRule,
    UacRolePermissions,
    UacTemplatePermissions,
)

from .conftest import FakeRest

CATALOG_PATH = "/rest/v2/data/status/system/enums/security/**"


def _permissions(**verbs: list[str]) -> UacRolePermissions:
    return UacRolePermissions(byResourceType={type_id: UacPermissionRule(verbs=v) for type_id, v in verbs.items()})


def _catalog_reads(rest: FakeRest) -> int:
    return rest.get_calls.count(CATALOG_PATH)


# --- Catalog ---


def test_resource_types_come_from_the_server_catalog(app: UacApp, rest: FakeRest) -> None:
    assert [resource_type.id for resource_type in app.resource_types] == [
        "appConnect",
        "appInspect",
        "device",
        "deviceMatrix",
        "profile",
        "secUser",
        "srvConn",
    ]
    device = app.get_resource_type("device")
    assert device is not None
    assert (device.name, device.category, device.category_name) == ("Device Driver", "devices", "Device")
    assert (device.domain_mode, device.role_type) == ("normal", "domainRole")
    assert device.verbs == ("read", "update", "create", "execute")  # the server's sort order
    assert app.get_resource_type("srvConn").verbs == ("update", "create")  # type: ignore[union-attr]
    assert app.get_resource_type("appConnect").role_type == "globalRole"  # type: ignore[union-attr]
    assert app.get_resource_type("secUser").role_type is None  # type: ignore[union-attr]
    assert app.get_resource_type("appAdminGuide") is None  # 2024 only
    assert _catalog_reads(rest) == 1


def test_a_role_without_permissions_reads_no_catalog(app: UacApp, rest: FakeRest) -> None:
    app.create_role("role-new")
    assert _catalog_reads(rest) == 0


# --- Role permissions ---


def test_valid_role_permissions_are_written(app: UacApp, rest: FakeRest) -> None:
    app.create_role("role-new", permissions=_permissions(device=["read", "update"], srvConn=["create"]))
    app.create_role("role-apps", role_type="globalRole", permissions=_permissions(appConnect=["read"]))

    written = [action.model_dump(mode="json", by_alias=True) for _, body in rest.patch_calls for action in body.actions]
    assert [action["type"] for action in written] == ["domainRole", "globalRole"]
    assert written[0]["permissions"]["byResourceType"]["device"]["verbs"] == ["read", "update"]


def test_unknown_resource_type_is_rejected_before_writing(app: UacApp, rest: FakeRest) -> None:
    with pytest.raises(UacInvalidPermissionsError, match="'appAdminGuide' is not a resource type") as error:
        app.create_role("role-new", role_type="globalRole", permissions=_permissions(appAdminGuide=["read"]))

    assert "drop it silently" in str(error.value)
    assert (error.value.kind, error.value.entity_id) == ("role", "role-new")
    assert isinstance(error.value, ValueError)
    assert rest.patch_calls == []


@pytest.mark.parametrize(
    ("role_type", "verbs", "problem"),
    [
        ("domainRole", {"srvConn": ["read"]}, "'srvConn' (Connection) offers update, create, not read"),
        ("domainRole", {"device": ["fly"]}, "not fly"),
        ("domainRole", {"appConnect": ["read"]}, "domain mode 'global': only a globalRole can hold it"),
        ("globalRole", {"device": ["read"]}, "domain mode 'normal': only a domainRole can hold it"),
        ("domainRole", {"secUser": ["read"]}, "domain mode 'fixed': no role can hold it"),
        ("superRole", {}, "role type 'superRole' is unknown"),
    ],
)
def test_role_permissions_must_fit_the_catalog(
    app: UacApp, rest: FakeRest, role_type: str, verbs: dict[str, list[str]], problem: str
) -> None:
    with pytest.raises(UacInvalidPermissionsError) as error:
        app.create_role("role-new", role_type=role_type, permissions=_permissions(**verbs))  # type: ignore[arg-type]

    assert any(problem in entry for entry in error.value.problems), error.value.problems
    assert rest.patch_calls == []


def test_every_problem_is_reported_at_once(app: UacApp) -> None:
    with pytest.raises(UacInvalidPermissionsError) as error:
        app.create_role("role-new", permissions=_permissions(appAdminGuide=["read"], srvConn=["read"]))
    assert len(error.value.problems) == 2


def test_server_version_is_named_in_the_message(app: UacApp, rest: FakeRest) -> None:
    app._uac_api.vip_connector.videoipath_version = "2025.4.27"  # type: ignore[attr-defined]
    with pytest.raises(UacInvalidPermissionsError, match="not valid on VideoIPath 2025.4.27") as error:
        app.create_role("role-new", permissions=_permissions(filter=["read"]))  # 2026 only
    assert error.value.server_version == "2025.4.27"


def test_unchanged_outdated_entries_do_not_block_an_update(app: UacApp, rest: FakeRest) -> None:
    # e.g. a role that still holds a 2024 type after a server upgrade
    rest.role("role-read")["permissions"]["byResourceType"]["uploadedResources"] = {"verbs": ["read"], "inherited": []}
    role = app.get_role("role-read")
    assert role is not None

    role.description = "renamed"
    app.update(role)

    permissions = role.permissions
    permissions.by_resource_type["profile"] = UacPermissionRule(verbs=["read"])
    app.update_role(role, permissions=permissions)
    assert set(rest.role("role-read")["permissions"]["byResourceType"]) == {"device", "profile", "uploadedResources"}

    permissions.by_resource_type["deviceMatrix"] = UacPermissionRule(verbs=["fly"])
    with pytest.raises(UacInvalidPermissionsError, match="deviceMatrix") as error:
        app.update_role(role, permissions=permissions)
    assert len(error.value.problems) == 1  # the kept 'uploadedResources' entry is not reported


def test_changing_the_role_type_rechecks_every_entry(app: UacApp, rest: FakeRest) -> None:
    role = app.get_role("role-read")
    assert role is not None

    with pytest.raises(UacInvalidPermissionsError, match="'device' .* only a domainRole"):
        app.update_role(role, role_type="globalRole")

    role.type = "globalRole"
    with pytest.raises(UacInvalidPermissionsError):
        app.update(role)
    assert rest.patch_calls == []


def test_setter_edits_are_checked_before_anything_is_staged(app: UacApp) -> None:
    role = app.get_role("role-read")
    domain = app.find_domain_by_name("domain-a")
    assert role is not None and domain is not None
    domain.description = "staged"
    role.permissions = _permissions(appAdminGuide=["read"])

    transaction = app.transaction()
    with pytest.raises(UacInvalidPermissionsError):
        transaction.update([domain, role])

    assert transaction.staged == []
    assert (domain.description, role.permissions) == ("staged", _permissions(appAdminGuide=["read"]))


# --- References to roles and templates ---


def test_template_roles_must_exist(app: UacApp, rest: FakeRest) -> None:
    unknown = UacDomainPermissions(home=UacPermissionAssignment(roleIds=["role-read", "operator"]))
    with pytest.raises(UacInvalidPermissionsError, match="role 'operator' does not exist"):
        app.create_permission_template("template-new", permissions=unknown)

    app.create_permission_template(
        "template-new", permissions=UacDomainPermissions(home=UacPermissionAssignment(roleIds=["role-read"]))
    )
    assert len(rest.patch_calls) == 1


def test_template_keeps_a_dangling_role_it_already_references(app: UacApp, rest: FakeRest) -> None:
    rest.payloads["permissionTemplates"]["config"]["security"]["users"]["permissionTemplates"]["_items"][0][
        "domainPermissions"
    ]["global"]["roleIds"] = ["operator"]
    template = app.get_permission_template("template-read")
    assert template is not None

    permissions = template.domain_permissions
    permissions.home.role_ids = []
    app.update_permission_template(template, permissions=permissions)

    permissions.specific["grp:default"] = UacPermissionAssignment(roleIds=["matrix_management"])
    with pytest.raises(UacInvalidPermissionsError, match="role 'matrix_management'") as error:
        app.update_permission_template(template, permissions=permissions)
    assert len(error.value.problems) == 1


def test_user_permission_references_must_exist(app: UacApp, rest: FakeRest) -> None:
    with pytest.raises(UacInvalidPermissionsError, match="permission template 'guest' does not exist"):
        app.create_user(
            "user-new", auth_method=UacAuthMethod.SSO, permissions=UacTemplatePermissions(templateId="guest")
        )
    adhoc = UacAdhocPermissions(permissions=UacDomainPermissions(global_=UacPermissionAssignment(roleIds=["operator"])))
    with pytest.raises(UacInvalidPermissionsError, match="role 'operator'"):
        app.create_user("user-new", auth_method=UacAuthMethod.SSO, permissions=adhoc)
    assert rest.post_calls == []

    user = app.users[0]
    with pytest.raises(UacInvalidPermissionsError):
        app.update_user(user, permissions=UacTemplatePermissions(templateId="guest"))
    app.update_user(user, permissions=UacTemplatePermissions(templateId="template-read"))
    assert rest.post_calls[-1][0].endswith("/updateUser")


# --- Domain memberships ---


def test_a_new_membership_needs_a_resource_type_of_this_server(app: UacApp, rest: FakeRest) -> None:
    resource = app.get_resource("filter", "filter-1")  # 'filter' exists from VideoIPath 2026 on
    with pytest.raises(UacInvalidPermissionsError, match="'filter' is not a resource type"):
        app.set_resource_domains(resource, ["domain-a"])

    resource.domains = ["domain-a"]
    with pytest.raises(UacInvalidPermissionsError):
        app.update(resource)
    assert rest.patch_calls == []

    app.set_resource_domains(app.get_resource("profile", "00000000-0000-4000-8000-0000000000p2"), ["domain-a"])
    assert len(rest.patch_calls) == 1


def test_catalog_views_and_refresh(app: UacApp, rest: FakeRest) -> None:
    assert app.get_resource_types() == app.resource_types
    assert repr(app.get_resource_type("srvConn")) == (
        "UacResourceType(id='srvConn', name='Connection', role_type='domainRole', verbs=['update', 'create'])"
    )

    app.refresh("resource_types")
    assert _catalog_reads(rest) == 2


def test_a_catalog_without_resource_types_is_malformed(app: UacApp, rest: FakeRest) -> None:
    rest.payloads["securityEnums"]["status"]["system"]["enums"]["security"]["resourceType"] = {}
    with pytest.raises(UacMalformedResponseError, match="resourceType"):
        app.get_resource_types()
