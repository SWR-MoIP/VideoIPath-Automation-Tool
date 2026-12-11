"""Focused Inspect app suite: read/write capabilities against a live instance.

Skipped when the live VideoIPath major year is less than 2025 (see e2e conftest).

Every test builds its **own** minimal topology (1–3 mock devices) via the ``topology_builder``
fixture — unique labels/addresses per test. Assertions are scoped to the test's own device ids so
other suites on a shared instance never interfere. ``E2E-`` artifacts persist until the next e2e
session-start sweep.

Run with::

    poetry run test-e2e
"""

from __future__ import annotations

import pytest

from videoipath_automation_tool.apps.inspect import VirtualDeviceSpec
from videoipath_automation_tool.apps.inspect.errors import (
    InspectCommitConflictError,
    InspectCommitError,
    InspectSnapshotReplacedError,
    InspectUnsupportedFieldError,
)
from videoipath_automation_tool.apps.inspect.model.collector import (
    InspectApiDoubleVertexInfo,
    InspectApiSingleVertexInfo,
)
from videoipath_automation_tool.apps.inspect.model.common import InspectSeverity
from videoipath_automation_tool.apps.videoipath_app import VideoIPathApp

from ..helpers import (
    E2E_TAG,
    FetchSpy,
    TopologyBuilder,
    create_module_test_tag,
    create_test_tag,
    discover_port_cursors,
    edges_between,
    router_ports,
    unique_label,
)

pytestmark = pytest.mark.e2e


def test_status_severity_enums_and_device_alarms(app: VideoIPathApp, topology_builder: TopologyBuilder) -> None:
    """Live severities parse to InspectSeverity; mock-driver alarms correlate onto their device."""
    (device_id,) = topology_builder.add_devices([("STATUS-A", 2)])
    app.inspect.refresh()
    device = app.inspect.get_device(device_id)
    assert device is not None

    known = set(InspectSeverity)
    if device.status is not None:
        if device.status.severity is not None:
            assert device.status.severity in known, f"unmapped severity: {device.status.severity!r}"
        if device.status.sa is not None:
            assert device.status.sa in known, f"unmapped sa: {device.status.sa!r}"
    if device.sync_severity is not None:
        assert device.sync_severity in known, f"unmapped sync_severity: {device.sync_severity!r}"

    for edge in app.inspect.edges[:20]:
        status = edge.status
        if status is None:
            continue
        for value in (status.alarm, status.ptp, status.maintenance, status.bandwidth):
            if value is None:
                continue
            assert value in known, f"unmapped edge status value: {value!r}"

    # Newly onboarded mocks may not have raised their driver notice yet; correlate against any
    # device that currently carries the Mock alarm (verified shape on this server).
    mock_carrier = None
    for candidate in app.inspect.devices:
        matches = [alarm for alarm in candidate.alarms if alarm.message == "Mock driver in use"]
        if matches:
            mock_carrier = (candidate, matches[0])
            break
    if mock_carrier is None:
        pytest.skip("No active 'Mock driver in use' alarm on this server right now.")
    carrier, alarm = mock_carrier
    assert alarm.severity is InspectSeverity.NOTICE
    assert carrier.status_message == "Mock driver in use"


def test_skeleton_read_no_hydration(app: VideoIPathApp, topology_builder: TopologyBuilder) -> None:
    id_a, id_b = topology_builder.add_devices([("SKEL-A", 2), ("SKEL-B", 2)])
    topology_builder.link(id_a, id_b)
    app.inspect.refresh()
    with FetchSpy(app.inspect._inspect_api) as spy:
        assert len(edges_between(app, id_a, id_b)) == 2
    assert spy.count == 0


def test_lazy_hydration(app: VideoIPathApp, topology_builder: TopologyBuilder) -> None:
    id_a, id_b = topology_builder.add_devices([("HYD-A", 2), ("HYD-B", 2)])
    app.inspect.refresh()
    assert not app.inspect.is_device_hydrated(id_a)
    with FetchSpy(app.inspect._inspect_api) as spy:
        ports = app.inspect.get_device(id_a).ports
        assert spy.count == 1
        _ = app.inspect.get_device(id_a).ports
        assert spy.count == 1
    assert len(ports) > 0
    assert app.inspect.is_device_hydrated(id_a)
    assert not app.inspect.is_device_hydrated(id_b)


def test_factory_labels_are_unchangeable(app: VideoIPathApp, topology_builder: TopologyBuilder) -> None:
    """Device, port, and vertex factory labels stay on nGraph fDescriptor through user overrides."""
    (device_id,) = topology_builder.add_devices([("FACT-A", 2)])
    user_device_label = topology_builder.labels[device_id]
    app.inspect.refresh()
    device = app.inspect.get_device(device_id)
    assert device is not None
    assert not app.inspect.is_device_hydrated(device_id)

    device_factory = device.factory_label
    assert device_factory
    assert device_factory != user_device_label
    assert device_factory.startswith("Mock device")
    assert not app.inspect.is_device_hydrated(device_id)
    assert app.inventory.get_device(device_id=device_id).factory_label == device_factory

    in_port = next(port for port in device.ports if port.vertex_in is not None)
    out_port = next(port for port in device.ports if port.vertex_out is not None)
    vertex_in = in_port.vertex_in
    vertex_out = out_port.vertex_out
    assert vertex_in is not None and vertex_out is not None

    in_factory = vertex_in.factory_label
    out_factory = vertex_out.factory_label
    assert in_factory and in_factory.startswith("Router In")
    assert out_factory and out_factory.startswith("Router Out")
    assert in_port.factory_label == in_factory
    assert out_port.factory_label == out_factory
    found_in = device.find_vertex_by_factory_label(in_factory)
    assert found_in is not None
    assert found_in.id == vertex_in.id

    override_device = unique_label("FACT-DEV")
    override_vertex = "E2E-override-label"
    app.inspect.update_device(device_id, label=override_device)
    app.inspect.update_vertex(vertex_in.id, label=override_vertex)
    app.inspect.refresh()

    device = app.inspect.get_device(device_id)
    in_port = next(port for port in device.ports if port.vertex_in is not None and port.vertex_in.id == vertex_in.id)
    out_port = next(
        port for port in device.ports if port.vertex_out is not None and port.vertex_out.id == vertex_out.id
    )
    vertex_in = in_port.vertex_in
    vertex_out = out_port.vertex_out
    assert vertex_in is not None and vertex_out is not None

    assert device.label == override_device
    assert device.factory_label == device_factory
    assert vertex_in.label == override_vertex
    assert vertex_in.factory_label == in_factory
    assert vertex_in.factory_label != vertex_in.label
    assert in_port.factory_label == in_factory
    assert in_port.factory_label != vertex_in.label
    assert vertex_out.factory_label == out_factory
    assert out_port.factory_label == out_factory
    found_in = device.find_vertex_by_factory_label(in_factory)
    assert found_in is not None
    assert found_in.id == vertex_in.id
    assert device.find_vertex_by_factory_label(override_vertex) is None


def test_connectivity_graph(app: VideoIPathApp, topology_builder: TopologyBuilder) -> None:
    hub, id_b, id_c = topology_builder.add_devices([("HUB-A", 2), ("HUB-B", 2), ("HUB-C", 2)])
    topology_builder.link(hub, id_b)
    topology_builder.link(hub, id_c)
    app.inspect.refresh()
    linked = {device.label for device in app.inspect.get_device(hub).linked_devices}
    assert linked == {topology_builder.labels[id_b], topology_builder.labels[id_c]}


def test_incoming_edge_visible_on_target(app: VideoIPathApp, topology_builder: TopologyBuilder) -> None:
    """A single directed edge A -> B is exposed on B (device, port, linked devices), not only on A."""
    id_a, id_b = topology_builder.add_devices([("INCOMING-A", 2), ("INCOMING-B", 2)])
    cursors = discover_port_cursors(app, [id_a, id_b])
    a_out, _ = cursors[id_a].next_port()
    _, b_in = cursors[id_b].next_port()
    with app.inspect.transaction() as tx:
        tx.connect(a_out, b_in, bidirectional=False)
        tx.commit()
    app.inspect.refresh()

    (edge,) = edges_between(app, id_a, id_b)
    assert edge.from_device is not None and edge.from_device.id == id_a
    assert edge.to_port is not None
    target = app.inspect.get_device(id_b)
    assert edge.id in {e.id for e in target.edges}
    assert edge.id in {e.id for e in edge.to_port.edges}
    assert id_a in {device.id for device in target.linked_devices}


def test_edge_pair_refresh(app: VideoIPathApp, topology_builder: TopologyBuilder) -> None:
    id_a, id_b = topology_builder.add_devices([("EDGE-A", 2), ("EDGE-B", 2)])
    topology_builder.link(id_a, id_b)
    app.inspect.refresh()
    edge_id = edges_between(app, id_a, id_b)[0].id
    result = app.inspect.update_edge(edge_id, weight=7)
    assert result.ok
    assert any(edge.id == edge_id for edge in app.inspect.edges)


def test_transaction_atomicity(app: VideoIPathApp, topology_builder: TopologyBuilder) -> None:
    """A commit the server rejects applies none of its changes.

    The rejected change is an edge between vertices that do not exist. Removing an unknown id is no
    rejection to rely on: 2025.4.9 rejected it, 2025.4.27 and 2026.4.2 ignore it and commit.
    """
    id_a, id_b = topology_builder.add_devices([("ATOM-A", 2), ("ATOM-B", 2)])
    topology_builder.link(id_a, id_b)
    app.inspect.refresh()
    edge = edges_between(app, id_a, id_b)[0]
    weight = edge.weight
    with pytest.raises(InspectCommitError), app.inspect.transaction() as tx:
        tx.update_edge(edge.id, weight=(weight or 0) + 13)
        tx.connect("e2e-missing.0.1", "e2e-missing.0.2", bidirectional=False)
        tx.commit()
    app.inspect.refresh()
    (edge_after,) = [e for e in app.inspect.edges if e.id == edge.id]
    assert edge_after.weight == weight


def test_conflict_detection(app: VideoIPathApp, topology_builder: TopologyBuilder) -> None:
    id_a, id_b = topology_builder.add_devices([("CONF-A", 2), ("CONF-B", 2)])
    topology_builder.link(id_a, id_b)
    app.inspect.refresh()
    edge_id = edges_between(app, id_a, id_b)[0].id
    tx = app.inspect.transaction()
    tx.update_edge(edge_id, weight=21)
    other = VideoIPathApp()
    other.inspect.update_edge(edge_id, weight=9)
    with pytest.raises(InspectCommitConflictError) as exc:
        tx.commit()
    assert any(conflict.entity_id == edge_id for conflict in exc.value.conflicts)
    tx.rebase()
    tx.commit()


def test_assign_tag_to_port(app: VideoIPathApp, topology_builder: TopologyBuilder) -> None:
    (device_id,) = topology_builder.add_devices([("TAG-A", 2)])
    tag_id = create_test_tag(app)
    app.inspect.refresh()
    device = app.inspect.get_device(device_id)
    assert device is not None
    _out, in_vertex = router_ports(device)[0]
    result = app.inspect.update_vertex(in_vertex, tags=[tag_id])
    assert result.ok
    app.inspect.refresh()
    port = next(
        port
        for port in app.inspect.get_device(device_id).ports
        if port.vertex_in is not None and port.vertex_in.id == in_vertex
    )
    assert tag_id in port.tags


def test_assign_and_unassign_module_tag(app: VideoIPathApp, topology_builder: TopologyBuilder) -> None:
    (device_id,) = topology_builder.add_devices([("MOD-TAG-A", 2)])
    tag_id = create_module_test_tag(app)
    app.inspect.refresh()
    device = app.inspect.get_device(device_id)
    assert device is not None
    assert device.modules
    module = device.modules[0]
    module_id = module.id

    module.tags = [tag_id]
    result = app.inspect.update(module)
    assert result.ok

    app.inspect.refresh()
    module = app.inspect.get_device(device_id).get_module(module_id)
    assert module is not None
    assert tag_id in module.tags

    module.tags = []
    result = app.inspect.update(module)
    assert result.ok

    app.inspect.refresh()
    module = app.inspect.get_device(device_id).get_module(module_id)
    assert module is not None
    assert tag_id not in module.tags


def test_update_vertex_fields(app: VideoIPathApp, topology_builder: TopologyBuilder) -> None:
    (device_id,) = topology_builder.add_devices([("VTX-A", 2)])
    app.inspect.refresh()
    device = app.inspect.get_device(device_id)
    assert device is not None
    _out, vertex_id = router_ports(device)[0]
    alert_filter = "0:*:e2e-alarm:*"
    result = app.inspect.update_vertex(
        vertex_id,
        label="E2E Router In",
        description="E2E vertex description",
        use_as_endpoint=True,
        active=True,
        sips_mode="SIPSAuto",
        control_props={"configPriority": "high", "onlyInitial": True},
        extra_alert_filters=[alert_filter],
        custom={"e2e-param": "e2e-value"},
        park_port=7,
    )
    assert result.ok

    app.inspect.refresh()
    port = next(
        port
        for port in app.inspect.get_device(device_id).ports
        if port.vertex_in is not None and port.vertex_in.id == vertex_id
    )
    vertex = port.vertex_in
    assert vertex is not None
    assert vertex.label == "E2E Router In"
    assert vertex.description == "E2E vertex description"
    assert vertex.use_as_endpoint is True
    assert vertex.active is True
    assert vertex.sips_mode == "SIPSAuto"
    assert vertex.control_props is not None
    assert vertex.control_props.configPriority == "high"
    assert vertex.control_props.onlyInitial is True
    assert alert_filter in vertex.extra_alert_filters
    assert vertex.custom.get("e2e-param") == "e2e-value"
    assert vertex.park_port == 7
    assert vertex.vertex_kind == "router"
    assert vertex.type_fields is not None and vertex.type_fields.type == "router"
    assert vertex.factory_label
    assert vertex.factory_label != vertex.label
    assert vertex.factory_label.startswith("Router")


def test_device_placement(app: VideoIPathApp, topology_builder: TopologyBuilder) -> None:
    (device_id,) = topology_builder.add_devices([("PLACE-A", 2)])
    x, y = topology_builder.origin[0] + 150, topology_builder.origin[1] + 150
    app.inspect.place_device(device_id, x, y)
    app.inspect.refresh()
    coords = app.inspect.get_device(device_id).coordinates
    assert coords is not None and coords["x"] == x and coords["y"] == y


def test_disconnect_reconnect_cycle(app: VideoIPathApp, topology_builder: TopologyBuilder) -> None:
    id_a, id_b = topology_builder.add_devices([("CYC-A", 2), ("CYC-B", 2)])
    topology_builder.link(id_a, id_b)
    app.inspect.refresh()
    directed = [tuple(edge.id.split("::", 1)) for edge in edges_between(app, id_a, id_b)]
    assert directed
    for from_vertex, to_vertex in directed:
        app.inspect.disconnect(from_vertex, to_vertex, bidirectional=False)
    app.inspect.refresh()
    assert not edges_between(app, id_a, id_b)
    for from_vertex, to_vertex in directed:
        app.inspect.connect(from_vertex, to_vertex, bidirectional=False)
    app.inspect.refresh()
    assert len(edges_between(app, id_a, id_b)) == len(directed)


def test_full_vs_skeleton_equivalence(app: VideoIPathApp, topology_builder: TopologyBuilder) -> None:
    id_a, id_b, id_c = topology_builder.add_devices([("EQ-A", 2), ("EQ-B", 2), ("EQ-C", 2)])
    topology_builder.link(id_a, id_b)
    topology_builder.link(id_b, id_c)

    def graph_view() -> dict[str, tuple[str | None, frozenset[str | None]]]:
        return {
            device_id: (
                app.inspect.get_device(device_id).label,
                frozenset(device.label for device in app.inspect.get_device(device_id).linked_devices),
            )
            for device_id in (id_a, id_b, id_c)
        }

    try:
        app.inspect.refresh(load="skeleton")
        app.inspect.preload([id_a, id_b, id_c])
        skeleton = graph_view()
        app.inspect.refresh(load="full")
        full = graph_view()
        assert skeleton == full
    finally:
        app.inspect.refresh(load="skeleton")


def test_redundant_service_exposes_main_and_spare(app: VideoIPathApp) -> None:
    """A redundant booking is one service whose unqualified accessors read the main path."""
    app.inspect.refresh()
    services = app.inspect.services
    if not services:
        pytest.skip("No services on this server.")
    assert len({service.booking_id for service in services}) == len(services)
    redundant = [service for service in services if service.is_redundant]
    if not redundant:
        pytest.skip("No redundant booking on this server.")
    for service in redundant:
        assert service.is_main is True
        assert service.main_path is not None and service.spare_path is not None
        assert service.spare_path.is_main is False
        assert [device.id for device in service.path_devices] == [device.id for device in service.main_path.devices]


def test_services_skeleton_matches_full(app: VideoIPathApp) -> None:
    """Skeleton and full mode expose the same service endpoints, status and path."""

    def facts() -> dict[str, tuple[str | None, str | None, bool, tuple[str, ...], int]]:
        return {
            service.booking_id: (
                service.path_item.serviceFields.fromPid,
                service.path_item.serviceFields.toPid,
                service.status is not None,
                tuple(device.id for device in service.path_devices),
                len(service.path_item.path),
            )
            for service in app.inspect.services
        }

    try:
        app.inspect.refresh(load="skeleton")
        skeleton = facts()
        if not skeleton:
            pytest.skip("No services on this server.")
        app.inspect.refresh(load="full")
        assert facts() == skeleton
        assert all(
            from_pid and to_pid and has_status and devices and hops
            for from_pid, to_pid, has_status, devices, hops in skeleton.values()
        )
    finally:
        app.inspect.refresh(load="skeleton")


def test_alarm_message_joins_title_and_details(app: VideoIPathApp) -> None:
    """Every active alarm's message is the GUI text: non-empty title and details joined with ': '."""
    app.inspect.refresh()
    alarms = [alarm for device in app.inspect.devices for alarm in device.alarms]
    if not alarms:
        pytest.skip("No active alarms on this server.")
    for alarm in alarms:
        parts = [part for part in (alarm.title, alarm.details) if part]
        assert alarm.message == (": ".join(parts) or None)


def test_unsupported_vertex_field_is_rejected(app: VideoIPathApp) -> None:
    """A typeFields key the edit form does not have is rejected and nothing is staged."""
    app.inspect.refresh()
    snapshot = app.inspect._get_snapshot()
    codec_out_id: str | None = None
    ip_id: str | None = None
    pending: list[str] = []

    def consider(found: dict) -> None:
        nonlocal codec_out_id, ip_id
        for vertex_id, item in found.items():
            fields = item.fields.typeFields
            if fields is None:
                continue
            extra = fields.model_extra or {}
            if codec_out_id is None and fields.type == "codec":
                specific = extra.get("specific")
                if isinstance(specific, dict) and "sdpSupport" not in specific and "isIgmpSource" not in specific:
                    codec_out_id = vertex_id
            if ip_id is None and fields.type == "ip":
                present = fields.model_fields_set | set(extra)
                if "supportsVxlanCfg" not in present and "supportsPseudoWiresCfg" not in present:
                    ip_id = vertex_id

    for device in app.inspect.devices:
        if codec_out_id is not None and ip_id is not None:
            break
        for port in device.ports:
            info = port.indexed.port.parsed_vertex_info
            if isinstance(info, InspectApiSingleVertexInfo) and info.id:
                pending.append(info.id)
            elif isinstance(info, InspectApiDoubleVertexInfo):
                pending.extend(side.id for side in (info.out, info.in_) if side is not None and side.id)
        if pending:
            consider(snapshot.get_vertex_details_many(pending))
            pending.clear()
    if codec_out_id is None and ip_id is None:
        pytest.skip("No codec-out or IP vertex on this server.")

    if codec_out_id is not None:
        vertex = snapshot.get_vertex(codec_out_id)
        assert vertex is not None
        with pytest.raises(InspectUnsupportedFieldError):
            vertex.sdp_support = True
        assert vertex.sdp_support is None
        assert snapshot.get_staged_edits("vertex", codec_out_id) == {}

    if ip_id is not None:
        vertex = snapshot.get_vertex(ip_id)
        assert vertex is not None
        with pytest.raises(InspectUnsupportedFieldError):
            vertex.supports_vxlan = True
        with pytest.raises(InspectUnsupportedFieldError):
            vertex.supports_pseudo_wires = True
        assert vertex.supports_vxlan is None
        assert snapshot.get_staged_edits("vertex", ip_id) == {}


def test_bidirectional_port_exposes_both_directions(app: VideoIPathApp) -> None:
    """A double port with no nested vertexType still exposes vertex_out and vertex_in."""
    app.inspect.refresh()
    app.inspect.preload()
    for device in app.inspect.devices:
        for port in device.ports:
            if not port.is_bidirectional:
                continue
            assert port.vertex_out is not None and port.vertex_out.vertex_type == "Out"
            assert port.vertex_in is not None and port.vertex_in.vertex_type == "In"
            return
    pytest.skip("No bidirectional port on this server.")


def test_refresh_rejects_writes_on_the_previous_object(app: VideoIPathApp, topology_builder: TopologyBuilder) -> None:
    """A device fetched before refresh() stays readable; changing it requires a re-fetch."""
    (device_id,) = topology_builder.add_devices([("LIFE-A", 1)])
    app.inspect.refresh()
    device = app.inspect.get_device(device_id)
    assert device is not None
    label = device.label

    app.inspect.refresh()
    with pytest.raises(InspectSnapshotReplacedError, match="re-fetch the object after refresh"):
        device.label = unique_label("OLD")
    assert device.label == label

    fresh = app.inspect.get_device(device_id)
    assert fresh is not None and fresh is not device
    updated = unique_label("NEW")
    fresh.label = updated
    result = app.inspect.update(fresh)
    assert result.ok
    app.inspect.refresh()
    assert app.inspect.get_device(device_id).label == updated


def test_create_virtual_device(app: VideoIPathApp, e2e_map_origins) -> None:
    templates = app.inspect.list_port_templates()
    if not templates:
        pytest.skip("No port templates available on this server.")
    by_id = {template.id: template for template in templates}
    # Prefer a known pair from the docs example; otherwise pick any two templates.
    if "ip_in" in by_id and "ip_out" in by_id:
        spec = VirtualDeviceSpec.from_ports(("ip_in", 1), ("ip_out", 1))
    else:
        first = templates[0]
        second = templates[1] if len(templates) > 1 else templates[0]
        spec = VirtualDeviceSpec.from_ports((first.id, 1), (second.id, 1))

    device = app.inspect.create_virtual_device(spec)
    assert device.is_virtual is True
    label = unique_label("VIRTUAL")
    device.label = label
    device.tags = [E2E_TAG, "virtual"]
    app.inspect.update(device)
    x, y = next(e2e_map_origins)
    app.inspect.place_device(device.id, x=x, y=y)
    app.inspect.refresh()
    loaded = app.inspect.get_device(device.id)
    assert loaded is not None
    assert loaded.label == label
    assert loaded.coordinates is not None
    assert loaded.coordinates["x"] == x and loaded.coordinates["y"] == y


def test_remove_virtual_device(app: VideoIPathApp) -> None:
    """Removing a virtual device drops its topology node and its ``virtualDevices`` definition."""
    templates = {template.id for template in app.inspect.list_port_templates()}
    if not {"ip_in", "ip_out"} <= templates:
        pytest.skip("Port templates ip_in/ip_out not available on this server.")
    device = app.inspect.create_virtual_device(VirtualDeviceSpec.from_ports(("ip_in", 1), ("ip_out", 1)))
    device.label = unique_label("VIRTUAL-RM")
    app.inspect.update(device)  # labelled first, so the next sweep catches it if removal fails

    assert app.inspect.remove_device_from_topology(device.id).ok is True
    app.inspect.refresh()
    assert app.inspect.get_device(device.id) is None
    definitions = {definition.id for definition in app.inspect._inspect_api.get_virtual_devices()}
    assert device.id not in definitions
