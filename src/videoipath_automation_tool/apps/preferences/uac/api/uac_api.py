"""Raw UAC transport layer: verified REST v2 endpoints and typed responses."""

from __future__ import annotations

import logging
import re
from collections.abc import Sequence
from typing import Any

from videoipath_automation_tool.apps.preferences.uac.errors import (
    UacCommitConflictError,
    UacConflict,
    UacEntityNotFoundError,
    UacError,
    UacMalformedResponseError,
    UacRequestError,
)
from videoipath_automation_tool.apps.preferences.uac.model import (
    UacApiDomain,
    UacApiLdapServer,
    UacApiPasswordPolicy,
    UacApiPermissionTemplate,
    UacApiResource,
    UacApiRole,
    UacApiSecurityCatalog,
    UacApiUser,
    UacApiUserMutation,
    UacApiUserWrite,
    UacKind,
)
from videoipath_automation_tool.connector.errors import ApiHttpError, ApiResponseError
from videoipath_automation_tool.connector.models.request_rest_v2 import RequestV2Patch, RequestV2Post
from videoipath_automation_tool.connector.models.response_rest_v2 import ResponseV2Patch, ResponseV2Post
from videoipath_automation_tool.connector.vip_connector import VideoIPathConnector
from videoipath_automation_tool.utils.cross_app_utils import MAX_QUERY_LENGTH, create_fallback_logger, encode_req_path


class UacAPI:
    """Raw UAC transport layer: verified endpoints and typed responses."""

    def __init__(
        self,
        vip_connector: VideoIPathConnector,
        logger: logging.Logger | None = None,
    ) -> None:
        self._logger = logger or create_fallback_logger("videoipath_automation_tool_uac_api")
        self.vip_connector = vip_connector
        self._logger.debug("UAC API initialized.")

    # --- Reads ---

    def get_users(self, *, detail: bool = False, user_ids: Sequence[str] | None = None) -> list[UacApiUser]:
        """Read users: skeleton projection by default, full records with ``detail``.

        ``user_ids`` scopes the read to those ids (always full records). Ids the server does not know
        are simply absent from the result; an empty ``user_ids`` reads nothing.
        """
        if user_ids is not None:
            items = self._scoped_items(_USERS, user_ids, _USERS_KEYS)
        else:
            path = f"{_USERS}/**" if detail else _USERS_SKELETON
            items = self._items(path, _USERS_KEYS, allow_projection=not detail)
        return [UacApiUser.model_validate(item) for item in items]

    def get_roles(self, *, entity_ids: Sequence[str] | None = None) -> list[UacApiRole]:
        if entity_ids is not None:
            items = self._scoped_items(_ROLES, entity_ids, _ROLES_KEYS)
        else:
            items = self._items(f"{_ROLES}/**", _ROLES_KEYS)
        return [UacApiRole.model_validate(item) for item in items]

    def get_permission_templates(self, *, entity_ids: Sequence[str] | None = None) -> list[UacApiPermissionTemplate]:
        if entity_ids is not None:
            items = self._scoped_items(_TEMPLATES, entity_ids, _TEMPLATES_KEYS)
        else:
            items = self._items(f"{_TEMPLATES}/**", _TEMPLATES_KEYS)
        return [UacApiPermissionTemplate.model_validate(item) for item in items]

    def get_domains(self, *, entity_ids: Sequence[str] | None = None) -> list[UacApiDomain]:
        if entity_ids is not None:
            items = self._scoped_items(_DOMAINS, entity_ids, _DOMAINS_KEYS)
        else:
            items = self._items(f"{_DOMAINS}/**", _DOMAINS_KEYS)
        return [UacApiDomain.model_validate(item) for item in items]

    def get_resources(self, *, entity_ids: Sequence[str] | None = None) -> list[UacApiResource]:
        """Read resource domain memberships; ``entity_ids`` are ``<type>:<id>`` keys.

        Resources without memberships have no item, so they are absent from the result.
        """
        if entity_ids is not None:
            items = self._scoped_items(_RESOURCES, entity_ids, _RESOURCES_KEYS)
        else:
            items = self._items(f"{_RESOURCES}/**", _RESOURCES_KEYS)
        return [UacApiResource.model_validate(item) for item in items]

    def get_security_catalog(self) -> UacApiSecurityCatalog:
        """The server's permission catalog: resource types with verbs and domain mode, categories.

        It differs between VideoIPath versions, so role permissions are checked against it.
        """
        response = self.vip_connector.rest.get(_SECURITY_ENUMS_PATH)
        node = _node(response.data, _SECURITY_ENUMS_KEYS)
        if not node or not node.get("resourceType"):
            raise UacMalformedResponseError(_SECURITY_ENUMS_KEYS, "a resourceType enum")
        return UacApiSecurityCatalog.model_validate(node)

    @property
    def server_version(self) -> str | None:
        """The VideoIPath version reported by the connector, for messages."""
        return getattr(self.vip_connector, "videoipath_version", None)

    def get_ldap_servers(self) -> list[UacApiLdapServer]:
        items = self._items(_LDAP_PATH, ("config", "userman", "ldapservers"))
        return [UacApiLdapServer.model_validate(item) for item in items]

    def get_password_policy(self) -> UacApiPasswordPolicy:
        response = self.vip_connector.rest.get(_POLICY_PATH)
        node = _node(response.data, ("status", "userman", "passwordPolicy"))
        if not node:
            raise UacMalformedResponseError(("status", "userman", "passwordPolicy"), "a non-empty object")
        return UacApiPasswordPolicy.model_validate(node)

    # --- User writes (one action request per user) ---

    def add_user(self, name: str, value: UacApiUserWrite) -> ResponseV2Post:
        request = UacApiUserMutation(key=name, value=value)
        return self._post_user_action("addUser", request, entity_id=name)

    def update_user(self, name: str, revision: str, value: UacApiUserWrite) -> ResponseV2Post:
        request = UacApiUserMutation(key=name, rev=revision, value=value)
        return self._post_user_action("updateUser", request, entity_id=name)

    def delete_user(self, name: str, revision: str) -> ResponseV2Post:
        request = UacApiUserMutation(key=name, rev=revision, value=UacApiUserWrite())
        return self._post_user_action("deleteUser", request, entity_id=name, include_value=False)

    # --- Collection writes (one strict PATCH per collection) ---

    def apply_role_actions(self, request: RequestV2Patch, *, entity_id: str | None = None) -> ResponseV2Patch:
        """Send role actions as one strict PATCH; ``entity_id`` attributes errors of a one-action batch."""
        return self._patch(_ROLES, request, entity_id=entity_id, kind="role")

    def apply_permission_template_actions(
        self, request: RequestV2Patch, *, entity_id: str | None = None
    ) -> ResponseV2Patch:
        """Send permission-template actions as one strict PATCH (see :meth:`apply_role_actions`)."""
        return self._patch(_TEMPLATES, request, entity_id=entity_id, kind="permission_template")

    def apply_domain_actions(self, request: RequestV2Patch, *, entity_id: str | None = None) -> ResponseV2Patch:
        """Send domain actions as one strict PATCH (see :meth:`apply_role_actions`)."""
        return self._patch(_DOMAINS, request, entity_id=entity_id, kind="domain")

    def apply_resource_actions(self, request: RequestV2Patch, *, entity_id: str | None = None) -> ResponseV2Patch:
        """Send resource-membership actions as one strict PATCH (see :meth:`apply_role_actions`)."""
        return self._patch(_RESOURCES, request, entity_id=entity_id, kind="resource")

    # --- Internal ---

    def _items(
        self,
        path: str,
        keys: tuple[str, ...],
        *,
        allow_projection: bool = False,
    ) -> list[dict[str, Any]]:
        response = self.vip_connector.rest.get(path, allow_projection=allow_projection)
        return _required_items(response.data, keys)

    def _scoped_items(self, base: str, entity_ids: Sequence[str], keys: tuple[str, ...]) -> list[dict[str, Any]]:
        """Read the given ids in as few URL-length-bounded requests as possible."""
        items: list[dict[str, Any]] = []
        for path in _scoped_paths(base, entity_ids):
            # A filter that matches nothing may omit the collection node: that means "no items".
            response = self.vip_connector.rest.get(path, node_check=False)
            node = _node(response.data, keys, required=False)
            if node is not None:
                items.extend(_items_of(node, keys))
        return items

    def _post_user_action(
        self,
        action: str,
        request: UacApiUserMutation,
        *,
        entity_id: str,
        include_value: bool = True,
    ) -> ResponseV2Post:
        data = request.model_dump(
            mode="json",
            by_alias=True,
            exclude_none=True,
            exclude_unset=action == "updateUser",
        )
        if request.value.ldap_servers is not None:
            data["value"]["ldapServers"] = request.value.ldap_servers.model_dump(mode="json", by_alias=True)
        if not include_value:
            data.pop("value", None)
        body = RequestV2Post(data=data)
        try:
            response = self.vip_connector.rest.post(f"/rest/v2/actions/userman/{action}", body)
        except ApiHttpError as error:
            raise _translate_http_error(error, entity_id=entity_id, kind="user") from error
        except ApiResponseError as error:
            raise _translate_response_error(error, entity_id=entity_id, kind="user") from error
        if not response.header.ok:
            raise _translate_message(
                _response_message(response.header),
                entity_id=entity_id,
                kind="user",
                code=response.header.code,
                details=response.header.errorDetails,
            )
        return response

    def _patch(self, path: str, body: RequestV2Patch, *, entity_id: str | None, kind: UacKind) -> ResponseV2Patch:
        # Without entity_id (several actions) an error cannot be attributed and stays a request error.
        try:
            return self.vip_connector.rest.patch(path, body)
        except ApiHttpError as error:
            raise _translate_http_error(error, entity_id=entity_id, kind=kind) from error
        except ApiResponseError as error:
            raise _translate_response_error(error, entity_id=entity_id, kind=kind) from error


# --- Internal: endpoints ---

_USERS = "/rest/v2/data/status/userman/users"
_USERS_KEYS = ("status", "userman", "users")
# Skeleton: every scalar user field plus small structured fields; skips appPrefs / permissionsInfo detail.
_USERS_SKELETON = f"{_USERS}/*/*/.../authState/**/.../.../ldapServers/**/.../.../permissions/**"
_ROLES = "/rest/v2/data/config/security/users/roles"
_ROLES_KEYS = ("config", "security", "users", "roles")
_TEMPLATES = "/rest/v2/data/config/security/users/permissionTemplates"
_TEMPLATES_KEYS = ("config", "security", "users", "permissionTemplates")
_DOMAINS = "/rest/v2/data/config/domainman/domains"
_DOMAINS_KEYS = ("config", "domainman", "domains")
_RESOURCES = "/rest/v2/data/config/domainman/localDomainMemberships"
_RESOURCES_KEYS = ("config", "domainman", "localDomainMemberships")
_LDAP_PATH = "/rest/v2/data/config/userman/ldapservers/**"
_POLICY_PATH = "/rest/v2/data/status/userman/passwordPolicy/*"
_SECURITY_ENUMS_PATH = "/rest/v2/data/status/system/enums/security/**"
_SECURITY_ENUMS_KEYS = ("status", "system", "enums", "security")


# --- Internal: scoped query paths ---


def _scoped_paths(base: str, entity_ids: Sequence[str]) -> list[str]:
    """Encoded ``where _id=…`` paths for ``entity_ids``, each at most ``MAX_QUERY_LENGTH`` long."""
    ids = list(dict.fromkeys(entity_ids))
    for entity_id in ids:
        if "'" in entity_id:
            raise ValueError(f"UAC id {entity_id!r} contains a single quote, which a REST query filter cannot match.")

    paths: list[str] = []
    chunk: list[str] = []
    for entity_id in ids:
        if len(_scoped_path(base, [*chunk, entity_id])) <= MAX_QUERY_LENGTH:
            chunk.append(entity_id)
            continue
        if not chunk:
            raise ValueError(f"UAC id {entity_id!r} is too long for a scoped REST query.")
        paths.append(_scoped_path(base, chunk))
        chunk = [entity_id]
    if chunk:
        paths.append(_scoped_path(base, chunk))
    return paths


def _scoped_path(base: str, entity_ids: list[str]) -> str:
    clauses = " or ".join(f"_id='{entity_id}'" for entity_id in entity_ids)
    return encode_req_path(f"{base}/* where {clauses} /**")


# --- Internal: response parsing ---


def _node(data: Any, keys: tuple[str, ...], *, required: bool = True) -> dict[str, Any] | None:
    node = data
    for depth, key in enumerate(keys):
        node = node.get(key) if isinstance(node, dict) else None
        if not isinstance(node, dict):
            if not required:
                return None
            raise UacMalformedResponseError(keys[: depth + 1], "an object")
    return node


def _required_items(data: Any, keys: tuple[str, ...]) -> list[dict[str, Any]]:
    return _items_of(_node(data, keys) or {}, keys)


def _items_of(node: dict[str, Any], keys: tuple[str, ...]) -> list[dict[str, Any]]:
    items = node.get("_items", [])
    if not isinstance(items, list) or not all(isinstance(item, dict) for item in items):
        raise UacMalformedResponseError((*keys, "_items"), "a list of objects")
    return items


# --- Internal: error translation ---


def _translate_http_error(error: ApiHttpError, *, entity_id: str | None, kind: UacKind | None) -> UacError:
    body = error.response_body if isinstance(error.response_body, dict) else {}
    header = body.get("header")
    header = header if isinstance(header, dict) else {}
    details = header.get("errorDetails")
    return _translate_message(
        _first_message(header.get("msg"), details) or str(error),
        entity_id=entity_id,
        kind=kind,
        code=header.get("code"),
        details=details,
        status_code=error.status_code,
    )


def _translate_response_error(error: ApiResponseError, *, entity_id: str | None, kind: UacKind | None) -> UacError:
    return _translate_message(
        _first_message(error.messages, error.details) or str(error),
        entity_id=entity_id,
        kind=kind,
        code=error.code,
        details=error.details,
    )


def _translate_message(
    message: str,
    *,
    entity_id: str | None,
    kind: UacKind | None,
    code: str | None = None,
    details: Any = None,
    status_code: int | None = None,
) -> UacError:
    if entity_id is not None and kind is not None:
        revision = _REVISION_MISMATCH.search(message)
        if revision is not None:
            # The server compared our revision with its own: report it like a client-side conflict.
            expected, sent = revision.group(1), revision.group(2)
            return UacCommitConflictError([UacConflict(entity_id, kind, {"_rev": (sent, expected)})])
        if "doesn't exist" in message:
            return UacEntityNotFoundError(entity_id, kind)
    return UacRequestError(message, code=code, details=details, status_code=status_code)


def _first_message(messages: Any, details: Any) -> str | None:
    if isinstance(messages, list):
        values = [str(message) for message in messages if message]
        if values:
            return "; ".join(values)
    if isinstance(details, list):
        values = [str(detail.get("msg")) for detail in details if isinstance(detail, dict) and detail.get("msg")]
        if values:
            return "; ".join(values)
    return None


def _response_message(header: Any) -> str:
    return _first_message(header.msg, header.errorDetails) or header.caption or "UAC request failed."


_REVISION_MISMATCH = re.compile(r"Expected revision '([^']+)', got '([^']+)'")


__all__ = ["UacAPI"]
