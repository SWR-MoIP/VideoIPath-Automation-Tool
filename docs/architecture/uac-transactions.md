# UAC transaction semantics

`app.preferences.uac` manages users, roles and permission templates (System Preferences >
User Access Control). Security domains belong to the Security app (`app.security.domains`);
UAC only references them by id, for example as a user's home domain or in domain permissions.

The UAC app is in **beta**: creating it emits a `UserWarning` and a log warning.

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

Keyword operations stage changes without touching the objects:

```python
with uac.transaction() as transaction:
    transaction.create_user("example-user", auth_method=UacAuthMethod.SSO, full_name="Example User")
    transaction.create_user("local-user", password="test-password")  # local users need a password
    transaction.update_role("role-id", description="Updated description")
    transaction.commit()
```

`uac.refresh()` reloads the loaded sections. Like Inspect, it refuses while setter edits are
pending (`UacPendingEditsError`). Commit them first, or pass `discard_pending=True`.

## Conflicts are checked before anything is written

`commit()` first re-reads every staged user, role and permission template from the server and
compares it with the state it was staged from. If any of them changed, the whole commit is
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
UI preferences, derived permission info) are not compared.

## Writes are not atomic: partial commits

VideoIPath has no transaction across UAC entities:

- Users: `userman/addUser`, `updateUser` and `deleteUser` accept one user each, so every user
  operation is its own request. A failed user operation does not stop the following ones.
- Roles and permission templates: all staged operations of one collection are sent as a single
  strict REST PATCH (`/rest/v2/data/config/security/users/roles`,
  `/rest/v2/data/config/security/users/permissionTemplates`).

Writes run in this order: users, permission templates, roles. A commit can therefore be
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
entities; role and permission-template ids are assigned by the server.

After the writes the affected objects are re-read. If that re-read fails, the commit still
succeeds; the errors are in `result.refresh_errors` and the section reloads on its next access.

## Convenience methods

`create_user()`, `update_role()`, `delete_permission_template()` and the other keyword methods
on `uac` stage one operation and commit it right away. They return the `UacCommitResult` and
raise `UacCommitConflictError` or `UacCommitError` exactly like `transaction.commit()`.

All UAC errors derive from `UacError`.
