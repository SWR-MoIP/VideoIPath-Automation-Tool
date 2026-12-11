import logging
import warnings

from videoipath_automation_tool.apps.security.app.security_domains_app import SecurityDomains
from videoipath_automation_tool.apps.security.app.security_resources_app import SecurityResources
from videoipath_automation_tool.apps.security.security_api import SecurityAPI
from videoipath_automation_tool.connector.vip_connector import VideoIPathConnector
from videoipath_automation_tool.utils.cross_app_utils import create_fallback_logger, parse_videoipath_version

# From VideoIPath 2025 on, domains and resources are part of "User and Access Control" in the UI,
# so UacApp (app.preferences.uac) covers them. SecurityApp stays for VideoIPath 2024 servers.
_DEPRECATION_MAJOR = 2025


class SecurityApp:
    def __init__(self, vip_connector: VideoIPathConnector, logger: logging.Logger | None = None):
        """SecurityApp contains functionality to interact with the VideoIPath Security App.

        Deprecated on VideoIPath 2025 and later: use ``app.preferences.uac`` (UacApp), which covers
        domains and resource memberships as the "User and Access Control" settings do. SecurityApp
        stays available as long as VideoIPath 2024 is supported.

        Args:
            vip_connector (VideoIPathConnector): VideoIPathConnector instance to handle the connection to the VideoIPath-Server.
            logger (Optional[logging.Logger], optional): Logger instance to use for logging.
        """
        # --- Setup Logging ---
        self._logger = logger or create_fallback_logger("videoipath_automation_tool_security_app")
        self._warn_if_deprecated(vip_connector)

        # --- Setup Security API ---
        self._security_api = SecurityAPI(vip_connector=vip_connector, logger=self._logger)

        # --- Setup Domains Layer ---
        self.domains = SecurityDomains(self._security_api, self._logger)

        # --- Setup Resources Layer ---
        self.resources = SecurityResources(self._security_api, self._logger)

        self._logger.debug("Security APP initialized.")

    def _warn_if_deprecated(self, vip_connector: VideoIPathConnector) -> None:
        parsed = parse_videoipath_version(vip_connector.videoipath_version)
        if parsed is None or parsed[0] < _DEPRECATION_MAJOR:
            return
        message = (
            "SecurityApp is deprecated on VideoIPath 2025 and later, where domains and resources are part of "
            "User and Access Control. Use UacApp (app.preferences.uac) instead; SecurityApp stays available "
            "while VideoIPath 2024 is supported."
        )
        warnings.warn(message, DeprecationWarning, stacklevel=3)
        self._logger.warning(message)
