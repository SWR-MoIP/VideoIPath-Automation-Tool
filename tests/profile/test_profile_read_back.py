"""ProfileAPI.add_profile / update_profile: reading the just-written Profile back."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest

from videoipath_automation_tool.apps.profile import profile_api as profile_api_module
from videoipath_automation_tool.apps.profile.gui_limits import check_gui_limits
from videoipath_automation_tool.apps.profile.model.profile_model import Profile
from videoipath_automation_tool.apps.profile.profile_api import ProfileAPI


def test_add_retries_until_the_profile_is_listed(monkeypatch: pytest.MonkeyPatch) -> None:
    """A busy server lists a just-added Profile late; the read-back retries instead of failing."""
    sleeps = _no_sleep(monkeypatch)
    profile = Profile.create("profile-a")
    api, rest = _api([[], [], [_listed(profile)]])

    added = api.add_profile(profile)

    assert added is not None
    assert added.id == profile.id
    assert added.name == "profile-a"
    assert len(rest.patch_calls) == 1
    assert len(rest.get_calls) == 3
    assert all(f"_id='{profile.id}'" in url for url in rest.get_calls)
    assert sleeps == [profile_api_module._PROFILE_LOOKUP_DELAY] * 2


def test_add_gives_up_after_the_last_attempt(monkeypatch: pytest.MonkeyPatch) -> None:
    _no_sleep(monkeypatch)
    monkeypatch.setattr(profile_api_module, "_PROFILE_LOOKUP_ATTEMPTS", 3)
    profile = Profile.create("profile-a")
    api, rest = _api([[], [], [], [_listed(profile)]])

    with pytest.raises(ValueError, match="Profile not found after adding."):
        api.add_profile(profile)
    assert len(rest.get_calls) == 3


def test_update_retries_until_the_profile_is_listed(monkeypatch: pytest.MonkeyPatch) -> None:
    sleeps = _no_sleep(monkeypatch)
    profile = Profile.create("profile-a")
    api, rest = _api([[], [_listed(profile)]])

    updated = api.update_profile(profile)

    assert updated is not None
    assert updated.id == profile.id
    assert len(rest.get_calls) == 2
    assert sleeps == [profile_api_module._PROFILE_LOOKUP_DELAY]


def test_read_back_keeps_the_values_it_was_read_with(monkeypatch: pytest.MonkeyPatch) -> None:
    """The read-back is a normal read: a value stored outside the GUI limits counts as unchanged,
    so it does not block the next update of the returned Profile."""
    _no_sleep(monkeypatch)
    profile = Profile.create("profile-a")
    profile.ttl = 300  # outside the GUI limits, but the server stores it
    api, _ = _api([[], [_listed(profile)]])

    updated = api.update_profile(profile)

    assert updated is not None
    assert check_gui_limits(updated) == []
    assert [v.path for v in check_gui_limits(updated, include_unchanged=True)] == ["ttl"]


def test_get_profile_by_id_does_not_wait(monkeypatch: pytest.MonkeyPatch) -> None:
    """Only the read-back after a write waits; a plain lookup answers at once."""
    sleeps = _no_sleep(monkeypatch)
    api, rest = _api([[]])

    assert api.get_profile_by_id("profile-id-a") is None
    assert len(rest.get_calls) == 1
    assert sleeps == []


# --- Internal ---


class _FakeRest:
    """Accepts each profiles PATCH and answers each profiles-by-id lookup with the next item list."""

    def __init__(self, answers: list[list[dict[str, Any]]]) -> None:
        self._answers = iter(answers)
        self.get_calls: list[str] = []
        self.patch_calls: list[str] = []

    def get(self, url_path: str, **kwargs: Any) -> SimpleNamespace:
        self.get_calls.append(url_path)
        items = next(self._answers)
        return SimpleNamespace(
            header=SimpleNamespace(ok=True), data={"config": {"pathman": {"profiles": {"_items": items}}}}
        )

    def patch(self, url_path: str, body: Any, **kwargs: Any) -> SimpleNamespace:
        self.patch_calls.append(url_path)
        written_id = body.model_dump(mode="json")["actions"][0]["_id"]
        return SimpleNamespace(
            header=SimpleNamespace(ok=True), result=SimpleNamespace(items=[SimpleNamespace(id=written_id)])
        )


def _api(answers: list[list[dict[str, Any]]]) -> tuple[ProfileAPI, _FakeRest]:
    rest = _FakeRest(answers)
    api = ProfileAPI(vip_connector=SimpleNamespace(rest=rest))  # type: ignore[arg-type]
    return api, rest


def _listed(profile: Profile) -> dict[str, Any]:
    return profile.model_dump(mode="json", by_alias=True)


def _no_sleep(monkeypatch: pytest.MonkeyPatch) -> list[float]:
    sleeps: list[float] = []
    monkeypatch.setattr(profile_api_module.time, "sleep", sleeps.append)
    return sleeps
