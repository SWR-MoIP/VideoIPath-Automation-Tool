# UAC transaction semantics

`app.preferences.uac` manages what the VideoIPath settings group "User and Access Control"
holds: users, roles, permission templates, domains and resources (the domain memberships of
devices, profiles, ...), plus read access to LDAP servers and the password policy. Verified
against VideoIPath 2024.4.30, 2025.4.9, 2025.4.27 and 2026.4.2 (the REST endpoints are the same;
on 2024 the UI shows these pages in its Security app).

The UAC app is in **beta**: creating it emits a `UserWarning` and a log warning.

### SecurityApp is deprecated on VideoIPath 2025 and later

Up to VideoIPath 2024 the UI has a separate Security app for domains and resources; from 2025
on, both are part of User and Access Control. The library follows the UI:

- `app.preferences.uac` covers everything `app.security` does (see the mapping below).
- On a 2025 or later server, creating `app.security` emits a `DeprecationWarning`. It keeps
  working unchanged and stays available as long as VideoIPath 2024 is supported.
- On a 2024 server there is no warning, and `app.security` works as before. `app.preferences.uac`
  works on 2024 too.

| `app.security` (2024) | `app.preferences.uac` (2025+) |
|---|---|
| `domains.get_all_domains()`, `list_domain_names()` | `uac.domains`, `[d.name for d in uac.domains]` |
| `domains.get_domain_by_id(id)`, `get_domain_by_name(name)` | `uac.get_domain(id)`, `uac.find_domain_by_name(name)` |
| `domains.create_domain(name, description)`, `add_domain(domain)` | `uac.create_domain(name, description=...)` |
| `domains.update_domain(domain)` | setters + `uac.update(domain)`, or `uac.update_domain(domain, ...)` |
| `domains.remove_domain(domain)` | `uac.delete_domain(domain)` |
| `resources.get_device_memberships(id)`, `get_profile_memberships(id)` | `uac.get_resource("device", id)`, `uac.get_resource("profile", id)` |
| `resources.update_memberships(memberships)` | `resource.domains = [...]` + `uac.update(resource)`, or `uac.set_resource_domains(resource, [...])` |
| `resources.add_domain_by_name_to_membership_object(...)`, `remove_...` | `resource.add_domains([...])`, `resource.remove_domains([...])` |
| `resources.convert_domain_names_to_ids(names)`, `convert_domain_ids_to_names(ids)` | `uac.resolve_domain_ids(names)`, `uac.get_domain_names(ids)` |

Differences: UAC writes go through the same conflict-checked commit as every other UAC change
(below), so they raise `UacCommitConflictError` / `UacCommitError` instead of `ValueError`.
Domain arguments accept ids, names or `UacDomain` objects; an ambiguous name raises
`ValueError`. `create_domain()` does not refuse a name that already exists (the server allows
it); check with `find_domain_by_name()` first if you need unique names.

## Permissions depend on the VideoIPath version

Which resource types a role can grant, and with which verbs, differs between VideoIPath versions.
The server publishes its catalog at `/rest/v2/data/status/system/enums/security`; UAC reads it
from there and exposes it as `uac.resource_types` (`UacResourceType`: `id`, `name`, `category`,
`domain_mode`, `verbs`, `role_type`).

Examples from the verified versions:

| | 2024.4.30 | 2025.4.27 | 2026.4.2 |
|---|---|---|---|
| Apps a global role can grant (`app…`) | 21, e.g. `appAdminGuide`, `appAlarms`, `appTopology` | 8 | 5 (`appInventory`, `appTopology`, `appServiceMonitor` gone) |
| Types a domain role can grant | 12, incl. `uploadedResources` (2024 only) | 12, `CCM` new | 17: adds `filter`, `maintenanceBooking`, `operateComponent`, `alarmOverride`, `endpointGroupSchema` |
| `deviceMatrix` verbs | read, update, create, execute | read, update, create, execute | update |
| Permission rule fields | `verbs`, `inherited` | `verbs`, `inherited` | adds `inheritMode` (`"any"` if not sent) |
| Default roles | incl. `operator` | `matrix_management` instead of `operator` | adds `filters_management`, `panel_management` |

How VideoIPath treats permissions that do not fit (the same on all three versions):

- a verb the type does not offer, or a type the role type cannot hold (a `domainRole` holds types of
  domain mode `normal` / `domainAutomatic`, a `globalRole` those of mode `global`, no role holds
  `fixed` types): rejected with HTTP 422;
- a resource type it does not know: **accepted and silently dropped**, the commit reports success;
- a permission template that references a role that does not exist: stored as is;
- a domain membership of an unknown resource type: rejected with HTTP 400.

UAC therefore checks permissions against the server before it stages them, and raises
`UacInvalidPermissionsError` (a `UacError` and a `ValueError`) listing every problem; nothing is
staged or written. It checks the role permissions of `create_role()` / `update_role()` / role
setters, the role and template references of permission templates and users, and the resource type
of a new domain membership. Entries that are unchanged from the server's record are not checked, so
an unrelated update of a role that still holds an outdated type (e.g. after a server upgrade) works.

```python
device = uac.get_resource_type("device")       # None if this server has no such type
permissions = UacRolePermissions(byResourceType={"device": UacPermissionRule(verbs=["read"])})
uac.create_role("Device readers", permissions=permissions)
```

Values returned by getters (`role.permissions`, `template.domain_permissions`, `resource.domains`,
...) are copies: change them and assign them back to stage the change.

## Editing objects

Editable UAC objects use the same unit-of-work pattern as Inspect. Assigning an editable
property stages a field-level change on the object, and the object reports the new value right
away. `uac.update()` commits those changes.

```python
from videoipath_automation_tool.apps.preferences.uac import UacAuthMethod

uac = app.preferences.uac
user = uac.find_user_by_name("user-a")
assert user is not None

user.auth_method = UacAuthMethod.LDAP
user.active = False
result = uac.update(user)
```

For a batch, change the objects first and flush them into one transaction:

```python
role = uac.get_role("role-id")
assert role is not None
user.full_name = "Updated User"
role.description = "Updated description"

with uac.transaction() as transaction:
    transaction.update([user, role])
    transaction.commit()
```

Domains and resources work the same way. A resource's `domains` are domain ids; the setter,
`add_domains()` and `remove_domains()` also accept names or `UacDomain` objects:

```python
device = uac.get_resource("device", "device1")  # always a view, also without memberships
device.add_domains(["site-a"])
device.remove_domains(["Default"])
uac.update(device)

domain = uac.find_domain_by_name("site-a")
assert domain is not None
domain.description = "Devices at site A"
uac.update(domain)
```

A resource without memberships has no item on the server (`domains == []`, `revision is None`).
Giving it its first domain creates the membership; setting `[]` removes the membership,
because VideoIPath rejects an empty domain set. `uac.resources` lists only resources that have
memberships. Whether the device or profile itself exists is not checked, as in the UI.

Keyword operations stage changes without touching the objects:

```python
with uac.transaction() as transaction:
    transaction.create_user("example-user", auth_method=UacAuthMethod.SSO, full_name="Example User")
    transaction.create_user("local-user", password="test-password")  # local users need a password
    transaction.update_role("role-id", description="Updated description")
    transaction.create_domain("site-d", description="Devices at site D")
    transaction.set_resource_domains(uac.get_resource("profile", "profile-id"), ["site-a"])
    transaction.commit()
```

`uac.refresh()` reloads the loaded sections. Like Inspect, it refuses while setter edits are
pending (`UacPendingEditsError`). Commit them first, or pass `discard_pending=True`.

## Conflicts are checked before anything is written

`commit()` first re-reads every staged user, role, permission template, domain and resource
from the server and compares it with the state it was staged from. If any of them changed, the whole commit is
aborted with `UacCommitConflictError` and **nothing is written**, as in Inspect. Every
conflicting entity is listed in `error.conflicts` with its changed fields.

```python
from videoipath_automation_tool.apps.preferences.uac import UacCommitConflictError

transaction = uac.transaction().update(user)
try:
    transaction.commit()
except UacCommitConflictError as error:
    for conflict in error.conflicts:
        print(conflict.kind, conflict.entity_id, conflict.field_diffs)
    transaction.rebase()  # move the staged changes onto the current server state
    transaction.commit()
```

`rebase()` keeps the staged fields and takes every other field from the server.
`commit(check_conflicts=False)` skips the comparison and writes the staged fields over
concurrent changes (last writer wins).

A user is read as a skeleton (scalar fields plus auth state and permissions) when the user list
loads. Staging an update or removal reads the user's full record first, so the comparison at
commit time always compares full records. Server-maintained fields (revision, auth state,
UI preferences, derived permission info) are not compared. For a resource that had no
memberships when it was staged, a membership created since then is a conflict.

## Writes are not atomic: partial commits

VideoIPath has no transaction across UAC entities:

- Users: `userman/addUser`, `updateUser` and `deleteUser` accept one user each, so every user
  operation is its own request. A failed user operation does not stop the following ones.
- Every other collection: all staged operations of one collection are sent as a single strict
  REST PATCH (`/rest/v2/data/config/domainman/localDomainMemberships`,
  `/rest/v2/data/config/security/users/permissionTemplates`,
  `/rest/v2/data/config/security/users/roles`, `/rest/v2/data/config/domainman/domains`).

Writes run in this order: users, resources, permission templates, roles, domains. Collections
that reference roles or domains are written first, so a role or domain removed in the same
commit is no longer referenced when it is removed. (New roles and domains get server-assigned
ids, so nothing in the same commit can reference them.) A commit can therefore be
**partially applied**, for example 99 of 100 changes. When at least one operation fails,
`commit()` raises `UacCommitError`:

- `error.result.applied` are the operations the server accepted; they are not rolled back.
- `error.result.failed` are the ones it did not, each with `message` and the original `error`
  (for example a `UacCommitConflictError` when the server rejected a stale revision).
- `error.partial` is `True` when some operations were applied.
- Failed operations **stay staged**. Setter edits that were not applied stay on their objects.

```python
from videoipath_automation_tool.apps.preferences.uac import UacCommitError

try:
    result = transaction.commit()
except UacCommitError as error:
    print(error)  # "UAC commit partially applied: 99 of 100 operation(s) applied, 1 failed (...)"
    for failure in error.result.failed:
        print(failure.kind, failure.action, failure.entity_id, failure.message)
    # Fix the cause, then retry exactly the failed operations:
    transaction.rebase()
    result = transaction.commit()
```

When every operation is applied, `commit()` returns a `UacCommitResult` and closes the
transaction. An update the server reports as a no-op (`ignored`, nothing differed) counts as
applied, with `changed=False` (see `result.unchanged`). `created_ids` holds the ids of new
entities; role, permission-template and domain ids are assigned by the server. For a resource,
`action` is what was sent: `add` (first membership), `update` or `remove` (no domains left).

After the writes the affected objects are re-read. If that re-read fails, the commit still
succeeds; the errors are in `result.refresh_errors` and the section reloads on its next access.

## Convenience methods

`create_user()`, `update_role()`, `create_domain()`, `set_resource_domains()` and the other
keyword methods on `uac` stage one operation and commit it right away. They return the `UacCommitResult` and
raise `UacCommitConflictError` or `UacCommitError` exactly like `transaction.commit()`, and
`UacInvalidPermissionsError` before staging (see above).

All UAC errors derive from `UacError`.
