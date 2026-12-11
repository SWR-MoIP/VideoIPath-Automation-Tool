"""Focused UAC (Settings > User and Access Control) suite: reads, writes, conflicts, partial commits.

Every entity this suite creates has a unique ``E2E-`` name and is removed by the test itself; the
session-start sweep removes leftovers of an aborted run. Existing users, roles, templates and
domains are only read, never changed; memberships are only set on ``inventory_device`` devices.

Run with::

    poetry run test-e2e
"""

from __future__ import annotations

import pytest

from videoipath_automation_tool.apps.preferences.uac import (
    UacApiUserWrite,
    UacAuthMethod,
    UacCommitConflictError,
    UacCommitError,
    UacDomainPermissions,
    UacInvalidPermissionsError,
    UacPermissionAssignment,
    UacPermissionRule,
    UacRolePermissions,
    UacTemplatePermissions,
)
from videoipath_automation_tool.apps.videoipath_app import VideoIPathApp
from videoipath_automation_tool.connector.models.request_rest_v2 import Action, RequestV2Patch

from ..helpers import unique_name

pytestmark = pytest.mark.e2e


def test_reads_every_section(app: VideoIPathApp) -> None:
    uac = app.preferences.uac
    uac.refresh(discard_pending=True)

    assert uac.users, "a live server always has at least one user"
    assert all(user.name for user in uac.users)
    assert isinstance(uac.roles, list)
    assert isinstance(uac.permission_templates, list)
    assert isinstance(uac.ldap_servers, list)
    assert uac.find_domain_by_name("Default") is uac.get_domain("grp:default")
    assert all(resource.domains for resource in uac.resources)
    assert uac.password_policy.min_length >= 0

    user = uac.users[0]
    assert uac.get_users(detail=True)
    assert uac.get_user(user.id) is user


def test_role_and_template_round_trip(app: VideoIPathApp) -> None:
    uac = app.preferences.uac
    role_name, template_name = unique_name("role"), unique_name("template")

    role_id = uac.create_role(role_name, description="E2E role").created_ids[0]
    role = uac.get_role(role_id)
    assert role is not None and role.name == role_name

    role.description = "E2E role, updated"
    assert uac.update(role).operations[0].changed is True
    assert uac.update_role(role, description=role.description).unchanged  # server reports a no-op

    permissions = UacDomainPermissions(home=UacPermissionAssignment(roleIds=[role_id]))
    template_id = uac.create_permission_template(template_name, permissions=permissions).created_ids[0]
    template = uac.get_permission_template(template_id)
    assert template is not None and template.domain_permissions.home.role_ids == [role_id]

    with uac.transaction() as transaction:
        transaction.delete_permission_template(template)
        transaction.delete_role(role)
        transaction.commit()
    assert uac.get_permission_template(template_id) is None
    assert uac.get_role(role_id) is None


def test_role_permissions_follow_the_server_catalog(app: VideoIPathApp) -> None:
    """Resource types differ between VideoIPath versions; the server drops unknown ones silently.

    UAC reads the catalog from the server and checks permissions against it before writing.
    """
    uac = app.preferences.uac
    uac.refresh("resource_types")
    types = {resource_type.id: resource_type for resource_type in uac.resource_types}
    assert {type_id for role in uac.roles for type_id in role.permissions.by_resource_type} <= set(types)

    domain_type = next(t for t in types.values() if t.role_type == "domainRole" and "read" in t.verbs)
    global_type = next(t for t in types.values() if t.role_type == "globalRole")
    granted = UacRolePermissions(byResourceType={domain_type.id: UacPermissionRule(verbs=list(domain_type.verbs))})
    role_id = uac.create_role(unique_name("role"), permissions=granted).created_ids[0]
    role = uac.get_role(role_id)
    assert role is not None
    try:
        assert set(role.permissions.by_resource_type[domain_type.id].verbs) == set(domain_type.verbs)

        unknown = UacRolePermissions(byResourceType={"E2EnoSuchType": UacPermissionRule(verbs=["read"])})
        with pytest.raises(UacInvalidPermissionsError, match="not a resource type"):
            uac.update_role(role, permissions=unknown)
        wrong_role_type = UacRolePermissions(byResourceType={global_type.id: UacPermissionRule(verbs=["read"])})
        with pytest.raises(UacInvalidPermissionsError, match="only a globalRole"):
            uac.update_role(role, permissions=wrong_role_type)
        missing_role = UacDomainPermissions(home=UacPermissionAssignment(roleIds=["E2E-no-such-role"]))
        with pytest.raises(UacInvalidPermissionsError, match="role 'E2E-no-such-role' does not exist"):
            uac.create_permission_template(unique_name("template"), permissions=missing_role)

        uac.refresh("roles")
        assert set(role.permissions.by_resource_type) == {domain_type.id}  # nothing was written
    finally:
        uac.delete_role(role, check_conflicts=False)


def test_user_round_trip_with_conflict_and_rebase(app: VideoIPathApp) -> None:
    uac = app.preferences.uac
    user_name = unique_name("user")
    template_id = uac.permission_templates[0].id if uac.permission_templates else None
    permissions = UacTemplatePermissions(templateId=template_id) if template_id else None

    uac.create_user(user_name, auth_method=UacAuthMethod.SSO, full_name="E2E User", permissions=permissions)
    user = uac.find_user_by_name(user_name)
    assert user is not None
    try:
        transaction = uac.transaction().update_user(user, full_name="E2E User, staged")
        record = user.record
        uac._uac_api.update_user(record.name, record.revision, UacApiUserWrite(description="concurrent edit"))

        with pytest.raises(UacCommitConflictError) as error:
            transaction.commit()
        assert "description" in error.value.conflicts[0].field_diffs

        transaction.rebase().commit()
        assert user.full_name == "E2E User, staged"
        assert user.description == "concurrent edit"
    finally:
        uac.delete_user(user, check_conflicts=False)
    assert uac.find_user_by_name(user_name) is None


def test_partial_commit_reports_applied_and_failed_operations(app: VideoIPathApp) -> None:
    uac = app.preferences.uac
    existing_user = uac.users[0].name
    role_name = unique_name("role")

    transaction = uac.transaction()
    transaction.create_user(existing_user, auth_method=UacAuthMethod.SSO)  # rejected: the name exists
    transaction.create_role(role_name)

    with pytest.raises(UacCommitError) as error:
        transaction.commit()

    try:
        assert error.value.partial is True
        assert [op.entity_id for op in error.value.failed] == [existing_user]
        assert transaction.staged == [("user", "add", existing_user)]
    finally:
        transaction.discard()
        created = uac.find_role_by_name(role_name)
        if created is not None:
            uac.delete_role(created, check_conflicts=False)


def test_domain_and_resource_round_trip(app: VideoIPathApp, inventory_device: str) -> None:
    """What SecurityApp does on 2024, through UAC: create a domain, assign it, unassign + delete it."""
    device_id = inventory_device
    uac = app.preferences.uac
    domain_name = unique_name("domain")

    domain_id = uac.create_domain(domain_name, description="E2E domain").created_ids[0]
    assert domain_id.startswith("grp:")

    uac.refresh("resources", discard_pending=True)  # the snapshot predates the new device
    resource = uac.get_resource("device", device_id)
    assert resource.domains == ["grp:default"]  # VideoIPath puts a new device into the Default domain
    cleared = uac.set_resource_domains(resource, [])
    assert [operation.action for operation in cleared.operations] == ["remove"]
    assert resource.domains == [] and resource.revision is None

    first = uac.set_resource_domains(resource, [domain_name])
    assert [operation.action for operation in first.operations] == ["add"]

    resource.add_domains(["Default"])
    assert uac.update(resource).operations[0].action == "update"
    uac.refresh("resources")
    resource = uac.get_resource("device", device_id)
    assert resource.domain_names == [domain_name, "Default"]
    assert resource in uac.resources

    # One commit: the membership is written before the domain it references is removed.
    with uac.transaction() as transaction:
        transaction.set_resource_domains(resource, [])
        transaction.delete_domain(domain_id)
        result = transaction.commit()

    assert [(operation.kind, operation.action) for operation in result.operations] == [
        ("resource", "remove"),
        ("domain", "remove"),
    ]
    uac.refresh(discard_pending=True)
    assert uac.get_resource("device", device_id).domains == []
    assert uac.get_domain(domain_id) is None


def test_resource_membership_created_elsewhere_is_a_conflict(app: VideoIPathApp, inventory_device: str) -> None:
    device_id = inventory_device
    uac = app.preferences.uac
    uac.refresh(discard_pending=True)
    resource = uac.get_resource("device", device_id)
    uac.set_resource_domains(resource, [])  # a new device starts in the Default domain
    resource.domains = ["Default"]

    # Another client assigns a domain first (raw API, bypassing this snapshot).
    request = RequestV2Patch(actions=[Action(_action="add", _id=resource.id, domains=["grp:default"])])
    app._videoipath_connector.rest.patch("/rest/v2/data/config/domainman/localDomainMemberships", request)

    with pytest.raises(UacCommitConflictError) as raised:
        uac.update(resource)
    assert raised.value.conflicts[0].field_diffs == {"__exists__": (False, True)}

    assert resource.domains == ["grp:default"]  # the edit stays staged
    with uac.transaction() as transaction:
        transaction.set_resource_domains(resource, [])
        transaction.commit(check_conflicts=False)
    uac.refresh("resources", discard_pending=True)
    assert uac.get_resource("device", device_id).revision is None
