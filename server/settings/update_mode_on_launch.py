from ayon_server.settings import (
    BaseSettingsModel,
    SettingsField,
    task_types_enum,
    folder_types_enum,
)


def update_mode_enum():
    return [
        {"label": "Manual", "value": "Manual"},
        {"label": "Auto Update", "value": "AutoUpdate"},
    ]


class UpdateModeOnLaunchProfileModel(BaseSettingsModel):
    """Match the launch context, then apply ``update_mode``.

    Leave every filter list empty to act as a wildcard / global default.
    The most specific matching profile wins (standard ``filter_profiles``
    semantics; list order only breaks ties).
    """

    _layout = "expanded"
    task_types: list[str] = SettingsField(
        default_factory=list,
        title="Task types",
        enum_resolver=task_types_enum,
    )
    task_names: list[str] = SettingsField(
        default_factory=list,
        title="Task names",
    )
    folder_types: list[str] = SettingsField(
        default_factory=list,
        title="Folder types",
        enum_resolver=folder_types_enum,
    )
    folder_paths: list[str] = SettingsField(
        default_factory=list,
        title="Folder paths",
    )
    update_mode: str = SettingsField(
        "Manual",
        title="Update mode",
        enum_resolver=update_mode_enum,
        description=(
            "Houdini update mode to apply on launch. 'Manual' adds "
            "Houdini's '-n' launch argument; 'Auto Update' is "
            "Houdini's default and adds no argument."
        ),
    )
    apply_on_workfile_open: bool = SettingsField(
        False,
        title="Also apply when opening a workfile",
        description=(
            "Houdini's launch argument only covers the scene opened at "
            "startup. Enable this to re-apply this profile's update mode "
            "every time a workfile is opened from the Work Files tool. "
            "When disabled, opening a workfile keeps whatever update mode "
            "the session is currently in."
        ),
    )


class UpdateModeOnLaunchModel(BaseSettingsModel):
    """Set Houdini's update (cook) mode on DCC launch.

    Profiles are matched against the launch context with the standard
    ``filter_profiles`` helper; the first matching profile's ``update_mode``
    is applied as a launch argument by the ``SetManualUpdateMode``
    prelaunch hook. Local (GUI) launches only.
    """

    enabled: bool = SettingsField(False, title="Enabled")
    profiles: list[UpdateModeOnLaunchProfileModel] = SettingsField(
        default_factory=list,
        title="Profiles",
    )


DEFAULT_UPDATE_MODE_ON_LAUNCH_SETTINGS = {
    "enabled": False,
    "profiles": [],
}
