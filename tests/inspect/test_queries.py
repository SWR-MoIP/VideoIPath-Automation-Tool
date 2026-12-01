from __future__ import annotations

import urllib.parse

import pytest

from videoipath_automation_tool.apps.inspect.api import queries
from videoipath_automation_tool.utils import cross_app_utils
from videoipath_automation_tool.utils.cross_app_errors import ApiQueryTooLongError
from videoipath_automation_tool.utils.cross_app_utils import MAX_QUERY_LENGTH


def test_all_queries_within_length_limit() -> None:
    for build in (
        queries.device_skeleton,
        queries.edge_skeleton,
        queries.paths_section,
        queries.alarms_section,
        queries.collector_full,
        queries.virtual_templates,
        queries.virtual_devices,
    ):
        path = build()
        assert len(path) < MAX_QUERY_LENGTH
        assert path.startswith("/rest/v2/data/status/")


def test_collector_queries_use_collector_namespace() -> None:
    for build in (queries.device_skeleton, queries.edge_skeleton, queries.paths_section, queries.collector_full):
        assert build().startswith("/rest/v2/data/status/collector/")


def test_alarms_query_uses_alarms_namespace() -> None:
    path = urllib.parse.unquote(queries.alarms_section())
    assert path.startswith("/rest/v2/data/status/alarms/current/")
    for field in ("acked", "hidden", "id", "desc", "info"):
        assert field in path


def test_virtual_queries_use_network_namespace() -> None:
    assert "/status/network/virtualTemplates/**" in queries.virtual_templates()
    assert "/status/network/virtualDevices/**" in queries.virtual_devices()


def test_driver_factory_labels_query_targets_status_ngraphfromdrivers() -> None:
    path = urllib.parse.unquote(queries.driver_factory_labels("device12"))
    assert path.startswith("/rest/v2/data/status/network/nGraphFromDrivers/")
    assert "device12" in path
    assert "fDescriptor/**" in path
    assert len(queries.driver_factory_labels("device12")) < MAX_QUERY_LENGTH


def test_config_factory_labels_query_targets_config_fdescriptor() -> None:
    path = urllib.parse.unquote(queries.config_factory_labels("device12", "device12.11.1"))
    assert path.startswith("/rest/v2/data/config/network/nGraphElements/")
    assert "_id='device12'" in path
    assert "deviceId='device12'" in path
    assert "_id='device12.11.1'" in path
    assert "fDescriptor/**" in path
    assert len(queries.config_factory_labels("device12")) < MAX_QUERY_LENGTH


def test_device_skeleton_suppresses_modules_and_selects_skeleton_fields() -> None:
    path = queries.device_skeleton()
    decoded = urllib.parse.unquote(path)
    assert 'modules/"_noId"' in decoded
    assert "nodeStatus/*" in decoded
    for field in ("descriptor", "meta", "status", "syncSeverity", "tags"):
        assert field in decoded


def test_device_detail_uses_direct_id_and_full_subtree() -> None:
    path = queries.device_detail("device12")
    assert path.endswith("/nodeStatus/device12/**")


def test_edge_pair_targets_single_pair() -> None:
    path = queries.edge_pair("device12::device7")
    decoded = urllib.parse.unquote(path)
    assert "externalEdgesByDeviceKey/device12::device7" in decoded


def test_paths_section_selects_endpoint_pids_status_and_path() -> None:
    decoded = urllib.parse.unquote(queries.paths_section())
    assert "/serviceFields/bid,from,fromLabel,fromPid,isMain,to,toLabel,toPid" in decoded
    assert "/.../generic/descriptor/**" in decoded
    # Three pops: serviceStatus and path are siblings of generic, not children of it.
    assert "/.../.../.../serviceStatus/**/.../.../.../path/*/bid,ipDesc" in decoded
    assert len(queries.paths_section()) < queries.MAX_QUERY_LENGTH


def test_encode_preserves_grammar_characters_and_encodes_quotes_and_spaces() -> None:
    encoded = queries.encode("/a b/*/x,y/'z'/\"q\"")
    assert "%20" in encoded  # space encoded
    assert "%22" in encoded  # double-quote encoded
    assert "/*/" in encoded  # star preserved
    assert "'z'" in encoded  # single-quote preserved


def test_query_too_long_raises(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(cross_app_utils, "MAX_QUERY_LENGTH", 10)
    with pytest.raises(ApiQueryTooLongError):
        queries.device_skeleton()
