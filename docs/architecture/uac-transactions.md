# UAC transaction semantics

Editable UAC domain objects use the same unit-of-work pattern as Inspect. Assigning an
editable property stages a field-level intent on the snapshot and immediately changes what
the held object reports. Call `app.preferences.uac.update()` to auto-commit those edits.

```python
from videoipath_automation_tool.apps.preferences.uac.model import UacAuthMethod

uac = app.preferences.uac
user = uac.find_user_by_name("user-a")
assert user is not None

user.auth_method = UacAuthMethod.LDAP
user.active = False
result = uac.update(user)
```

For a batch, mutate the objects first and flush them with `transaction.update(...)`:

```python
with uac.transaction() as transaction:
    user.full_name = "Updated User"
    role = uac.get_role("role-id")
    assert role is not None
    role.description = "Updated description"

    transaction.update([user, role])
    result = transaction.commit()
    if not result.ok:
        for failure in result.failed:
            print(failure.kind, failure.entity_id, failure.message)
```

Keyword operations remain available as an alternative when no domain-object edit has been
staged:

```python
with uac.transaction() as transaction:
    transaction.create_user(
        "example-user",
        auth_method=UacAuthMethod.SSO,
        full_name="Example User",
    )
    transaction.update_role("role-id", description="Updated description")
    transaction.commit()
```

## Conflict rebase

An open transaction retains failed field-level intents. If `commit()` reports an
`ApiCommitConflictError`, call `transaction.rebase()` to move the staged intents onto fresh
baselines and retry the commit. Fields the caller explicitly changed are retained; unrelated
concurrent fields come from the fresh server state.

```python
user.active = False
transaction = uac.transaction()
transaction.update(user)
result = transaction.commit()
if result.failed:
    transaction.rebase()
    result = transaction.commit()
```

## Users are not atomic

`userman/addUser`, `userman/updateUser`, and `userman/deleteUser` accept one object in
`data`; a captured array request was rejected with `INVALID_REQUEST`. A UAC transaction
therefore sends user operations sequentially:

- Every operation performs an Inspect-style baseline re-fetch and field comparison.
- The fresh `_rev` is used for the final user action.
- A failed user operation is recorded and later user operations are still attempted.
- Successful operations are removed from the retry set; failed operations remain staged.
- There is no rollback across user operations.

This is a **client-side unit of work**, not a database or server transaction. `UacCommitResult`
must be inspected because `commit()` can return a partial result.

## Domains, roles, and permission templates use PATCH batches

Domains, roles, and permission templates use VideoIPath's REST PATCH `actions` format.
Staged operations are grouped into one strict request per collection:

- domains: `/rest/v2/data/config/domainman/domains`
- roles: `/rest/v2/data/config/security/users/roles`
- permission templates: `/rest/v2/data/config/security/users/permissionTemplates`

Within each request, operations are sent together. Any server-level request failure marks the
operations in that collection as failed. A conflict detected during preflight removes only that
operation from the batch, and the remaining actions are still sent.

The captures verify multi-action request shape but not every server-version rollback guarantee.

## Convenience methods

Direct keyword methods such as `create_user()` and `update_role()` remain available. They stage
one operation, commit immediately, and return `UacCommitResult` on success. Like Inspect's
direct write methods, they raise the recorded error when the operation fails. Prefer `update()`
for edits made through domain-object setters.

Use the explicit transaction form when staging multiple changes or when partial failure
reporting is required.
