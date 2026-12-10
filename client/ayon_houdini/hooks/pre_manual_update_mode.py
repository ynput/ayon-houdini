from ayon_applications import PreLaunchHook, LaunchTypes
from ayon_core.lib import filter_profiles


class SetManualUpdateMode(PreLaunchHook):
    """Launch Houdini in Manual update mode.

    Houdini's `-n` command line flag starts the session in Manual update
    mode. It has to be applied by Houdini itself at startup: setting the
    mode afterwards (from a `hipFile` event callback, for example) leaves
    the viewport with a display node that is dirty but never cooked, which
    neither the update mode dropdown nor the status bar's Force Update
    button can recover from.

    The flag must be added before `AddLastWorkfileToLaunchArgs` (order 10)
    appends the workfile path, because Houdini expects its options before
    the filename.
    """

    order = 5
    app_groups = {"houdini"}
    launch_types = {LaunchTypes.local}

    def execute(self):
        data = self.launch_context.data
        settings = (
            data["project_settings"]["houdini"]["update_mode_on_launch"]
        )
        if not settings["enabled"]:
            return

        profiles = settings["profiles"]
        if not profiles:
            self.log.info(
                "Update mode on launch is enabled but has no profiles, "
                "so no update mode is applied."
            )
            return

        task_entity = data.get("task_entity") or {}
        folder_entity = data.get("folder_entity") or {}
        filter_data = {
            "task_types": task_entity.get("taskType"),
            "task_names": task_entity.get("name"),
            "folder_types": folder_entity.get("folderType"),
            "folder_paths": data.get("folder_path"),
        }
        profile = filter_profiles(profiles, filter_data, logger=self.log)
        if not profile:
            self.log.debug(
                f"No update mode profile matched for {filter_data}"
            )
            return

        update_mode = profile["update_mode"]

        # Workfiles opened later in the session do not go through
        # Houdini's startup. When the profile asks for it, the resolved
        # mode is passed to the client side which re-applies it before each
        # Work Files open. Without it the client side no-ops and an opened
        # workfile keeps the session's current update mode.
        if profile["apply_on_workfile_open"]:
            self.launch_context.env[
                "AYON_HOUDINI_LAUNCH_UPDATE_MODE"
            ] = update_mode

        if update_mode != "Manual":
            # 'AutoUpdate' is Houdini's default and needs no launch argument.
            return

        self.launch_context.launch_args.append("-n")
        self.log.info("Launching Houdini in Manual update mode ('-n').")
