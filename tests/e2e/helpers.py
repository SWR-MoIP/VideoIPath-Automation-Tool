"""Shared helpers for the developer-run live-server E2E suite.

Everything the suite writes is namespaced (``E2E-`` label prefix + ``vipat-e2e`` tag) so a shared
local instance stays safe. Cleanup is a single session-start :func:`sweep_e2e_namespace` that
removes **every** ``E2E-`` artifact left from a prior run (devices and their edges in both the
inventory and the Inspect graph, plus ``E2E-`` profiles, security domains, multicast pools, and e2e
catalog tags). Suites leave their topologies in place — including the network-builder architectures —
for manual inspection after the run.

Devices are always virtual (mock-driver); no real hardware is involved. The build path is the real
user flow: **inventory** (create + add device) → **inspect** (add to topology graph, label + tag,
connect ports).
"""

from __future__ import annotations

import time
import warnings
from collections.abc import Iterable, Iterator
from typing import TYPE_CHECKING, Any, Self
from uuid import uuid4

import requests

from videoipath_automation_tool.utils.cross_app_utils import parse_videoipath_version

if TYPE_CHECKING:
    from videoipath_automation_tool.apps.inspect.domain.device import InspectDevice
    from videoipath_automation_tool.apps.inspect.domain.edge import InspectEdge
    from videoipath_automation_tool.apps.videoipath_app import VideoIPathApp

    from .networks import Network

E2E_PREFIX = "E2E-"
E2E_TAG = "vipat-e2e"
MOCK_DRIVER = "com.nevion.mock-0.1.0"
# Device addresses of the suite (private range, allocated by the ``e2e_addresses`` fixture).
E2E_ADDRESS_PREFIX = "10.99."

# InspectApp (and the suite's Inspect build path) needs this major year or newer; earlier servers use
# the Topology app.
INSPECT_MIN_MAJOR = 2025

# VideoIPath 2026 sets the inventory label (``<driver> [<address>]``) and description itself.
_INVENTORY_DESCRIPTOR_KEPT_MAX_MAJOR = 2025

# How long to wait for the driver to generate a just-added device's graph (seconds).
_DRIVER_GRAPH_TIMEOUT = 60.0
_DRIVER_GRAPH_POLL_INTERVAL = 0.5

# Catalog tags created via simple API requests for the Inspect tag tests. Leaf names are fixed.
# 2025 keeps the catalog as trees (``config/tags/tagTrees``): a tag id is its ``~~``-joined path and
# the leaves go under the server's format tree (see :func:`_e2e_format_tree_id`). From 2026 on it is
# one flat list (``config/tags/tags``) of UUID-keyed tags that point to their ``parentId``: the leaves
# go under an ``E2E-FORMAT`` root the suite owns. 2024 has neither.
TEST_TAG_NAME = "E2E-VIDEO-TAG"
MODULE_TEST_TAG_NAME = "E2E-MODULE-TAG"
E2E_TAG_ROOT_NAME = "E2E-FORMAT"


def server_major(app: VideoIPathApp) -> int | None:
    """The server's major version year (``2026`` for 2026.4.2), or ``None`` if it cannot be parsed."""
    parsed = parse_videoipath_version(app._videoipath_connector.videoipath_version)
    return parsed[0] if parsed is not None else None


def inspect_supported(app: VideoIPathApp) -> bool:
    """Whether the server supports InspectApp (2025 on); before that the suite uses the Topology app."""
    major = server_major(app)
    return major is None or major >= INSPECT_MIN_MAJOR


def inventory_keeps_descriptor(app: VideoIPathApp) -> bool:
    """Whether the inventory keeps the label and description sent with ``add_device`` / ``update_device``."""
    major = server_major(app)
    return major is None or major <= _INVENTORY_DESCRIPTOR_KEPT_MAX_MAJOR


def unique_label(base: str) -> str:
    """A per-test unique device label, always under the ``E2E-`` prefix so the sweep catches orphans."""
    return f"{E2E_PREFIX}T-{uuid4().hex[:6].upper()}-{base}"


def unique_name(base: str) -> str:
    """A per-test unique ``E2E-`` name for profiles / domains / pools so the sweep catches orphans."""
    return f"{E2E_PREFIX}{base}-{uuid4().hex[:6].upper()}"


# --- Device build path (inventory -> inspect) ------------------------------------------------------


def create_mock_device(app: VideoIPathApp, *, label: str, address: str, ports: int, codec: bool = False) -> str:
    """Create a virtual (mock-driver) device in the inventory and return its device id.

    Mirrors the inventory example: create a device from a driver, set its typed ``custom_settings``,
    and add it. The mock driver exposes one router module with ``ports`` router ports, or with
    ``codec`` one codec module instead (``ports`` unused): the Topology app cannot read the driver
    graph of a router device (``routerVertex`` is not implemented there).
    """
    device = app.inventory.create_device(driver=MOCK_DRIVER)
    device.configuration.label = label
    device.configuration.address = address
    settings = device.configuration.custom_settings
    settings.num_router_modules = 0 if codec else 1
    settings.num_router_ports = ports
    settings.num_codec_modules = 1 if codec else 0
    online = app.inventory.add_device(device=device, address_check=False)
    return online.configuration.device_id


def router_ports(device: InspectDevice) -> list[tuple[str, str]]:
    """Ordered ``(out-vertex-id, in-vertex-id)`` pairs for a mock router device, one per port slot.

    A mock router device exposes separate "Router Out N" and "Router In N" ports; this pairs them by
    slot so a caller can wire the out side of one device to the in side of another.
    """
    outs: list[str] = []
    ins: list[str] = []
    for port in device.ports:
        label = port.label or ""
        vertex = port.vertex_out or port.vertex_in
        if vertex is None:
            continue
        if "Router Out" in label:
            outs.append(vertex.id)
        elif "Router In" in label:
            ins.append(vertex.id)
    outs.sort(key=_vertex_slot)
    ins.sort(key=_vertex_slot)
    return list(zip(outs, ins))


class PortCursor:
    """Hands out a device's router ports one slot at a time (the next free out/in vertex pair)."""

    def __init__(self, ports: list[tuple[str, str]]) -> None:
        self._ports = ports
        self._next = 0

    def next_port(self) -> tuple[str, str]:
        """Return the next unused ``(out-vertex-id, in-vertex-id)`` pair."""
        if self._next >= len(self._ports):
            raise LookupError("No free router port left on this device.")
        pair = self._ports[self._next]
        self._next += 1
        return pair


def discover_port_cursors(app: VideoIPathApp, device_ids: Iterable[str]) -> dict[str, PortCursor]:
    """A next-free-port cursor per device: refresh the view, hydrate in one batch, read the ports."""
    ids = list(device_ids)
    app.inspect.refresh()
    app.inspect.preload(ids)
    cursors: dict[str, PortCursor] = {}
    for device_id in ids:
        device = app.inspect.get_device(device_id)
        if device is None:
            raise LookupError(f"Device '{device_id}' not found in the inspect topology.")
        cursors[device_id] = PortCursor(router_ports(device))
    return cursors


def edges_between(app: VideoIPathApp, id_a: str, id_b: str) -> list[InspectEdge]:
    """All directed edges between two devices (either direction)."""
    return [
        edge
        for edge in app.inspect.edges
        if edge.from_device and edge.to_device and {edge.from_device.id, edge.to_device.id} == {id_a, id_b}
    ]


class NetworkBuild:
    """Builds a :class:`Network` into a live topology step by step (the engine behind the builder suite).

    Each phase of the real user journey is one readable call, and a little state is kept between
    phases: inventory create → onboard into the Inspect topology (at ``base position + offset``) →
    label & tag → connect the links. Device labels are ``E2E-<network>-<name>`` so they are unique
    per network and caught by the session sweep.
    """

    def __init__(
        self,
        app: VideoIPathApp,
        network: Network,
        offset: tuple[int, int],
        addresses: Iterator[str],
    ) -> None:
        self._app = app
        self.network = network
        self._offset = offset
        self._addresses = addresses
        self.device_ids: dict[str, str] = {}  # spec name -> VideoIPath device id

    def label_of(self, name: str) -> str:
        return f"{E2E_PREFIX}{self.network.name}-{name}"

    def create_devices(self) -> None:
        for spec in self.network.devices:
            self.device_ids[spec.name] = create_mock_device(
                self._app, label=self.label_of(spec.name), address=next(self._addresses), ports=spec.ports
            )

    def add_to_topology(self) -> None:
        dx, dy = self._offset
        placements = [(self.device_ids[s.name], s.x + dx, s.y + dy) for s in self.network.devices]
        self._app.inspect.add_devices_to_topology(placements)

    def label_and_tag(self) -> None:
        with self._app.inspect.transaction() as tx:
            for spec in self.network.devices:
                tx.update_device(self.device_ids[spec.name], label=self.label_of(spec.name), tags=[E2E_TAG])
            tx.commit()

    def connect_links(self) -> None:
        cursors = discover_port_cursors(self._app, self.device_ids.values())
        with self._app.inspect.transaction() as tx:
            for link in self.network.links:
                id_a = self.device_ids[self.network.devices[link.a].name]
                id_b = self.device_ids[self.network.devices[link.b].name]
                a_out, a_in = cursors[id_a].next_port()
                b_out, b_in = cursors[id_b].next_port()
                # A physical link is two directed edges: out of A -> in of B, and out of B -> in of A.
                tx.connect(a_out, b_in, bidirectional=False)
                tx.connect(b_out, a_in, bidirectional=False)
            tx.commit()


class TopologyBuilder:
    """Per-test factory for a small mock topology; mirrors the user flow and tracks created ids.

    ``add_devices`` onboards mock devices (inventory → Inspect topology → label + e2e tag; before
    2025, without InspectApp: codec devices, inventory → Topology app with label and position);
    ``link`` connects the next free router port of two devices bidirectionally (two directed edges,
    needs InspectApp).
    Devices persist until the next e2e session-start sweep.

    Pass a unique ``(x, y)`` origin per test (via the session ``e2e_map_origins`` fixture) so
    builders never stack on the same map coordinates.
    """

    def __init__(self, app: VideoIPathApp, addresses: Iterator[str], *, x: int, y: int) -> None:
        self._app = app
        self._addresses = addresses
        self.origin = (x, y)
        self._x = x
        self._y = y
        self.device_ids: list[str] = []
        self.labels: dict[str, str] = {}  # device id -> unique E2E label
        self._cursors: dict[str, PortCursor] = {}

    def add_devices(self, specs: list[tuple[str, int]]) -> list[str]:
        """Create mock devices from ``(base_label, ports)`` specs and add them to the topology graph.

        Labels are made unique per test via :func:`unique_label`; returns the new device ids. Without
        InspectApp (2024) the devices are codec devices and ``ports`` is unused (see :func:`create_mock_device`).
        """
        inspect = inspect_supported(self._app)
        created: list[str] = []
        for base_label, ports in specs:
            label = unique_label(base_label)
            address = next(self._addresses)
            device_id = create_mock_device(self._app, label=label, address=address, ports=ports, codec=not inspect)
            self.labels[device_id] = label
            created.append(device_id)
        offset = len(self.device_ids)
        positions = [(device_id, self._x + (offset + i) * 300, self._y) for i, device_id in enumerate(created)]
        if inspect:
            self._app.inspect.add_devices_to_topology(positions)
            with self._app.inspect.transaction() as tx:
                for device_id in created:
                    tx.update_device(device_id, label=self.labels[device_id], tags=[E2E_TAG])
                tx.commit()
        else:
            for device_id, x, y in positions:
                self._place_with_topology_app(device_id, x, y)
        self.device_ids.extend(created)
        self._cursors.clear()  # ports changed; rediscover before the next link
        return created

    def _place_with_topology_app(self, device_id: str, x: int, y: int) -> None:
        """Place a device with the Topology app and set its label and position (servers without InspectApp).

        The e2e tag is left out: VideoIPath 2024 has no tag catalog. The ``E2E-`` label marks the device.
        """
        topology = self._app.topology
        deadline = time.monotonic() + _DRIVER_GRAPH_TIMEOUT
        while not topology.check_device_from_driver_available(device_id):
            if time.monotonic() >= deadline:
                raise TimeoutError(
                    f"The driver did not generate the graph of {device_id} within {_DRIVER_GRAPH_TIMEOUT} s."
                )
            time.sleep(_DRIVER_GRAPH_POLL_INTERVAL)
        device = topology.get_device(device_id)
        device.configuration.label = self.labels[device_id]
        device.configuration.position_x = x
        device.configuration.position_y = y
        topology.update_device(device)

    def link(self, id_a: str, id_b: str) -> None:
        """Connect the next free port pair of two devices bidirectionally (two directed edges)."""
        if not self._cursors:
            self._cursors = discover_port_cursors(self._app, self.device_ids)
        a_out, a_in = self._cursors[id_a].next_port()
        b_out, b_in = self._cursors[id_b].next_port()
        with self._app.inspect.transaction() as tx:
            tx.connect(a_out, b_in, bidirectional=False)
            tx.connect(b_out, a_in, bidirectional=False)
            tx.commit()


# --- Cleanup ---------------------------------------------------------------------------------------


def remove_devices(app: VideoIPathApp, device_ids: set[str]) -> None:
    """Remove the given devices — edges first, then the topology node, then the inventory entry.

    A device lives in two places — the inventory and the Inspect topology graph — and removing it
    from one does not remove it from the other. Without InspectApp (2024) the Topology app removes the
    topology node. Used by the session-start sweep; best-effort so cleanup errors never abort the suite.
    """
    if not device_ids:
        return
    if not inspect_supported(app):
        _remove_with_topology_app(app, device_ids)
        return
    app.inspect.refresh()
    edge_ids = [
        edge.id
        for edge in app.inspect.edges
        if (edge.from_device and edge.from_device.id in device_ids)
        or (edge.to_device and edge.to_device.id in device_ids)
    ]
    if edge_ids:
        with app.inspect.transaction() as tx:
            for edge_id in edge_ids:
                tx.remove(edge_id)
            tx.commit(check_conflicts=False)
    topology_ids = {d.id for d in app.inspect.devices} & device_ids
    for device_id in topology_ids:
        try:
            app.inspect.remove_device_from_topology(device_id)
        except Exception:  # best-effort cleanup
            pass
    for device_id in device_ids:
        try:
            app.inventory.remove_device(device_id=device_id, check_remove=False)
        except Exception:  # best-effort cleanup
            pass


def sweep_e2e_namespace(app: VideoIPathApp) -> None:
    """Remove every ``E2E-`` artifact so a run starts from a clean namespace (best-effort).

    Covers devices (in both the inventory and the topology graph, catching orphans from an aborted
    run as well as an intentionally persisted build), plus ``E2E-`` profiles, security domains,
    multicast pools, UAC users / roles / permission templates, and the e2e catalog tags.
    """
    delete_e2e_catalog_tags(app)

    inventory_ids = _e2e_inventory_ids(app)
    topology_ids: set[str] = set()
    if inspect_supported(app):
        app.inspect.refresh()
        topology_ids = {d.id for d in app.inspect.devices if (d.label or "").startswith(E2E_PREFIX)}
    remove_devices(app, inventory_ids | topology_ids)

    _sweep_profiles(app)
    _sweep_domains(app)
    _sweep_multicast_pools(app)
    _sweep_uac(app)


def _remove_with_topology_app(app: VideoIPathApp, device_ids: set[str]) -> None:
    """Remove devices from the topology (Topology app), then from the inventory; for servers without InspectApp."""
    for device_id in device_ids:
        try:
            if app.topology.check_device_in_topology_available(device_id):
                app.topology.remove_device_by_id(device_id, ignore_affected_services=True)
        except Exception:  # best-effort cleanup
            pass
        try:
            app.inventory.remove_device(device_id=device_id, check_remove=False)
        except Exception:  # best-effort cleanup
            pass


def _e2e_inventory_ids(app: VideoIPathApp) -> set[str]:
    """Inventory devices of the suite: an ``E2E-`` label, or a mock device in the e2e address range
    that still has the label the server gave it (VideoIPath 2026 ignores the label sent)."""
    labels = _inventory_field(app, "desc/label")
    addresses = _inventory_field(app, "cinfo/address")
    drivers = _inventory_field(app, "driver/name")
    ids: set[str] = set()
    for device_id, label in labels.items():
        address = addresses.get(device_id, "")
        server_label = (
            drivers.get(device_id) == "mock" and address.startswith(E2E_ADDRESS_PREFIX) and label == f"mock [{address}]"
        )
        if label.startswith(E2E_PREFIX) or server_label:
            ids.add(device_id)
    return ids


def _inventory_field(app: VideoIPathApp, path: str) -> dict[str, str]:
    """One string field of every inventory device's ``config`` (``path`` below it, e.g. ``desc/label``)."""
    response = app._videoipath_connector.rest.get(f"/rest/v2/data/config/devman/devices/*/config/{path}")
    values: dict[str, str] = {}
    for item in response.data["config"]["devman"]["devices"]["_items"]:
        value: Any = item.get("config") or {}
        for key in path.split("/"):
            value = (value or {}).get(key)
        values[item["_id"]] = value or ""
    return values


def _sweep_profiles(app: VideoIPathApp) -> None:
    try:
        profiles = app.profile.get_profiles() or []
        for profile in profiles:
            if (profile.name or "").startswith(E2E_PREFIX):
                app.profile.remove_profile(profile=profile)
    except Exception:  # best-effort cleanup
        pass


def _sweep_domains(app: VideoIPathApp) -> None:
    # SecurityApp works on every supported version; on 2025+ it is deprecated in favour of UAC.
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", DeprecationWarning)
            security = app.security
        for domain in security.domains.get_all_domains():
            if (domain.name or "").startswith(E2E_PREFIX):
                security.domains.remove_domain(domain)
    except Exception:  # best-effort cleanup
        pass


def _sweep_multicast_pools(app: VideoIPathApp) -> None:
    try:
        pools = app.preferences.system_configuration.allocation_pools.get_multicast_ranges()
        e2e_pools = [name for name in pools.available_ranges if name.startswith(E2E_PREFIX)]
        if e2e_pools:
            app.preferences.system_configuration.allocation_pools.remove_multicast_range(e2e_pools)
    except Exception:  # best-effort cleanup
        pass


def _sweep_uac(app: VideoIPathApp) -> None:
    try:
        uac = app.preferences.uac
        uac.refresh(discard_pending=True)
        with uac.transaction() as transaction:
            for user in uac.users:
                if user.name.startswith(E2E_PREFIX):
                    transaction.delete_user(user)
            # Templates before roles: an E2E template may reference an E2E role.
            for template in uac.permission_templates:
                if template.name.startswith(E2E_PREFIX):
                    transaction.delete_permission_template(template)
            for role in uac.roles:
                if role.name.startswith(E2E_PREFIX):
                    transaction.delete_role(role)
            if len(transaction):
                transaction.commit(check_conflicts=False)
    except Exception:  # best-effort cleanup
        pass


class FetchSpy:
    """Wraps ``get_device_detail`` to count per-device hydration fetches."""

    def __init__(self, api: Any) -> None:
        self._api = api
        self._orig = api.get_device_detail
        self.count = 0

    def __enter__(self) -> Self:
        def counting(device_id: str) -> Any:
            self.count += 1
            return self._orig(device_id)

        self._api.get_device_detail = counting
        return self

    def __exit__(self, *exc: object) -> None:
        self._api.get_device_detail = self._orig


# --- Test tag catalog (simple API requests) --------------------------------------------------------


def create_catalog_tag(app: VideoIPathApp, *, path: tuple[str, ...], name: str) -> str:
    """Create a catalog tag under ``path`` (idempotent). Returns the ``~~``-joined id.

    ``path`` is ``(root_tree_id, *intermediate_node_names)``, e.g. ``(\"Format\", \"Video\")``.
    """
    if not path:
        raise ValueError("path must include at least the root tag tree id")
    root_id, *intermediates = path
    cat = _tag_category(app, root_id)
    if cat is None:
        raise RuntimeError(f"Tag category '{root_id}' not found on the server.")

    children = dict(cat.get("children") or {})
    parent_children = children
    for segment in intermediates:
        if segment not in parent_children:
            raise RuntimeError(f"Tag path segment '{segment}' not found under '{root_id}'.")
        node = dict(parent_children[segment])
        node_children = dict(node.get("children") or {})
        node["children"] = node_children
        parent_children[segment] = node
        parent_children = node_children

    parent_children[name] = {"_id": name, "exclusive": False, "children": {}, "color": ""}
    body = {
        "actions": [
            {
                "_action": "update",
                "_id": root_id,
                "_rev": cat["_rev"],
                "children": children,
                "type": cat.get("type", "format"),
                "exclusive": cat.get("exclusive", False),
                "formatTagLinks": cat.get("formatTagLinks", {}),
                "locationTypes": cat.get("locationTypes", []),
            }
        ]
    }
    _raw_request(app, "patch", "/rest/v2/data/config/tags/tagTrees", body)
    return "~~".join((*path, name))


def catalog_tag_exists(app: VideoIPathApp, *, path: tuple[str, ...], name: str) -> bool:
    if not path:
        return False
    root_id, *intermediates = path
    cat = _tag_category(app, root_id)
    if cat is None:
        return False
    node_children: dict[str, Any] = cat.get("children") or {}
    for segment in intermediates:
        if segment not in node_children:
            return False
        node_children = node_children[segment].get("children") or {}
    return name in node_children


def delete_catalog_tag(app: VideoIPathApp, tag_id: str) -> None:
    """Force-delete a catalog tag (removes it and any resource bindings) if it exists."""
    parts = tag_id.split("~~")
    if len(parts) < 2:
        return
    path = tuple(parts[:-1])
    name = parts[-1]
    if not catalog_tag_exists(app, path=path, name=name):
        return
    _force_delete_tag(app, tag_id)


def _e2e_format_tree_id(app: VideoIPathApp) -> str:
    """Prefer the ``Format`` tree; otherwise the first tree with ``type == format``."""
    items = _tag_trees(app)
    for item in items:
        if item.get("_id") == "Format":
            return "Format"
    for item in items:
        if item.get("type") == "format":
            tree_id = item.get("_id")
            if tree_id:
                return tree_id
    raise RuntimeError("No format tag tree found on the server.")


def _catalog_tag_ids_by_name(app: VideoIPathApp, name: str) -> list[str]:
    """All ``~~``-joined catalog ids whose leaf node matches ``name`` (any tree, any depth)."""
    results: list[str] = []

    def walk(children: dict[str, Any], path: tuple[str, ...]) -> None:
        for key, node in children.items():
            current_path = (*path, key)
            if key == name:
                results.append("~~".join(current_path))
            nested = node.get("children") or {}
            if nested:
                walk(nested, current_path)

    for tree in _tag_trees(app):
        root_id = tree.get("_id")
        if root_id:
            walk(tree.get("children") or {}, (root_id,))
    return results


def create_test_tag(app: VideoIPathApp) -> str:
    """Create the E2E port/vertex test video tag in the catalog (idempotent); return its tag id."""
    return _ensure_e2e_tag(app, TEST_TAG_NAME)


def create_module_test_tag(app: VideoIPathApp) -> str:
    """Create the E2E module test tag in the catalog (idempotent); return its tag id."""
    return _ensure_e2e_tag(app, MODULE_TEST_TAG_NAME)


def delete_e2e_catalog_tags(app: VideoIPathApp) -> None:
    """Force-delete the e2e catalog tags and their bindings (on 2026+ every ``E2E-`` tag, root included)."""
    flat = _flat_tags(app)
    if flat is None:
        for name in (TEST_TAG_NAME, MODULE_TEST_TAG_NAME):
            for tag_id in _catalog_tag_ids_by_name(app, name):
                delete_catalog_tag(app, tag_id)
        return
    e2e_tags = [tag for tag in flat if (tag.get("label") or "").startswith(E2E_PREFIX)]
    # Children before roots: deleting a root first could take its children with it.
    for tag in sorted(e2e_tags, key=lambda tag: tag.get("parentId") is None):
        _force_delete_tag(app, tag["_id"])


# --- Internal --------------------------------------------------------------------------------------


def _vertex_slot(vertex_id: str) -> int:
    """Sort key: the trailing integer of a mock router vertex id (``device59.11.7`` -> 7)."""
    return int(vertex_id.rsplit(".", 1)[-1])


def _raw_request(app: VideoIPathApp, method: str, path: str, body: dict[str, Any]) -> requests.Response:
    """A minimal authenticated REST call (for tag-catalog management, which the package's connector
    allow-list intentionally does not cover)."""
    rc = app._videoipath_connector.rest
    response = getattr(requests, method)(
        rc._build_url(path), json=body, auth=(rc._username, rc._password), verify=rc.verify_ssl_cert
    )
    response.raise_for_status()
    return response


def _tag_trees(app: VideoIPathApp) -> list[dict[str, Any]]:
    try:
        trees = app._videoipath_connector.rest.get("/rest/v2/data/config/tags/tagTrees/**")
    except ValueError:  # no tag trees on this version: 2024 has no tags config, 2026 no tagTrees
        return []
    return trees.data["config"]["tags"]["tagTrees"].get("_items", [])


def _tag_category(app: VideoIPathApp, category: str) -> dict[str, Any] | None:
    for item in _tag_trees(app):
        if item.get("_id") == category:
            return item
    return None


def _ensure_e2e_tag(app: VideoIPathApp, name: str) -> str:
    """Create catalog tag ``name`` under the e2e format root unless it exists; return its tag id."""
    flat = _flat_tags(app)
    if flat is None:
        path = (_e2e_format_tree_id(app),)
        if not catalog_tag_exists(app, path=path, name=name):
            create_catalog_tag(app, path=path, name=name)
        return "~~".join((*path, name))
    root_id = _flat_tag_id(flat, label=E2E_TAG_ROOT_NAME, parent_id=None) or _add_flat_tag(
        app, type="format", label=E2E_TAG_ROOT_NAME, formatTagLinks={}
    )
    return _flat_tag_id(flat, label=name, parent_id=root_id) or _add_flat_tag(
        app, type="tagTreeNode", label=name, parentId=root_id
    )


def _flat_tags(app: VideoIPathApp) -> list[dict[str, Any]] | None:
    """The flat tag catalog of 2026+, or ``None`` on a server without one (2025 tag trees, 2024)."""
    try:
        tags = app._videoipath_connector.rest.get("/rest/v2/data/config/tags/tags/**")
    except ValueError:
        return None
    return tags.data["config"]["tags"]["tags"].get("_items", [])


def _flat_tag_id(tags: list[dict[str, Any]], *, label: str, parent_id: str | None) -> str | None:
    return next((tag["_id"] for tag in tags if tag.get("label") == label and tag.get("parentId") == parent_id), None)


def _add_flat_tag(app: VideoIPathApp, **fields: Any) -> str:
    """Add one tag to the flat catalog (the server keeps the client-chosen UUID); return its id."""
    tag_id = str(uuid4())
    _raw_request(
        app, "patch", "/rest/v2/data/config/tags/tags", {"actions": [{"_action": "add", "_id": tag_id, **fields}]}
    )
    return tag_id


def _force_delete_tag(app: VideoIPathApp, tag_id: str) -> None:
    _raw_request(
        app,
        "post",
        "/rest/v2/actions/status/tags/forceDeleteTag",
        {"header": {"id": 0}, "data": {"tagId": tag_id}},
    )
