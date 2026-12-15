from __future__ import annotations

import pytest

from videoipath_automation_tool.apps.preferences.uac import (
    UacApp,
    UacAuthMethod,
    UacCommitConflictError,
    UacCommitError,
    UacEntityNotFoundError,
    UacError,
)
from videoipath_automation_tool.apps.preferences.uac.errors import UacRequestError
from videoipath_automation_tool.connector.errors import ApiResponseError

from .conftest import FakeRest

# --- Staging ---


def test_staging_sends_no_write(app: UacApp, rest: FakeRest) -> None:
    transaction = app.transaction()

    transaction.create_user("user-c", password="test-password")
    transaction.update_role("role-read", description="Updated role")

    assert transaction.staged == [("user", "add", "user-c"), ("role", "update", "role-read")]
    assert rest.post_calls == []
    assert rest.patch_calls == []


def test_local_user_requires_a_password(app: UacApp) -> None:
    with pytest.raises(ValueError, match="password is required"):
        app.transaction().create_user("user-c")
    with pytest.raises(ValueError, match="password is required"):
        app.transaction().create_user("user-c", auth_method=UacAuthMethod.LOCAL, password="")


def test_sso_user_is_created_with_an_empty_password(app: UacApp, rest: FakeRest) -> None:
    result = app.create_user("user-sso", auth_method=UacAuthMethod.SSO, admin=True)

    assert result.created_ids == ["user-sso"]
    assert rest.post_calls[0][1]["value"]["password"] == ""
    assert rest.post_calls[0][1]["value"]["isAdmin"] is True


def test_invalid_setter_edits_are_rejected_when_staged(app: UacApp, rest: FakeRest) -> None:
    user = app.get_user("user-a")
    assert user is not None
    user.auth_method = "kerberos"  # type: ignore[assignment]

    with pytest.raises(ValueError, match="authMethod"):
        app.transaction().update(user)
    assert rest.post_calls == []


def test_create_only_transaction_reads_nothing_before_writing(app: UacApp, rest: FakeRest) -> None:
    with app.transaction() as transaction:
        transaction.create_user("user-c", password="test-password")
        transaction.create_role("Synthetic Role")
        result = transaction.commit()

    assert result.created_ids == ["user-c", "roles-new-0"]
    assert rest.get_calls == []  # nothing was loaded, so nothing needs a refresh either
    assert "user-c" in [user.name for user in app.users]


def test_create_refreshes_only_the_new_entity_of_a_loaded_section(app: UacApp, rest: FakeRest) -> None:
    assert app.roles
    rest.get_calls.clear()

    result = app.create_role("Synthetic Role")

    assert rest.get_calls == ["/rest/v2/data/config/security/users/roles/* where _id='roles-new-0' /**"]
    assert [role.id for role in app.roles] == ["role-read", *result.created_ids]


# --- Setter edits ---


def test_update_flushes_setter_edits_of_several_objects(app: UacApp, rest: FakeRest) -> None:
    user = app.get_user("user-a")
    role = app.get_role("role-read")
    assert user is not None and role is not None
    user.active = False
    role.description = "Updated role"

    with app.transaction() as transaction:
        transaction.update([user, role])
        result = transaction.commit()

    assert [(op.kind, op.entity_id, op.changed) for op in result.operations] == [
        ("user", "user-a", True),
        ("role", "role-read", True),
    ]
    assert rest.post_calls[0][1]["value"] == {"active": False}
    assert rest.patch_calls[0][1].actions[0].desc == {"label": "Read Access", "desc": "Updated role"}
    assert transaction.staged == []
    assert user.active is False and role.description == "Updated role"
    assert app._get_snapshot().pending_keys == []


def test_skeleton_user_is_compared_with_its_full_record(app: UacApp, rest: FakeRest) -> None:
    rest.user("user-a")["appPrefs"] = {"theme": "dark"}
    rest.user("user-a")["ldapServers"] = {"all": False, "servers": ["ldap-a"]}
    user = app.get_user("user-a")  # skeleton: no ldapServers / appPrefs
    assert user is not None

    user.full_name = "Updated User A"
    result = app.update(user)

    assert result.ok
    assert user.ldap_servers.servers == ["ldap-a"]


def test_skeleton_user_round_trips_complete_ldap_selection(app: UacApp, rest: FakeRest) -> None:
    rest.user("user-a")["ldapServers"] = {"all": False, "servers": ["ldap-a"]}
    user = app.get_user("user-a")
    assert user is not None
    selection = user.ldap_servers
    selection.servers.append("ldap-b")
    user.ldap_servers = selection

    app.update(user)

    assert rest.post_calls[0][1]["value"] == {"ldapServers": {"all": False, "servers": ["ldap-a", "ldap-b"]}}


def test_repeated_updates_of_one_object_are_merged(app: UacApp, rest: FakeRest) -> None:
    user = app.get_user("user-a")
    assert user is not None

    with app.transaction() as transaction:
        transaction.update_user(user, active=False)
        user.description = "Updated later"
        transaction.update(user)
        transaction.commit()

    assert rest.post_calls[0][1]["value"] == {"active": False, "description": "Updated later"}


# --- Conflicts: checked before anything is written ---


def test_change_made_before_staging_is_not_a_conflict(app: UacApp, rest: FakeRest) -> None:
    user = app.get_user("user-a")  # skeleton view
    assert user is not None
    user.active = False
    rest.bump(rest.user("user-a"), email="changed@example.invalid")

    assert app.update(user).ok  # staging read the full, current record as the baseline
    assert rest.user("user-a")["email"] == "changed@example.invalid"


def test_conflict_aborts_the_whole_commit(app: UacApp, rest: FakeRest) -> None:
    transaction = app.transaction()
    transaction.update_user("user-a", full_name="Updated User A")
    transaction.update_role("role-read", description="Updated role")
    transaction.create_user("user-c", password="test-password")
    rest.bump(rest.user("user-a"), email="changed@example.invalid")

    with pytest.raises(UacCommitConflictError) as error:
        transaction.commit()

    assert isinstance(error.value, UacError)
    conflict = error.value.conflicts[0]
    assert (conflict.entity_id, conflict.kind) == ("user-a", "user")
    assert conflict.field_diffs == {"email": ("user-a@example.invalid", "changed@example.invalid")}
    assert rest.post_calls == [] and rest.patch_calls == []
    assert len(transaction) == 3


def test_rebase_moves_staged_changes_onto_the_current_state(app: UacApp, rest: FakeRest) -> None:
    transaction = app.transaction()
    transaction.update_user("user-a", full_name="Updated User A")
    rest.bump(rest.user("user-a"), email="changed@example.invalid")
    with pytest.raises(UacCommitConflictError):
        transaction.commit()

    result = transaction.rebase().commit()

    assert result.ok
    assert rest.user("user-a")["email"] == "changed@example.invalid"
    assert rest.user("user-a")["fullName"] == "Updated User A"


def test_commit_without_conflict_check_overwrites_staged_fields_only(app: UacApp, rest: FakeRest) -> None:
    transaction = app.transaction().update_user("user-a", full_name="Updated User A")
    rest.bump(rest.user("user-a"), email="changed@example.invalid")
    current_revision = rest.user("user-a")["_rev"]

    transaction.commit(check_conflicts=False)

    assert rest.post_calls[0][1]["rev"] == current_revision
    assert rest.post_calls[0][1]["value"] == {"fullName": "Updated User A"}
    assert rest.user("user-a")["email"] == "changed@example.invalid"


def test_deleted_entity_is_reported_as_a_conflict(app: UacApp, rest: FakeRest, uac_payloads: dict) -> None:
    transaction = app.transaction().delete_role("role-read")
    uac_payloads["roles"]["config"]["security"]["users"]["roles"]["_items"].clear()

    with pytest.raises(UacCommitConflictError) as error:
        transaction.commit()

    assert error.value.conflicts[0].field_diffs == {"__exists__": (True, False)}


def test_failed_setter_commit_keeps_the_edit_and_a_retry_succeeds(app: UacApp, rest: FakeRest) -> None:
    app.get_users(detail=True)
    user = app.get_user("user-a")
    assert user is not None
    user.active = False
    rest.bump(rest.user("user-a"), email="changed@example.invalid")

    with pytest.raises(UacCommitConflictError):
        app.update(user)

    assert user.active is False
    assert user.email == "changed@example.invalid"  # the conflict check refreshed the view
    assert app.update(user).ok
    assert rest.user("user-a")["active"] is False


def test_context_manager_discards_on_error_but_keeps_setter_edits(app: UacApp, rest: FakeRest) -> None:
    app.get_users(detail=True)
    user = app.get_user("user-a")
    assert user is not None
    user.active = False
    rest.bump(rest.user("user-a"), email="changed@example.invalid")

    with pytest.raises(UacCommitConflictError), app.transaction() as transaction:
        transaction.update(user)
        transaction.commit()

    with pytest.raises(RuntimeError, match="discarded"):
        transaction.commit()
    assert user.active is False


# --- Partial results: writes are not atomic ---


def test_partial_failure_raises_with_every_outcome_and_keeps_failed_operations(app: UacApp, rest: FakeRest) -> None:
    rest.fail_user["user-d"] = UacRequestError("Synthetic write failure")
    transaction = app.transaction()
    for name in ("user-c", "user-d", "user-e"):
        transaction.create_user(name, password="test-password")

    with pytest.raises(UacCommitError) as error:
        transaction.commit()

    failure = error.value
    assert failure.partial is True
    assert [op.entity_id for op in failure.applied] == ["user-c", "user-e"]
    assert [(op.entity_id, op.message) for op in failure.failed] == [("user-d", "Synthetic write failure")]
    assert "2 of 3 operation(s) applied, 1 failed" in str(failure)
    assert "add user 'user-d': Synthetic write failure" in str(failure)
    assert isinstance(failure.__cause__, UacRequestError)
    assert transaction.staged == [("user", "add", "user-d")]

    del rest.fail_user["user-d"]
    result = transaction.commit()

    assert result.created_ids == ["user-d"]
    assert [data["key"] for _, data in rest.post_calls] == ["user-c", "user-d", "user-e", "user-d"]


def test_failure_of_every_operation_is_not_partial(app: UacApp, rest: FakeRest) -> None:
    rest.fail_patch = ApiResponseError("/roles", "SERVER_ERROR", ["Synthetic PATCH failure"])
    transaction = app.transaction()
    transaction.update_role("role-read", description="Updated role")
    transaction.create_role("Synthetic Role")

    with pytest.raises(UacCommitError, match="UAC commit failed: 0 of 2") as error:
        transaction.commit()

    assert error.value.partial is False
    assert [op.message for op in error.value.failed] == ["Synthetic PATCH failure"] * 2


def test_failed_collection_does_not_undo_applied_users(app: UacApp, rest: FakeRest) -> None:
    rest.fail_patch = ApiResponseError("/roles", "SERVER_ERROR", ["Synthetic PATCH failure"])
    transaction = app.transaction()
    transaction.update_user("user-a", full_name="Updated User A")
    transaction.update_role("role-read", description="Updated role")

    with pytest.raises(UacCommitError) as error:
        transaction.commit()

    assert error.value.partial is True
    assert error.value.result.applied_ids == ["user-a"]
    assert error.value.result.failed_ids == ["role-read"]
    assert transaction.staged == [("role", "update", "role-read")]


def test_failed_setter_edit_stays_on_the_object(app: UacApp, rest: FakeRest) -> None:
    user = app.get_user("user-a")
    assert user is not None
    user.active = False
    rest.fail_user["user-a"] = UacRequestError("Synthetic write failure")

    with pytest.raises(UacCommitError):
        app.update(user)

    assert user.active is False
    del rest.fail_user["user-a"]
    assert app.update(user).ok
    assert app._get_snapshot().pending_keys == []


def test_server_revision_rejection_is_a_per_operation_conflict(app: UacApp, rest: FakeRest) -> None:
    transaction = app.transaction().update_user("user-a", full_name="Updated User A")
    transaction.create_user("user-c", password="test-password")

    def concurrent_edit_before_first_write() -> None:
        if len(rest.post_calls) == 1:
            rest.bump(rest.user("user-a"))

    rest.before_write = concurrent_edit_before_first_write

    with pytest.raises(UacCommitError) as error:
        transaction.commit()

    assert isinstance(error.value.failed[0].error, UacCommitConflictError)
    assert error.value.result.applied_ids == ["user-c"]


def test_entity_deleted_during_commit_without_check_fails_that_operation(
    app: UacApp, rest: FakeRest, uac_payloads: dict
) -> None:
    transaction = app.transaction().update_role("role-read", description="Updated role")
    uac_payloads["roles"]["config"]["security"]["users"]["roles"]["_items"].clear()

    with pytest.raises(UacCommitError) as error:
        transaction.commit(check_conflicts=False)

    assert isinstance(error.value.failed[0].error, UacEntityNotFoundError)
    assert rest.patch_calls == []


# --- PATCH results ---


def test_unchanged_update_is_applied_not_failed(app: UacApp, rest: FakeRest) -> None:
    role = app.get_role("role-read")
    assert role is not None

    result = app.update_role(role, description=role.description)

    assert result.ok
    assert result.unchanged == result.operations
    assert result.operations[0].changed is False


def test_collection_operations_go_in_one_strict_patch(app: UacApp, rest: FakeRest) -> None:
    with app.transaction() as transaction:
        transaction.update_role("role-read", description="Updated role")
        transaction.create_role("Synthetic Role")
        transaction.commit()

    assert len(rest.patch_calls) == 1
    path, request = rest.patch_calls[0]
    assert path.endswith("/config/security/users/roles")
    assert request.mode == "strict"
    assert [action.action for action in request.actions] == ["update", "add"]


def test_item_level_patch_failure_fails_only_that_operation(app: UacApp, rest: FakeRest) -> None:
    rest.patch_res[1] = ("failed", "Synthetic item failure")
    transaction = app.transaction()
    transaction.update_role("role-read", description="Updated role")
    transaction.create_role("Synthetic Role")

    with pytest.raises(UacCommitError) as error:
        transaction.commit()

    assert error.value.result.applied_ids == ["role-read"]
    assert [op.message for op in error.value.failed] == ["Synthetic item failure"]


def test_writes_run_users_then_templates_then_roles(app: UacApp, rest: FakeRest) -> None:
    writes: list[tuple[int, int]] = []  # (user actions, PATCHes) sent so far, at each write
    rest.before_write = lambda: writes.append((len(rest.post_calls), len(rest.patch_calls)))

    with app.transaction() as transaction:
        transaction.delete_role("role-read")
        transaction.delete_permission_template("template-read")
        transaction.delete_user("user-b")
        transaction.commit()

    assert writes == [(1, 0), (1, 1), (1, 2)]
    assert [path.rsplit("/", 1)[-1] for path, _ in rest.patch_calls] == ["permissionTemplates", "roles"]


# --- After the commit ---


def test_commit_refreshes_and_removes_affected_objects(app: UacApp, rest: FakeRest) -> None:
    user = app.get_user("user-a")
    assert user is not None

    with app.transaction() as transaction:
        transaction.update_user(user, full_name="Updated User A")
        transaction.delete_user("user-b")
        transaction.create_role("Synthetic Role")
        transaction.commit()

    assert user.revision == rest.user("user-a")["_rev"]
    assert app.get_user("user-b") is None
    created = app.get_role("roles-new-0")
    assert created is not None and created.name == "Synthetic Role"


def test_refresh_failure_after_writing_does_not_fail_the_commit(app: UacApp, rest: FakeRest) -> None:
    app.get_user("user-a")
    rest.before_write = lambda: setattr(rest, "fail_get", "/userman/users/")

    result = app.update_user("user-a", full_name="Updated User A")

    assert result.ok
    assert len(result.refresh_errors) == 1


def test_committed_transaction_cannot_be_reused(app: UacApp) -> None:
    transaction = app.transaction().update_role("role-read", description="Updated role")
    transaction.commit()

    with pytest.raises(RuntimeError, match="already committed"):
        transaction.commit()


def test_empty_commit_is_rejected(app: UacApp) -> None:
    with pytest.raises(ValueError, match="Nothing staged"):
        app.transaction().commit()
