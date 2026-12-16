import logging

from videoipath_automation_tool.apps.profile import gui_limits
from videoipath_automation_tool.apps.profile.errors import ProfileGuiLimitError
from videoipath_automation_tool.apps.profile.gui_limits import ProfileGuiLimitViolation
from videoipath_automation_tool.apps.profile.model.profile_model import Profile, SuperProfile
from videoipath_automation_tool.apps.profile.profile_api import ProfileAPI
from videoipath_automation_tool.apps.profile.unknown_fields import unknown_fields
from videoipath_automation_tool.connector.vip_connector import VideoIPathConnector
from videoipath_automation_tool.utils.cross_app_utils import create_fallback_logger, generate_uuid_4


class ProfileApp:
    def __init__(self, vip_connector: VideoIPathConnector, logger: logging.Logger | None = None):
        """Profile App contains functionality to interact with VideoIPath Profile App.

        Args:
            vip_connector (VideoIPathConnector): VideoIPathConnector instance to handle the connection to VideoIPath-Server.
            logger (Optional[logging.Logger], optional): Logger instance to use for logging.
        """

        # --- Setup Logging ---
        self._logger = logger or create_fallback_logger("videoipath_automation_tool_profile_app")
        self.vip_connector = vip_connector

        # --- Setup Profile API ---
        self._profile_api = ProfileAPI(vip_connector=vip_connector, logger=self._logger)

        self._logger.debug("Profile APP initialized.")

    def list_profile_names(self) -> list[str] | None:
        """Get all VideoIPath Profile names.

        Returns:
            Optional[List[str]]: List of Profile names or None if no Profiles are found. Note: Profile must not have a name, in this case the name is an empty string.
        """
        data = self._profile_api.get_profiles_name_id_rev()
        return [item.get("name", "") for item in data] if data else None

    def get_profile_ids_names(self) -> dict[str, str] | None:
        """
        Get all VideoIPath Profile IDs with corresponding names.

        Returns:
            Optional[dict[str, str]]: Dictionary with Profile IDs as keys and Profile names as values or None if no Profiles are found. Note: Profile must not have a name, in this case the name is an empty string.
        """
        data = self._profile_api.get_profiles_name_id_rev()
        return {item["_id"]: item.get("name", "") for item in data} if data else None

    def get_profile(self, name: str | None = None, id: str | None = None) -> Profile | list[Profile] | None:
        """Get a VideoIPath Profile by its name or ID.

        Args:
            name (str): Name of the Profile to get.
            id (str): ID of the Profile to get.

        Returns:
            Profile | List[Profile] | None: Profile object if a single Profile is found, List of Profile objects if multiple Profiles are found, None if no Profile is found.
        """
        if name is None and id is None:
            raise ValueError("No name or ID provided.")
        if sum([1 for x in [name, id] if x is not None]) > 1:
            raise ValueError("Only one parameter is allowed! Please use either name or ID.")

        if name:
            data = self._profile_api.get_profile_by_name(name)
        elif id:
            data = self._profile_api.get_profile_by_id(id)

        if data is None or data == [] or data == [None]:
            return None
        elif isinstance(data, (Profile, list)):
            return data
        return None

    def get_profile_by_id(self, id: str) -> Profile | None:
        """Get a VideoIPath Profile by its ID.

        Args:
            id (str): ID of the Profile to get.

        Returns:
            Profile | None: Profile object if a Profile is found, None if no Profile is found.
        """
        return self._profile_api.get_profile_by_id(id)

    def get_profile_by_name(self, name: str) -> Profile | list[Profile] | None:
        """Get a VideoIPath Profile by its name.

        Args:
            name (str): Name of the Profile to get.

        Returns:
            Profile | None: Profile object if a Profile is found, None if no Profile is found.
        """
        return self._profile_api.get_profile_by_name(name)

    def get_profiles(self) -> list[Profile] | None:
        """Get all VideoIPath Profiles.

        Returns:
            List[Profile] | None: List of Profile objects or None if no Profiles are found.
        """
        return self._profile_api.get_profiles()

    def add_profile(self, profile: SuperProfile | Profile, *, check_gui_limits: bool = True) -> Profile:
        """Add a Profile to the VideoIPath System.

        Args:
            profile (Profile): Profile object to add.
            check_gui_limits (bool): Refuse values the GUI profile editor does not allow (default). The server
                would store them; pass False to write them anyway. For a clone of a Profile read from the
                server, only values changed since the read are checked.

        Returns:
            Profile | None: Profile object if successful, None otherwise.

        Raises:
            ProfileGuiLimitError: If ``check_gui_limits`` is True and a value is outside the GUI limits.
        """
        if check_gui_limits:
            self._raise_on_gui_limit_violations(profile)
        try:
            data = self._profile_api.add_profile(super_profile=profile)
            if data:
                return data
            else:
                raise ValueError("Error adding Profile. Empty response.")
        except Exception as e:
            raise ValueError(f"Error adding Profile: {e}")

    def remove_profile(
        self, name: str | None = None, id: str | None = None, profile: Profile | list[Profile] | None = None
    ):
        """Remove a Profile from the VideoIPath System by its name, id or Profile object.

        Args:
            name (str): Name of the Profile to remove.
            id (str): ID of the Profile to remove.
            profile (Profile | List[Profile]): Profile object/s to remove.

        Returns:
            bool: True if the Profile was removed successfully, False otherwise.
        """
        if sum([1 for x in [name, id, profile] if x is not None]) > 1:
            raise ValueError("Only one parameter is allowed! Please use either name, ID or Profile object.")
        if name:
            profile_fetched = self.get_profile(name=name)
        elif id:
            profile_fetched = self.get_profile(id=id)
        elif not (name or id or profile):
            raise ValueError("No name, ID or Profile provided.")

        if profile:
            profile_to_remove = profile
        elif profile_fetched:
            profile_to_remove = profile_fetched
        else:
            raise ValueError("Profile not found.")

        profile_list = []

        if type(profile_to_remove) is list[Profile]:
            self._logger.info("Multiple Profiles found, removing multiple Profiles.")
            profile_list.extend(profile_to_remove)
        else:
            profile_list.append(profile_to_remove)

        if profile_list == [] or profile_list == [None]:
            raise ValueError("No Profiles found to remove.")
        response = self._profile_api.remove_profile(profile=profile_list)

        return response

    def update_profile(self, profile: Profile, *, check_gui_limits: bool = True) -> Profile:
        """Update a Profile in the VideoIPath System.

        Args:
            profile (Profile): Profile object to update.
            check_gui_limits (bool): Refuse values the GUI profile editor does not allow (default). The server
                would store them; pass False to write them anyway. For a Profile read from the server, only
                values changed since the read are checked.

        Returns:
            Profile | None: Profile object if successful, None otherwise.

        Raises:
            ProfileGuiLimitError: If ``check_gui_limits`` is True and a value is outside the GUI limits.
        """
        if check_gui_limits:
            self._raise_on_gui_limit_violations(profile)
        try:
            data = self._profile_api.update_profile(profile)
            if data:
                return data
            else:
                raise ValueError("Error updating Profile. Empty response.")
        except Exception as e:
            raise ValueError(f"Error updating Profile: {e}")

    def check_gui_limits(
        self, profile: SuperProfile | Profile, *, include_unchanged: bool = False
    ) -> list[ProfileGuiLimitViolation]:
        """Return the values of a Profile that the GUI profile editor would not allow.

        ``add_profile()`` and ``update_profile()`` run this check before writing. For a Profile read from
        the server (or a clone of one), values unchanged since the read are left out: they are already
        stored, and writing them back changes nothing.

        Args:
            profile (Profile): Profile object to check.
            include_unchanged (bool): Also return values unchanged since the read (marked ``unchanged``).

        Returns:
            list[ProfileGuiLimitViolation]: One entry per value outside the GUI limits; empty if none.
        """
        return gui_limits.check_gui_limits(profile, include_unchanged=include_unchanged)

    def unknown_fields(self, profile: SuperProfile | Profile) -> list[str]:
        """Return the fields of a Profile that the model does not type.

        They are kept and sent back unchanged on update. Reading a Profile logs a warning for such
        fields (once per field), unless they are known from the supported VideoIPath versions.

        Args:
            profile (Profile): Profile object to check.

        Returns:
            list[str]: Dot-separated paths with the server keys, e.g. ``"routingOptions.defaultRouting"``.
        """
        return unknown_fields(profile)

    def create_profile(self, name: str) -> Profile:
        """Create a new Profile-Object.
        Profile can be added to the VideoIPath System using the add_profile() method.

        Args:
            name (str): Name of the Profile.
        """
        return Profile.create(name)

    def clone_profile(self, profile: Profile) -> Profile:
        """Clone an existing Profile-Object in Style of the VideoIPath GUI.
        Cloned Profile can be added to the VideoIPath System using the add_profile() method.

        Args:
            profile (Profile): Profile object to clone.
        """
        cloned_profile = profile.model_copy(deep=True)
        cloned_profile.id = generate_uuid_4()
        cloned_profile.vid = f"_: {cloned_profile.id}"
        cloned_profile.name += " (clone)"
        return cloned_profile

    # --- Internal ---

    def _raise_on_gui_limit_violations(self, profile: SuperProfile | Profile) -> None:
        violations = gui_limits.check_gui_limits(profile, include_unchanged=True)
        changed = [violation for violation in violations if not violation.unchanged]
        for violation in violations:
            if violation.unchanged:
                self._logger.debug(
                    f"Profile '{profile.name}': {violation} (outside the GUI limits, unchanged since the read)"
                )
        if changed:
            raise ProfileGuiLimitError(profile.name, changed)
