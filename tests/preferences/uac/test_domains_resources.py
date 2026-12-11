"""UAC domains and resource domain memberships (what SecurityApp covers on VideoIPath 2024)."""

from __future__ import annotations

import pytest

from videoipath_automation_tool.apps.preferences.uac import (
    UacApp,
    UacCommitConflictError,
    UacCommitError,
    UacDomain,
    UacEntityNotFoundError,
    UacPendingEditsError,
    UacResource,
)
from videoipath_automation_tool.connector.errors import ApiResponseError

from .conftest import FakeRest

DOMAIN_A = "grp:00000000-0000-4000-8000-00000000000a"
DOMAIN_B = "grp:00000000-0000-4000-8000-00000000000b"
PROFILE = "profile:00000000-0000-4000-8000-0000000000p1"


def _patch_paths(rest: FakeRest) -> list[str]:
    return [path.rsplit("/", 1)[-1] for path, _ in rest.patch_calls]


def _actions(rest: FakeRest, index: int = -1) -> list[dict]:
    return [action.model_dump(mode="json", by_alias=True) for action in rest.patch_calls[index][1].actions]


# --- Domain reads ---


def test_domains_are_listed_and_found_by_name(app: UacApp) -> None:
    assert [domain.name for domain in app.domains] == ["Default", "domain-a", "domain-b"]
    domain = app.find_domain_by_name("domain-b")
    assert isinstance(domain, UacDomain)
    assert (domain.id, domain.description) == (DOMAIN_B, "site-a")
    assert app.get_domain(DOMAIN_A) is app.find_domain_by_name("domain-a")
    assert app.get_domain("grp:missing") is None


def test_domain_ids_and_names_are_converted(app: UacApp) -> None:
    domain_b = app.get_domain(DOMAIN_B)
    assert domain_b is not None

    assert app.resolve_domain_ids(["domain-a", "grp:default", domain_b, DOMAIN_A]) == [
        DOMAIN_A,
        "grp:default",
        DOMAIN_B,
    ]
    assert app.get_domain_names([DOMAIN_B, "grp:default"]) == ["domain-b", "Default"]
    with pytest.raises(UacEntityNotFoundError, match="domain 'domain-x'"):
        app.resolve_domain_ids(["domain-x"])
    with pytest.raises(UacEntityNotFoundError):
        app.get_domain_names(["grp:missing"])


def test_ambiguous_domain_name_is_rejected(app: UacApp, rest: FakeRest) -> None:
    rest.domain(DOMAIN_B)["desc"]["label"] = "domain-a"
    app.refresh("domains")

    with pytest.raises(ValueError, match="ambiguous"):
        app.resolve_domain_ids(["domain-a"])
    assert app.resolve_domain_ids([DOMAIN_B]) == [DOMAIN_B]


# --- Domain writes ---


def test_domain_is_created_with_a_server_assigned_id(app: UacApp, rest: FakeRest) -> None:
    result = app.create_domain("domain-c", description="site-c")

    assert result.created_ids == ["grp:new-0"]
    assert _patch_paths(rest) == ["domains"]
    assert _actions(rest) == [{"_action": "add", "desc": {"label": "domain-c", "desc": "site-c"}}]
    created = app.get_domain("grp:new-0")
    assert created is not None
    assert created.name == "domain-c"


def test_domain_setter_edits_are_committed_with_update(app: UacApp, rest: FakeRest) -> None:
    domain = app.find_domain_by_name("domain-a")
    assert domain is not None
    domain.description = "site-a"

    result = app.update(domain)

    assert [(op.kind, op.action, op.changed) for op in result.operations] == [("domain", "update", True)]
    assert rest.domain(DOMAIN_A)["desc"] == {"label": "domain-a", "desc": "site-a"}
    assert domain.description == "site-a"
    assert app.update_domain(domain, description="site-a").unchanged


def test_domain_conflict_aborts_before_writing(app: UacApp, rest: FakeRest) -> None:
    domain = app.find_domain_by_name("domain-a")
    assert domain is not None
    domain.name = "domain-renamed"
    rest.bump(rest.domain(DOMAIN_A), desc={"label": "domain-a", "desc": "changed elsewhere"})

    with pytest.raises(UacCommitConflictError) as raised:
        app.update(domain)

    assert raised.value.conflicts[0].kind == "domain"
    assert rest.patch_calls == []
    assert domain.name == "domain-renamed"  # the edit stays on the object


def test_domain_is_deleted_by_name(app: UacApp, rest: FakeRest) -> None:
    result = app.delete_domain("domain-b")

    assert [(op.action, op.entity_id) for op in result.operations] == [("remove", DOMAIN_B)]
    assert app.get_domain(DOMAIN_B) is None
    assert all(item["_id"] != DOMAIN_B for item in rest._items("domains"))


# --- Resource reads ---


def test_resources_with_memberships_are_listed(app: UacApp) -> None:
    resources = {resource.id: resource for resource in app.resources}

    assert set(resources) == {"device:device1", PROFILE}
    device = resources["device:device1"]
    assert isinstance(device, UacResource)
    assert (device.resource_type, device.resource_id) == ("device", "device1")
    assert device.domains == ["grp:default", DOMAIN_A]
    assert device.domain_names == ["Default", "domain-a"]
    assert app.get_resource("device", "device1") is device


def test_resource_without_memberships_has_no_domains(app: UacApp) -> None:
    resource = app.get_resource("device", "device2")

    assert (resource.id, resource.domains, resource.revision, resource.record) == ("device:device2", [], None, None)


def test_resource_key_is_validated(app: UacApp) -> None:
    with pytest.raises(ValueError):
        app.get_resource("device", "not a device")
    with pytest.raises(ValueError):
        app.get_resource("device:x", "device1")
    with pytest.raises(ValueError):
        app.get_resource("profile", "")


# --- Resource writes ---


def test_first_domain_creates_the_membership(app: UacApp, rest: FakeRest) -> None:
    resource = app.get_resource("device", "device2")

    result = app.set_resource_domains(resource, ["domain-b"])

    assert [(op.kind, op.action, op.entity_id) for op in result.operations] == [("resource", "add", "device:device2")]
    assert _patch_paths(rest) == ["localDomainMemberships"]
    assert _actions(rest) == [{"_action": "add", "_id": "device:device2", "domains": [DOMAIN_B]}]
    assert resource.domains == [DOMAIN_B]
    assert resource.revision is not None


def test_setter_helpers_update_an_existing_membership(app: UacApp, rest: FakeRest) -> None:
    resource = app.get_resource("device", "device1")
    domain_b = app.get_domain(DOMAIN_B)
    assert domain_b is not None

    resource.add_domains([domain_b, "domain-a"])
    resource.remove_domains(["Default"])
    assert resource.domains == [DOMAIN_A, DOMAIN_B]
    result = app.update(resource)

    assert [(op.action, op.changed) for op in result.operations] == [("update", True)]
    action = _actions(rest)[0]
    assert (action["_action"], action["domains"]) == ("update", [DOMAIN_A, DOMAIN_B])
    assert rest.resource("device:device1")["domains"] == [DOMAIN_A, DOMAIN_B]


def test_removing_every_domain_removes_the_membership(app: UacApp, rest: FakeRest) -> None:
    resource = app.get_resource("profile", PROFILE.split(":", 1)[1])

    result = app.set_resource_domains(resource, [])

    assert [(op.action, op.changed) for op in result.operations] == [("remove", True)]
    assert rest.resource(PROFILE) is None
    assert resource.domains == []
    assert resource not in app.resources


def test_no_domains_on_a_resource_without_membership_sends_nothing(app: UacApp, rest: FakeRest) -> None:
    result = app.set_resource_domains(app.get_resource("device", "device2"), [])

    assert [(op.action, op.applied, op.changed) for op in result.operations] == [("update", True, False)]
    assert rest.patch_calls == []


def test_unknown_domain_is_rejected_when_staged(app: UacApp, rest: FakeRest) -> None:
    resource = app.get_resource("device", "device1")

    with pytest.raises(UacEntityNotFoundError):
        resource.domains = ["domain-x"]
    with pytest.raises(TypeError):
        app.transaction().set_resource_domains(resource, "domain-a")
    assert resource.domains == ["grp:default", DOMAIN_A]
    assert rest.patch_calls == []


def test_membership_created_concurrently_is_a_conflict(app: UacApp, rest: FakeRest) -> None:
    resource = app.get_resource("device", "device2")
    resource.domains = ["domain-a"]
    rest.add_resource("device:device2", ["grp:default"])

    with pytest.raises(UacCommitConflictError) as raised:
        app.update(resource)

    conflict = raised.value.conflicts[0]
    assert (conflict.kind, conflict.entity_id, conflict.field_diffs) == (
        "resource",
        "device:device2",
        {"__exists__": (False, True)},
    )
    assert rest.patch_calls == []
    assert resource.domains == [DOMAIN_A]


def test_rebase_moves_a_resource_edit_onto_a_concurrent_change(app: UacApp, rest: FakeRest) -> None:
    resource = app.get_resource("device", "device1")
    rest.bump(rest.resource("device:device1"), domains=["grp:default"])

    with app.transaction() as transaction:
        transaction.set_resource_domains(resource, ["domain-b"])
        with pytest.raises(UacCommitConflictError):
            transaction.commit()
        transaction.rebase()
        result = transaction.commit()

    assert [op.action for op in result.operations] == ["update"]
    assert rest.resource("device:device1")["domains"] == [DOMAIN_B]


def test_partial_commit_keeps_the_failed_resource_edit(app: UacApp, rest: FakeRest) -> None:
    resource = app.get_resource("device", "device1")
    resource.domains = ["domain-b"]
    domain = app.find_domain_by_name("domain-a")
    assert domain is not None
    domain.description = "site-a"
    original_patch = rest.patch

    def fail_memberships(path: str, body: object, **kwargs: object) -> object:
        if path.endswith("/localDomainMemberships"):
            raise ApiResponseError(path, "SERVER_ERROR", ["Synthetic write failure"])
        return original_patch(path, body, **kwargs)

    rest.patch = fail_memberships  # type: ignore[method-assign]

    with pytest.raises(UacCommitError) as raised:
        app.update([resource, domain])

    assert raised.value.partial
    assert [(op.kind, op.applied) for op in raised.value.result.operations] == [("resource", False), ("domain", True)]
    assert resource.domains == [DOMAIN_B]  # failed edit stays staged on the object
    assert domain.description == "site-a"
    rest.patch = original_patch  # type: ignore[method-assign]
    assert app.update(resource).ok


def test_refresh_refuses_while_resource_edits_are_pending(app: UacApp) -> None:
    app.get_resource("device", "device1").domains = ["domain-b"]

    with pytest.raises(UacPendingEditsError):
        app.refresh("resources")
    app.refresh("resources", discard_pending=True)
    assert app.get_resource("device", "device1").domains == ["grp:default", DOMAIN_A]


def test_references_are_written_before_a_domain_is_removed(app: UacApp, rest: FakeRest) -> None:
    with app.transaction() as transaction:
        transaction.delete_domain("domain-a")
        transaction.set_resource_domains(app.get_resource("device", "device1"), ["grp:default"])
        transaction.update_permission_template("template-read", description="no domain-a")
        transaction.create_role("role-new")
        transaction.commit()

    assert _patch_paths(rest) == ["localDomainMemberships", "permissionTemplates", "roles", "domains"]


def test_create_on_a_fresh_app_keeps_the_whole_collection(app: UacApp) -> None:
    """A section that was never loaded is read in full later, not just the entities just written."""
    app.create_domain("domain-c")
    app.create_role("role-c")

    assert [domain.name for domain in app.domains] == ["Default", "domain-a", "domain-b", "domain-c"]
    assert [role.name for role in app.roles] == ["Read Access", "role-c"]
