"""ProfileApp helpers that need no server."""

from __future__ import annotations

from videoipath_automation_tool.apps.profile.model.profile_model import Profile
from videoipath_automation_tool.apps.profile.profile_app import ProfileApp


def test_clone_does_not_share_nested_settings_with_the_source() -> None:
    app = ProfileApp(vip_connector=None)  # type: ignore[arg-type]  # clone_profile sends no request
    source = Profile.create(name="profile-a")
    source.id = "6a1f0c2e-24a4-4c30-9d11-000000000001"

    clone = app.clone_profile(source)
    clone.constraints.QOS = "00101000"
    clone.audioCfg.p1.enabled = True
    clone.tags.append("tag-a")

    assert clone.name == "profile-a (clone)"
    assert clone.id != source.id
    assert source.constraints.QOS != "00101000"
    assert source.audioCfg.p1.enabled is False
    assert source.tags == []
