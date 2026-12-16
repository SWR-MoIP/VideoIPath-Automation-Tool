"""Shared UAC test fixtures: anonymized payloads and an in-memory stand-in for the REST connector."""

from __future__ import annotations

import copy
import json
import re
import warnings
from collections.abc import Callable
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from urllib.parse import unquote

import pytest

from videoipath_automation_tool.apps.preferences.uac import UacApp
from videoipath_automation_tool.connector.errors import ApiHttpError, ApiResponseError
from videoipath_automation_tool.utils.cross_app_utils import MAX_QUERY_LENGTH


class FakeRest:
    """In-memory UAC server behind the ``vip_connector.rest`` interface.

    Serves the fixture payloads the way VideoIPath does: the user skeleton projection only carries
    scalar fields plus ``authState`` / ``permissions``, ``where _id=…`` filters select items, user
    actions and PATCH actions check revisions, domains get server-assigned ids, and an empty
    resource membership is rejected. The permission catalog is a trimmed copy of 2025.4.27's.
    Failures can be injected per test.
    """

    def __init__(self, payloads: dict[str, Any]) -> None:
        self.payloads = payloads
        self.get_calls: list[str] = []
        self.raw_get_paths: list[str] = []
        self.post_calls: list[tuple[str, dict[str, Any]]] = []
        self.patch_calls: list[tuple[str, Any]] = []
        self.fail_get: str | None = None
        self.fail_user: dict[str, Exception] = {}
        self.fail_patch: Exception | None = None
        self.patch_res: dict[int, tuple[str, str]] = {}
        self.before_write: Callable[[], None] | None = None
        self._revision = 100

    # --- Connector interface ---

    def get(self, path: str, allow_projection: bool = False, node_check: bool = True, **_: Any) -> SimpleNamespace:
        decoded = unquote(path)
        self.raw_get_paths.append(path)
        self.get_calls.append(decoded)
        assert len(path) <= MAX_QUERY_LENGTH
        assert "/.../" not in decoded or allow_projection
        if self.fail_get is not None and self.fail_get in decoded:
            raise ApiResponseError(path, "SERVER_ERROR", ["Synthetic read failure"])
        if "/passwordPolicy/" in decoded:
            return _response(copy.deepcopy(self.payloads["passwordPolicy"]))
        if "/system/enums/security/" in decoded:
            return _response(copy.deepcopy(self.payloads["securityEnums"]))

        section, keys = _section(decoded)
        items = copy.deepcopy(self._items(section))
        ids = _where_ids(decoded)
        if ids is not None:
            items = [item for item in items if item["_id"] in ids]
            if not items:
                return _response({})  # a filter without matches omits the collection node
        elif section == "users" and "/.../" in decoded:
            items = [_skeleton(item) for item in items]
        return _response(_wrap(keys, items))

    def post(self, path: str, body: Any, **_: Any) -> SimpleNamespace:
        data = copy.deepcopy(body.data)
        self.post_calls.append((path, data))
        if self.before_write is not None:
            self.before_write()
        key = data["key"]
        if key in self.fail_user:
            raise self.fail_user[key]

        users = self._items("users")
        if path.endswith("/addUser"):
            value = {field: entry for field, entry in data["value"].items() if field != "password"}
            users.append({"_id": key, "_rev": self._next_revision(), "name": key, **value})
            return _response(None)

        record = next((user for user in users if user["name"] == key), None)
        if record is None:
            raise _http_error(path, f"User '{key}' doesn't exist")
        if data["rev"] != record["_rev"]:
            raise _http_error(path, f"Update error: Expected revision '{record['_rev']}', got '{data['rev']}'")
        if path.endswith("/updateUser"):
            record.update({field: entry for field, entry in data["value"].items() if field != "password"})
            record["_rev"] = self._next_revision()
        else:
            users.remove(record)
        return _response(None)

    def patch(self, path: str, body: Any, **_: Any) -> SimpleNamespace:
        self.patch_calls.append((path, body))
        if self.before_write is not None:
            self.before_write()
        if self.fail_patch is not None:
            raise self.fail_patch

        section = _PATCH_SECTIONS[path.rsplit("/", 1)[-1]]
        records = self._items(section)
        items = []
        for index, action in enumerate(body.actions):
            values = action.model_dump(mode="json", by_alias=True)
            kind = values.pop("_action")
            item_id, revision, res, msg = values.get("_id", ""), "", "", ""
            record = next((entry for entry in records if entry["_id"] == item_id), None)
            if section == "resources" and kind != "remove" and not values.get("domains"):
                # VideoIPath rejects the whole request (verified 2025.4.9).
                raise _http_error(path, "Cannot update to empty domain set. Remove the key instead.")
            if kind == "add":
                item_id = item_id if section == "resources" else _NEW_IDS[section].format(index=index)
                revision, res = self._next_revision(), "added"
                records[:] = [entry for entry in records if entry["_id"] != item_id]
                records.append({**values, "_id": item_id, "_rev": revision})
            elif record is None:
                res, msg = "failed", f"Entry '{item_id}' doesn't exist"
            elif values.get("_rev") != record["_rev"]:
                res, msg = "failed", f"Expected revision '{record['_rev']}', got '{values.get('_rev')}'"
            elif kind == "remove":
                records.remove(record)
                res = "removed"
            elif all(record.get(field) == entry for field, entry in values.items() if field != "_rev"):
                revision, res = record["_rev"], "ignored (no change)"
            else:
                record.update({field: entry for field, entry in values.items() if field != "_rev"})
                record["_rev"] = revision = self._next_revision()
                res = "updated"
            res, msg = self.patch_res.get(index, (res, msg))
            items.append(SimpleNamespace(id=item_id, rev=revision, actionRef={"idx": index}, msg=msg, res=res))
        return SimpleNamespace(header=_header(), result=SimpleNamespace(items=items))

    # --- Test helpers ---

    def user(self, user_id: str) -> dict[str, Any]:
        return next(item for item in self._items("users") if item["_id"] == user_id)

    def role(self, role_id: str) -> dict[str, Any]:
        return next(item for item in self._items("roles") if item["_id"] == role_id)

    def domain(self, domain_id: str) -> dict[str, Any]:
        return next(item for item in self._items("domains") if item["_id"] == domain_id)

    def resource(self, key: str) -> dict[str, Any] | None:
        return next((item for item in self._items("resources") if item["_id"] == key), None)

    def add_resource(self, key: str, domains: list[str]) -> None:
        """Simulate another client creating a membership."""
        self._items("resources").append({"_id": key, "_rev": self._next_revision(), "_vid": key, "domains": domains})

    def bump(self, record: dict[str, Any], **changes: Any) -> None:
        """Simulate a concurrent edit by another client."""
        record.update(changes)
        record["_rev"] = self._next_revision()

    def _items(self, section: str) -> list[dict[str, Any]]:
        node = self.payloads[section]
        for key in _KEYS[section]:
            node = node[key]
        return node["_items"]

    def _next_revision(self) -> str:
        self._revision += 1
        return f"{self._revision}-00000000-0000-4000-8000-{self._revision:012d}"


@pytest.fixture
def uac_payloads() -> dict[str, Any]:
    path = Path(__file__).parent / "fixtures" / "uac_payloads.json"
    with path.open() as handle:
        return json.load(handle)


@pytest.fixture
def rest(uac_payloads: dict[str, Any]) -> FakeRest:
    return FakeRest(uac_payloads)


@pytest.fixture
def app(rest: FakeRest) -> UacApp:
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", UserWarning)
        return UacApp(SimpleNamespace(rest=rest))  # type: ignore[arg-type]


# --- Internal ---

_KEYS = {
    "users": ("status", "userman", "users"),
    "roles": ("config", "security", "users", "roles"),
    "permissionTemplates": ("config", "security", "users", "permissionTemplates"),
    "ldapServers": ("config", "userman", "ldapservers"),
    "domains": ("config", "domainman", "domains"),
    "resources": ("config", "domainman", "localDomainMemberships"),
}
_PATCH_SECTIONS = {
    "roles": "roles",
    "permissionTemplates": "permissionTemplates",
    "domains": "domains",
    "localDomainMemberships": "resources",
}
_NEW_IDS = {
    "roles": "roles-new-{index}",
    "permissionTemplates": "permissionTemplates-new-{index}",
    "domains": "grp:new-{index}",
}
_SKELETON_OBJECTS = {"authState", "ldapServers", "permissions"}


def _section(path: str) -> tuple[str, tuple[str, ...]]:
    for section, fragment in (
        ("users", "/userman/users/"),
        ("roles", "/users/roles/"),
        ("permissionTemplates", "/users/permissionTemplates/"),
        ("ldapServers", "/userman/ldapservers/"),
        ("domains", "/domainman/domains/"),
        ("resources", "/domainman/localDomainMemberships/"),
    ):
        if fragment in path:
            return section, _KEYS[section]
    raise AssertionError(f"Unexpected GET: {path}")


def _where_ids(path: str) -> set[str] | None:
    if " where " not in path:
        return None
    return set(re.findall(r"_id='([^']*)'", path))


def _skeleton(user: dict[str, Any]) -> dict[str, Any]:
    return {key: value for key, value in user.items() if not isinstance(value, dict) or key in _SKELETON_OBJECTS}


def _wrap(keys: tuple[str, ...], items: list[dict[str, Any]]) -> dict[str, Any]:
    node: dict[str, Any] = {"_items": items}
    for key in reversed(keys):
        node = {key: node}
    return node


def _header() -> SimpleNamespace:
    return SimpleNamespace(ok=True, code="OK", caption="Operation Successful", msg=[], errorDetails=[])


def _response(data: Any) -> SimpleNamespace:
    return SimpleNamespace(data=data, header=_header())


def _http_error(path: str, message: str) -> ApiHttpError:
    return ApiHttpError(
        method="POST",
        url=f"https://vip-server.example{path}",
        status_code=422,
        reason="Unprocessable Entity",
        response_body={"header": {"code": "VALIDATION_ERROR", "msg": [message], "errorDetails": []}},
    )
