from __future__ import annotations

import logging
import warnings

from videoipath_automation_tool.apps.preferences.uac.api import UacAPI
from videoipath_automation_tool.apps.preferences.uac.app.read import UacReadMixin
from videoipath_automation_tool.apps.preferences.uac.app.write import UacWriteMixin
from videoipath_automation_tool.apps.preferences.uac.snapshot import UacSnapshot
from videoipath_automation_tool.connector.vip_connector import VideoIPathConnector
from videoipath_automation_tool.utils.cross_app_utils import create_fallback_logger

_BETA_MESSAGE = (
    "UacApp is in beta. The API and behaviour may change in future releases; use with care in production workflows."
)


class UacApp(UacReadMixin, UacWriteMixin):
    """User and access control (System Preferences > User Access Control): users, roles, permission templates.

    Reads are lazy and cached per section; call :meth:`refresh` to reload. Writes are staged and
    conflict-checked like Inspect's (see :class:`UacTransaction`). Security domains are managed by
    ``app.security``; UAC only references them by id.

    .. note::
        UacApp is in beta. Construction emits a :class:`UserWarning` and a log warning.
    """

    def __init__(
        self,
        vip_connector: VideoIPathConnector,
        logger: logging.Logger | None = None,
    ) -> None:
        self._logger = logger or create_fallback_logger("videoipath_automation_tool_uac_app")
        self._uac_api = UacAPI(vip_connector=vip_connector, logger=self._logger)
        self._snapshot: UacSnapshot | None = None
        self._warn_beta()
        self._logger.debug("UAC app initialized.")

    def _warn_beta(self) -> None:
        warnings.warn(_BETA_MESSAGE, UserWarning, stacklevel=3)
        self._logger.warning(_BETA_MESSAGE)


__all__ = ["UacApp"]
