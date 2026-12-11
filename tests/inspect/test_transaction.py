"""Transaction unit tests with a fake API (offline).

Covers staging + intent application, payload-shape assertions against the verified write forms,
the three-flag commit result, conflict detection (compare-and-commit), the ``check_conflicts=False``
bypass, ``rebase``, and the post-commit targeted-refresh hook derivation.
"""

from __future__ import annotations

import copy
from types import SimpleNamespace
from typing import Any

import pytest

from videoipath_automation_tool.apps.inspect.errors import (
    InspectCommitConflictError,
    InspectCommitError,
    InspectEntityNotFoundError,
    InspectUnsupportedFieldError,
)
from videoipath_automation_tool.apps.inspect.model.actions import (
    InspectApiLookupEdgeResponseItem,
    InspectApiLookupInspectDeviceResponse,
    InspectApiLookupVertexResponseData,
)
from videoipath_automation_tool.apps.inspect.model.update_topology import InspectApiUpdateTopologyResponse
from videoipath_automation_tool.apps.inspect.transaction import InspectTransaction

from .conftest import load_fixture

_OK_HEADER = {
    "auth": True,
    "caption": "OK",
    "code": "OK",
    "errorCodes": [],
    "errorDetails": [],
    "id": "0",
    "msg": [],
    "ok": True,
    "user": "api-user",
}

A_OUT = "device12.1.Ethernet1.out"
B_IN = "device7.0.swp1.in"
EDGE_ID = f"{A_OUT}::{B_IN}"


# --- Staging + payload shape ---


def test_connect_builds_edge_payload() -> None:
    api = FakeAPI()
    with _txn(api) as tx:
        tx.connect(A_OUT, B_IN, bidirectional=False, weight=10)
        tx.commit()
    delta = api.update_calls[0]
    assert list(delta.replaceEdges) == [EDGE_ID]
    edge = delta.replaceEdges[EDGE_ID]
    assert edge.fromId == A_OUT and edge.toId == B_IN
    assert edge.weight == 10 and edge.capacity == 65535 and edge.redundancyMode == "Any"


def test_connect_bidirectional_stages_reverse_edge() -> None:
    api = FakeAPI()
    with _txn(api) as tx:
        tx.connect(A_OUT, B_IN, bidirectional=True)
        tx.commit()
    keys = set(api.update_calls[0].replaceEdges)
    assert keys == {EDGE_ID, "device7.0.swp1.out::device12.1.Ethernet1.in"}


def test_connect_existing_edge_requires_overwrite() -> None:
    api = FakeAPI()
    api.edges[EDGE_ID] = _edge_item()
    with _txn(api) as tx, pytest.raises(ValueError, match="already exists"):
        tx.connect(A_OUT, B_IN, bidirectional=False)


def test_update_edge_applies_intent() -> None:
    api = FakeAPI()
    api.edges[EDGE_ID] = _edge_item()
    with _txn(api) as tx:
        tx.update_edge(EDGE_ID, weight=42)
        tx.commit()
    assert api.update_calls[0].replaceEdges[EDGE_ID].weight == 42


def test_update_edge_missing_raises_not_found() -> None:
    api = FakeAPI()
    with _txn(api) as tx, pytest.raises(InspectEntityNotFoundError):
        tx.update_edge(EDGE_ID, weight=42)


def test_update_edge_sets_all_config_fields() -> None:
    api = FakeAPI()
    api.edges[EDGE_ID] = _edge_item()
    with _txn(api) as tx:
        tx.update_edge(
            EDGE_ID,
            label="A -> B",
            description="link",
            include_formats=["fmt-a"],
            exclude_formats=["fmt-b"],
            conflict_priority="high",
            bandwidth_weight_factor=5,
            weight_per_service=3,
        )
        tx.commit()
    form = api.update_calls[0].replaceEdges[EDGE_ID]
    assert form.descriptor.label == "A -> B" and form.descriptor.desc == "link"
    assert form.includeFormats == ["fmt-a"] and form.excludeFormats == ["fmt-b"]
    assert form.conflictPri == 1  # "high" mapped to the on-wire int
    assert form.weightFactors["bandwidth"]["weight"] == 5
    assert form.weightFactors["service"]["weight"] == 3
    assert form.weightFactors["service"]["max"] == 100  # untouched sub-value preserved


def test_update_edge_also_opposite_stages_reverse() -> None:
    opposite_id = "device7.0.swp1.out::device12.1.Ethernet1.in"
    api = FakeAPI()
    api.edges[EDGE_ID] = _edge_item()
    api.edges[opposite_id] = _edge_item()
    with _txn(api) as tx:
        tx.update_edge(EDGE_ID, weight=7, also_opposite=True)
        tx.commit()
    replaced = api.update_calls[0].replaceEdges
    assert set(replaced) == {EDGE_ID, opposite_id}
    assert replaced[EDGE_ID].weight == 7 and replaced[opposite_id].weight == 7


def test_update_edge_also_opposite_missing_raises() -> None:
    api = FakeAPI()
    api.edges[EDGE_ID] = _edge_item()
    with _txn(api) as tx, pytest.raises(InspectEntityNotFoundError):
        tx.update_edge(EDGE_ID, weight=7, also_opposite=True)


def test_update_device_only_changes_label_when_set() -> None:
    api = FakeAPI()
    api.devices["device12"] = _device_response(label="Original", icon_type="switch")
    with _txn(api) as tx:
        tx.update_device("device12", icon_type="router")
        tx.commit()
    form = api.update_calls[0].replaceDevices["device12"]
    assert form.descriptor.label == "Original"  # round-tripped, not cleared (descriptor mandatory)
    assert form.iconType == "router"


def test_update_device_sets_label() -> None:
    api = FakeAPI()
    api.devices["device12"] = _device_response(label="Original")
    with _txn(api) as tx:
        tx.update_device("device12", label="BU-LEAF-A")
        tx.commit()
    assert api.update_calls[0].replaceDevices["device12"].descriptor.label == "BU-LEAF-A"


def test_update_device_sets_all_edit_fields() -> None:
    api = FakeAPI()
    api.devices["device12"] = _device_response(label="Original")
    with _txn(api) as tx:
        tx.update_device("device12", description="Spine A", site_id="site-a", icon_size="large")
        tx.commit()
    form = api.update_calls[0].replaceDevices["device12"]
    assert form.descriptor.desc == "Spine A"
    assert form.siteId == "site-a"
    assert form.iconSize == "large"
    assert form.descriptor.label == "Original"  # untouched


def test_place_device_sets_coordinates() -> None:
    api = FakeAPI()
    api.devices["device12"] = _device_response()
    with _txn(api) as tx:
        tx.place_device("device12", 1600, 9050)
        tx.commit()
    assert api.update_calls[0].replaceDevices["device12"].coordinates == {"x": 1600, "y": 9050}


def test_update_vertex_sets_endpoint() -> None:
    api = FakeAPI()
    api.vertices[A_OUT] = _vertex_data()
    with _txn(api) as tx:
        tx.update_vertex(A_OUT, use_as_endpoint=True)
        tx.commit()
    assert api.update_calls[0].replaceVertices[A_OUT].useAsEndpoint is True


def test_update_vertex_assigns_tags_as_local() -> None:
    # Port tag assignment goes to localAssignedTags, not the plain fields.tags list.
    api = FakeAPI()
    api.vertices[A_OUT] = _vertex_data()
    with _txn(api) as tx:
        tx.update_vertex(A_OUT, tags=["Video~~T"])
        tx.commit()
    form = api.update_calls[0].replaceVertices[A_OUT]
    assert form.localAssignedTags == ["Video~~T"]
    assert form.tags == []


def test_update_vertex_sets_description() -> None:
    api = FakeAPI()
    api.vertices[A_OUT] = _vertex_data()
    with _txn(api) as tx:
        tx.update_vertex(A_OUT, description="Router input")
        tx.commit()
    assert api.update_calls[0].replaceVertices[A_OUT].desc == "Router input"


def test_update_vertex_sets_active_and_sips_mode() -> None:
    api = FakeAPI()
    api.vertices[A_OUT] = _vertex_data()
    with _txn(api) as tx:
        tx.update_vertex(A_OUT, active=False, sips_mode="SIPSAuto")
        tx.commit()
    form = api.update_calls[0].replaceVertices[A_OUT]
    assert form.active is False
    assert form.sipsMode == "SIPSAuto"


def test_update_vertex_sets_control_props_from_dict() -> None:
    api = FakeAPI()
    api.vertices[A_OUT] = _vertex_data()
    with _txn(api) as tx:
        tx.update_vertex(A_OUT, control_props={"configPriority": "high", "onlyInitial": True})
        tx.commit()
    form = api.update_calls[0].replaceVertices[A_OUT]
    assert form.controlProps is not None
    assert form.controlProps.configPriority == "high"
    assert form.controlProps.onlyInitial is True


def test_update_vertex_sets_extra_alert_filters_and_custom() -> None:
    api = FakeAPI()
    api.vertices[A_OUT] = _vertex_data()
    with _txn(api) as tx:
        tx.update_vertex(
            A_OUT,
            extra_alert_filters=["alarm-point-a"],
            custom={"param-a": "value-a"},
        )
        tx.commit()
    form = api.update_calls[0].replaceVertices[A_OUT]
    assert form.extraAlertFilters == ["alarm-point-a"]
    assert form.custom == {"param-a": "value-a"}


def test_update_vertex_sets_park_port() -> None:
    api = FakeAPI()
    api.vertices[A_OUT] = _router_vertex_data()
    with _txn(api) as tx:
        tx.update_vertex(A_OUT, park_port=99)
        tx.commit()
    form = api.update_calls[0].replaceVertices[A_OUT]
    assert form.typeFields is not None
    assert form.typeFields.parkPort == 99


def test_update_vertex_sets_ip_typefields() -> None:
    api = FakeAPI()
    api.vertices[A_OUT] = _vertex_data()  # the IP vertex fixture (typeFields populated)
    with _txn(api) as tx:
        tx.update_vertex(A_OUT, ip_address="10.0.0.1", vlan_id="100", public=True, supports_igmp=False)
        tx.commit()
    form = api.update_calls[0].replaceVertices[A_OUT]
    assert form.typeFields is not None
    assert form.typeFields.ipAddress == "10.0.0.1"
    assert form.typeFields.vlanId == "100"
    assert form.typeFields.public is True
    assert form.typeFields.supportsIgmpCfg is False


def test_update_vertex_rejects_type_fields_missing_from_the_form() -> None:
    api = FakeAPI()
    api.vertices[A_OUT] = _codec_out_vertex_data()
    with _txn(api) as tx:
        with pytest.raises(InspectUnsupportedFieldError):
            tx.update_vertex(A_OUT, sdp_support=True)
        assert tx.staged == []
        with pytest.raises(InspectUnsupportedFieldError):
            tx.update_vertex(A_OUT, intents={"typeFields.specific.isIgmpSource": True})
        assert tx.staged == []
        tx.update_vertex(A_OUT, codec_format="Audio", control="full")
        tx.commit()
    form = api.update_calls[0].replaceVertices[A_OUT]
    assert form.typeFields is not None
    generic = (form.typeFields.model_extra or {})["generic"]
    assert generic["codecFormat"] == "Audio"
    assert "sdpSupport" not in (form.typeFields.model_extra or {}).get("specific", {})
    assert form.controlProps is not None and form.controlProps.onlyInitial is False

    api = FakeAPI()
    api.vertices[A_OUT] = _vertex_data()
    with _txn(api) as tx:
        tx.update_vertex(A_OUT, label="kept")
        with pytest.raises(InspectUnsupportedFieldError) as raised:
            tx.update_vertex(A_OUT, supports_vxlan=True)
        assert raised.value.field == "typeFields.supportsVxlanCfg"
        with pytest.raises(InspectUnsupportedFieldError):
            tx.update_vertex(A_OUT, supports_pseudo_wires=True)
        assert tx.staged == [("vertex", A_OUT)]
        tx.commit()
    form = api.update_calls[0].replaceVertices[A_OUT]
    assert form.label == "kept"
    assert form.typeFields is not None
    assert "supportsVxlanCfg" not in form.typeFields.model_fields_set
    assert "supportsVxlanCfg" not in (form.typeFields.model_extra or {})
    assert "supportsPseudoWiresCfg" not in (form.typeFields.model_extra or {})


@pytest.mark.parametrize(
    "intents",
    [
        {"typeFields.specific": {"sdpSupport": True}},
        {"typeFields": {"type": "codec", "specific": {"sdpSupport": True}}},
    ],
)
def test_update_vertex_rejects_unsupported_nested_intents(intents: dict[str, Any]) -> None:
    api = FakeAPI()
    api.vertices[A_OUT] = _codec_out_vertex_data()
    tx = _txn(api)
    with pytest.raises(InspectUnsupportedFieldError) as raised:
        tx.update_vertex(A_OUT, intents=intents)
    assert raised.value.field == "typeFields.specific.sdpSupport"
    assert tx.staged == []
    assert api.update_calls == []


def test_rebase_rejects_vertex_intents_no_longer_supported() -> None:
    api = FakeAPI()
    fixture = load_fixture("lookup_inspect_codec_vertex_by_id.json")
    api.vertices[A_OUT] = InspectApiLookupVertexResponseData.model_validate(fixture["data"])
    tx = _txn(api)
    tx.update_vertex(A_OUT, sdp_support=False)
    api.vertices[A_OUT] = _codec_out_vertex_data()
    with pytest.raises(InspectCommitConflictError):
        tx.commit()
    with pytest.raises(InspectUnsupportedFieldError) as raised:
        tx.rebase()
    assert raised.value.field == "typeFields.specific.sdpSupport"
    assert api.update_calls == []


def test_commit_revalidates_mutated_nested_vertex_intents() -> None:
    api = FakeAPI()
    api.vertices[A_OUT] = _codec_out_vertex_data()
    specific: dict[str, Any] = {"type": "video"}
    tx = _txn(api)
    tx.update_vertex(A_OUT, intents={"typeFields.specific": specific})
    specific["sdpSupport"] = True
    with pytest.raises(InspectUnsupportedFieldError):
        tx.commit()
    assert api.update_calls == []


def test_supported_parent_intents_preserve_opaque_payloads() -> None:
    api = FakeAPI()
    api.vertices[A_OUT] = _codec_out_vertex_data()
    tx = _txn(api)
    tx.update_vertex(
        A_OUT,
        intents={"typeFields.generic": {"codecFormat": "Audio", "partnerConfig": {"customSetting": True}}},
    )
    tx.commit()
    generic = api.update_calls[0].replaceVertices[A_OUT].typeFields.model_extra["generic"]
    assert generic["codecFormat"] == "Audio"
    assert generic["partnerConfig"] == {"customSetting": True}


def test_remove_appends_to_remove_list() -> None:
    api = FakeAPI()
    with _txn(api) as tx:
        tx.remove(EDGE_ID)
        tx.commit()
    assert api.update_calls[0].remove == [EDGE_ID]


def test_remove_virtual_device_id_classified_as_device() -> None:
    from videoipath_automation_tool.apps.inspect.transaction import _DEVICE, _EDGE, _VERTEX, _device_of, _entity_kind

    assert _entity_kind("virtual.2") == _DEVICE
    assert _entity_kind("virtual.2.0.1") == _VERTEX
    assert _entity_kind("device12") == _DEVICE
    assert _entity_kind("device12.1.Ethernet1.out") == _VERTEX
    assert _entity_kind(EDGE_ID) == _EDGE
    assert _device_of("virtual.2.0.1") == "virtual.2"
    assert _device_of("device12.1.Ethernet1.out") == "device12"

    api = FakeAPI()
    with _txn(api) as tx:
        tx.remove("virtual.2")
        tx.commit()
    assert api.update_calls[0].remove == ["virtual.2"]


def test_disconnect_removes_both_directions() -> None:
    api = FakeAPI()
    with _txn(api) as tx:
        tx.disconnect(A_OUT, B_IN, bidirectional=True)
        tx.commit()
    assert set(api.update_calls[0].remove) == {EDGE_ID, "device7.0.swp1.out::device12.1.Ethernet1.in"}


# --- Commit result / failure ---


def test_commit_success_returns_result() -> None:
    api = FakeAPI()
    api.edges[EDGE_ID] = _edge_item()
    with _txn(api) as tx:
        tx.update_edge(EDGE_ID, weight=5)
        result = tx.commit()
    assert result.ok is True
    assert result.applied_ids == [EDGE_ID]


def test_commit_failure_raises_commit_error() -> None:
    api = FakeAPI()
    api.update_response = InspectApiUpdateTopologyResponse.model_validate(
        load_fixture("update_topology_fail_remove.json")
    )
    with _txn(api) as tx:
        tx.remove("nonexistent-edge-id-xyz")
        with pytest.raises(InspectCommitError) as exc:
            tx.commit()
    assert "non-existent" in str(exc.value)


def test_empty_commit_rejected() -> None:
    api = FakeAPI()
    tx = _txn(api)
    with pytest.raises(ValueError, match="Nothing staged"):
        tx.commit()


# --- Conflict detection ---


def test_conflict_detected_on_baseline_change() -> None:
    api = FakeAPI()
    api.edges[EDGE_ID] = _edge_item(weight=1)
    tx = _txn(api)
    tx.update_edge(EDGE_ID, weight=99)
    api.edges[EDGE_ID] = _edge_item(weight=5)  # concurrent out-of-band change
    with pytest.raises(InspectCommitConflictError) as exc:
        tx.commit()
    conflict = exc.value.conflicts[0]
    assert conflict.entity_id == EDGE_ID
    assert "weight" in conflict.field_diffs
    assert conflict.field_diffs["weight"] == (1, 5)
    assert not api.update_calls  # nothing sent


def test_conflict_check_bypass() -> None:
    api = FakeAPI()
    api.edges[EDGE_ID] = _edge_item(weight=1)
    tx = _txn(api)
    tx.update_edge(EDGE_ID, weight=99)
    api.edges[EDGE_ID] = _edge_item(weight=5)
    tx.commit(check_conflicts=False)
    assert api.update_calls  # sent despite the change


def test_conflict_when_entity_vanishes() -> None:
    api = FakeAPI()
    api.edges[EDGE_ID] = _edge_item()
    tx = _txn(api)
    tx.update_edge(EDGE_ID, weight=7)
    api.edges.clear()  # removed out-of-band
    with pytest.raises(InspectCommitConflictError) as exc:
        tx.commit()
    assert "__exists__" in exc.value.conflicts[0].field_diffs


def test_rebase_refetches_baseline() -> None:
    api = FakeAPI()
    api.edges[EDGE_ID] = _edge_item(weight=1)
    tx = _txn(api)
    tx.update_edge(EDGE_ID, weight=99)
    api.edges[EDGE_ID] = _edge_item(weight=5)
    with pytest.raises(InspectCommitConflictError):
        tx.commit()
    tx.rebase()
    tx.commit()  # now baseline == server, no conflict
    assert api.update_calls[0].replaceEdges[EDGE_ID].weight == 99


# --- Post-commit refresh hook derivation ---


def test_post_commit_refresh_derives_affected_ids() -> None:
    api = FakeAPI()
    snapshot = FakeSnapshot()
    with _txn(api, snapshot=snapshot) as tx:
        tx.connect(A_OUT, B_IN, bidirectional=True)
        tx.commit()
    call = snapshot.calls[0]
    assert set(call["pair_ids"]) == {"device12::device7", "device7::device12"}
    assert call["device_ids"] == []
    assert call["mark_paths_stale"] is True


def test_post_commit_refresh_gets_what_the_commit_changed() -> None:
    """The refresh waits for the collector to show these (device fields, added and removed edges)."""
    api = FakeAPI()
    api.devices["device12"] = _device_response(label="Original")
    api.edges[EDGE_ID] = _edge_item()
    snapshot = FakeSnapshot()
    with _txn(api, snapshot=snapshot) as tx:
        tx.update_device("device12", label="Renamed", tags=["vipat-e2e"])
        tx.remove(EDGE_ID)
        tx.connect("device12.1.Ethernet2.out", "device7.0.swp2.in", bidirectional=False)
        tx.commit()
    call = snapshot.calls[0]
    assert call["expected_device_fields"] == {"device12": {"descriptor.label": "Renamed", "tags": ["vipat-e2e"]}}
    assert call["expected_edges"] == {EDGE_ID: False, "device12.1.Ethernet2.out::device7.0.swp2.in": True}


def test_post_commit_refresh_vertex_maps_to_device() -> None:
    api = FakeAPI()
    api.vertices[A_OUT] = _vertex_data()
    snapshot = FakeSnapshot()
    with _txn(api, snapshot=snapshot) as tx:
        tx.update_vertex(A_OUT, use_as_endpoint=True)
        tx.commit()
    assert snapshot.calls[0]["device_ids"] == ["device12"]


# --- Lifecycle ---


def test_reuse_after_commit_rejected() -> None:
    api = FakeAPI()
    api.edges[EDGE_ID] = _edge_item()
    tx = _txn(api)
    tx.update_edge(EDGE_ID, weight=5)
    tx.commit()
    with pytest.raises(RuntimeError, match="already committed"):
        tx.update_edge(EDGE_ID, weight=6)


def test_context_exit_without_commit_discards(caplog: pytest.LogCaptureFixture) -> None:
    api = FakeAPI()
    api.edges[EDGE_ID] = _edge_item()
    with _txn(api) as tx:
        tx.update_edge(EDGE_ID, weight=5)
    assert not api.update_calls
    assert tx._discarded


# --- Internal ---


def _device_response(
    label: str = "Dev A",
    coordinates: dict[str, int] | None = None,
    icon_type: str = "switch",
    tags: list[str] | None = None,
) -> InspectApiLookupInspectDeviceResponse:
    return InspectApiLookupInspectDeviceResponse.model_validate(
        {
            "data": {
                "assignedTags": {"all": [], "inherited": {}, "inheritedConflict": False, "local": {}},
                "fields": {
                    "coordinates": coordinates or {"x": 0, "y": 0},
                    "descriptor": {"desc": "", "label": label},
                    "iconSize": "medium",
                    "iconType": icon_type,
                    "localAssignedTags": [],
                    "sdpStrategy": None,
                    "siteId": None,
                    "tags": tags or [],
                    "virtualDeviceFields": None,
                },
            },
            "header": _OK_HEADER,
        }
    )


def _codec_out_vertex_data() -> InspectApiLookupVertexResponseData:
    raw = load_fixture("lookup_inspect_codec_vertex_by_id.json")
    data = copy.deepcopy(raw["data"])
    specific = data["fields"]["typeFields"]["specific"]
    specific.pop("sdpSupport")
    specific.pop("isIgmpSource")
    specific["exclusive"] = True
    data["id"] = A_OUT
    return InspectApiLookupVertexResponseData.model_validate(data)


def _vertex_data() -> InspectApiLookupVertexResponseData:
    fixture = load_fixture("lookup_inspect_vertex_by_id.json")
    return InspectApiLookupVertexResponseData.model_validate(fixture["data"])


def _router_vertex_data() -> InspectApiLookupVertexResponseData:
    fixture = load_fixture("lookup_inspect_router_vertex_by_id.json")
    return InspectApiLookupVertexResponseData.model_validate(fixture["data"])


def _edge_item(weight: int = 1) -> InspectApiLookupEdgeResponseItem:
    edge = {
        "active": True,
        "bandwidth": -1.0,
        "capacity": 65535,
        "conflictPri": 0,
        "descriptor": {"desc": "", "label": ""},
        "excludeFormats": [],
        "fDescriptor": {"desc": "", "label": ""},
        "fromId": A_OUT,
        "includeFormats": [],
        "redundancyMode": "Any",
        "tags": [],
        "toId": B_IN,
        "weight": weight,
        "weightFactors": {"bandwidth": {"weight": 0}, "service": {"max": 100, "weight": 0}},
    }
    return InspectApiLookupEdgeResponseItem.model_validate(
        {"edge": edge, "fromDevice": "device12", "toDevice": "device7"}
    )


class FakeAPI:
    def __init__(self) -> None:
        self.devices: dict[str, InspectApiLookupInspectDeviceResponse] = {}
        self.vertices: dict[str, InspectApiLookupVertexResponseData] = {}
        self.edges: dict[str, InspectApiLookupEdgeResponseItem] = {}
        self.update_response = InspectApiUpdateTopologyResponse.model_validate(
            load_fixture("update_topology_success.json")
        )
        self.update_calls: list[Any] = []
        self.lookup_device_calls: list[str] = []
        self.lookup_vertices_calls: list[list[str]] = []
        self.lookup_edges_calls: list[list[str]] = []

    def lookup_inspect_device(self, device_id: str) -> InspectApiLookupInspectDeviceResponse:
        self.lookup_device_calls.append(device_id)
        if device_id not in self.devices:
            raise KeyError(device_id)
        return self.devices[device_id]

    def lookup_vertices(self, ids: list[str]) -> SimpleNamespace:
        self.lookup_vertices_calls.append(list(ids))
        return SimpleNamespace(data={i: self.vertices[i] for i in ids if i in self.vertices})

    def lookup_edges(self, ids: list[str]) -> SimpleNamespace:
        self.lookup_edges_calls.append(list(ids))
        return SimpleNamespace(data={i: self.edges[i] for i in ids if i in self.edges})

    def update_topology(self, delta: Any) -> InspectApiUpdateTopologyResponse:
        self.update_calls.append(delta)
        return self.update_response

    def get_virtual_devices(self) -> list[Any]:
        return []


class FakeSnapshot:
    def __init__(self) -> None:
        self.calls: list[dict[str, Any]] = []
        self.replaced = False

    def apply_post_commit(self, **kwargs: Any) -> None:
        self.calls.append(kwargs)


def _txn(api: FakeAPI, snapshot: FakeSnapshot | None = None) -> InspectTransaction:
    return InspectTransaction(api, snapshot=snapshot)
