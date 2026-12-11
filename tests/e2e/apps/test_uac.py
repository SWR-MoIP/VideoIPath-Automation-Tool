"""Focused UAC (System Preferences > User Access Control) suite: reads, writes, conflicts, partial commits.

Every entity this suite creates has a unique ``E2E-`` name and is removed by the test itself; the
session-start sweep removes leftovers of an aborted run. Existing users, roles and templates are
only read, never changed.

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
    UacPermissionAssignment,
    UacTemplatePermissions,
)
from videoipath_automation_tool.apps.videoipath_app import VideoIPathApp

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
