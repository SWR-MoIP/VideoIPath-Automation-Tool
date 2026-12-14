"""Typed exceptions for the Profile app."""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from videoipath_automation_tool.apps.profile.model.profile_gui_limits import ProfileGuiLimitViolation


class ProfileError(Exception):
    """Base class for all Profile app errors."""


class ProfileGuiLimitError(ProfileError, ValueError):
    """A profile to be written has values outside the limits of the GUI profile editor.

    The server would store them, but the GUI would not allow them. Pass ``check_gui_limits=False``
    to write anyway.
    """

    def __init__(self, profile_name: str, violations: list[ProfileGuiLimitViolation]) -> None:
        self.profile_name = profile_name
        self.violations = violations
        details = "; ".join(str(violation) for violation in violations)
        super().__init__(
            f"Profile '{profile_name}' has {len(violations)} value(s) outside the limits of the GUI profile editor "
            f"(pass check_gui_limits=False to write anyway): {details}"
        )
