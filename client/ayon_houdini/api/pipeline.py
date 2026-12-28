# -*- coding: utf-8 -*-
"""Pipeline tools for AYON Houdini integration."""
import os
import json
import logging
import warnings
from typing import Optional

import hou  # noqa

from ayon_core.host import (
    ContextChangeData,
    ContextChangeReason,
    HostBase,
    ILoadHost,
    IPublishHost,
    IWorkfileHost,
)
from ayon_core.tools.utils import host_tools
import pyblish.api

from ayon_core.pipeline import (
    register_creator_plugin_path,
    register_loader_plugin_path,
    register_inventory_action_path,
    register_workfile_build_plugin_path,
    AVALON_CONTAINER_ID,
    AYON_CONTAINER_ID,
)
from ayon_core.pipeline.load import any_outdated_containers
from ayon_houdini import HOUDINI_HOST_DIR
from ayon_houdini.api import lib, shelves, creator_node_shelves

from ayon_core.lib import (
    register_event_callback,
    emit_event,
    env_value_to_bool,
)

# TODO: Import directly once 'package.py' requires an ayon-core version
#   with task in-use notification (ynput/ayon-core#2160). Until then the
#   addon also works with older ayon-core versions.
try:
    from ayon_core.host import ITaskInUseHost
    from ayon_core.pipeline.workfile.task_usage import (
        install_task_usage_tracker,
    )
    HAS_TASK_IN_USE = True
except ImportError:
    class ITaskInUseHost:
        """Interface is not available in older ayon-core versions."""

    HAS_TASK_IN_USE = False

from .lib import JSON_PREFIX


log = logging.getLogger("ayon_houdini")

AYON_CONTAINERS = "/obj/AYON_CONTAINERS"
CONTEXT_CONTAINER = "/obj/AYONContext"
WORKFILE_EXTENSIONS = (".hip", ".hiplc", ".hipnc")

# legacy backwards compatibility
LEGACY_AVALON_CONTAINERS = "/obj/AVALON_CONTAINERS"
LEGACY_CONTEXT_CONTAINER = "/obj/OpenPypeContext"

IS_HEADLESS = not hasattr(hou, "ui")

PLUGINS_DIR = os.path.join(HOUDINI_HOST_DIR, "plugins")
PUBLISH_PATH = os.path.join(PLUGINS_DIR, "publish")
LOAD_PATH = os.path.join(PLUGINS_DIR, "load")
CREATE_PATH = os.path.join(PLUGINS_DIR, "create")
INVENTORY_PATH = os.path.join(PLUGINS_DIR, "inventory")
WORKFILE_BUILD_PATH = os.path.join(PLUGINS_DIR, "workfile_build")


def get_license_workfile_extension():
    """Return the workfile extension Houdini saves with for its license.

    Houdini forces this extension on save, e.g. saving 'file.hip' with an
    Indie license writes 'file.hiplc'.

    Returns:
        str: '.hip', '.hiplc' or '.hipnc'.

    """
    category = hou.licenseCategory()
    if category == hou.licenseCategoryType.Indie:
        return ".hiplc"
    if category in (
        hou.licenseCategoryType.Apprentice,
        hou.licenseCategoryType.ApprenticeHD,
        hou.licenseCategoryType.Education,
    ):
        return ".hipnc"
    return ".hip"


def to_license_workfile_path(path):
    """Return the path with the extension Houdini saves it with.

    Houdini saves with its license's extension, e.g. 'file.hip' with an
    Indie license becomes 'file.hiplc'. A path that already has the
    license's extension comes back unchanged, so it is safe to call on any
    workfile path. The returned extension is always lower case.

    Args:
        path (str): Workfile path ending with '.hip', '.hiplc' or '.hipnc',
            absolute or rootless.

    Returns:
        str: The path with the license's extension.

    """
    return os.path.splitext(path)[0] + get_license_workfile_extension()


class HoudiniHost(
    HostBase, IWorkfileHost, ILoadHost, IPublishHost, ITaskInUseHost
):
    name = "houdini"

    def __init__(self):
        super(HoudiniHost, self).__init__()
        self._op_events = {}
        self._has_been_setup = False
        self.hou_initialized = False

    def get_app_information(self):
        from ayon_core.host import ApplicationInformation

        hou_name = hou.applicationName()
        license_name = hou.licenseCategory().name()
        if hou_name == "houdinicore":
            app_name = "Houdini Core"

        elif hou_name == "houdinifx":
            app_name = "Houdini FX"

        elif hou_name in ("happrentice", "hindie"):
            # The license name added below tells these apart
            app_name = "Houdini"
        else:
            log.debug(f"Unknown houdini app name: {hou_name}")
            app_name = "Houdini"

        full_app_name = f"{app_name} {license_name}"

        return ApplicationInformation(
            app_name=full_app_name,
            app_version=hou.applicationVersionString(),
        )

    def install(self):
        pyblish.api.register_host("houdini")
        pyblish.api.register_host("hython")
        pyblish.api.register_host("hpython")

        pyblish.api.register_plugin_path(PUBLISH_PATH)
        register_loader_plugin_path(LOAD_PATH)
        register_creator_plugin_path(CREATE_PATH)
        register_inventory_action_path(INVENTORY_PATH)
        register_workfile_build_plugin_path(WORKFILE_BUILD_PATH)

        log.info("Installing callbacks ... ")
        # register_event_callback("init", on_init)
        self._register_callbacks()
        register_event_callback("before.save", before_save)
        register_event_callback("save", on_save)
        register_event_callback("open", on_open)
        register_event_callback("new", on_new)

        self._has_been_setup = True

        # Manually call on_new callback as it doesn't get called when AYON
        # launches for the first time on a context, only when going to
        # File -> New
        on_new()

        if not IS_HEADLESS:
            import hdefereval  # noqa, hdefereval is only available in ui mode
            # Defer generation of shelves due to issue on Windows where shelf
            # initialization during start up delays Houdini UI by minutes
            # making it extremely slow to launch.
            hdefereval.executeDeferred(shelves.generate_shelves)
            hdefereval.executeDeferred(creator_node_shelves.install)
            if env_value_to_bool("AYON_WORKFILE_TOOL_ON_START"):
                hdefereval.executeDeferred(
                    lambda: host_tools.show_workfiles(
                        parent=hou.qt.mainWindow()
                    )
                )
            if HAS_TASK_IN_USE:
                # Deferred after the workfile of the launch is loaded, the
                #   notice can offer to save a new version of it
                hdefereval.executeDeferred(
                    lambda: install_task_usage_tracker(self)
                )

    def workfile_has_unsaved_changes(self):
        return hou.hipFile.hasUnsavedChanges()

    def get_workfile_extensions(self):
        extensions = list(WORKFILE_EXTENSIONS)
        # Workfiles uses the first extension for a new scene.
        preferred_extension = get_license_workfile_extension()
        extensions.remove(preferred_extension)
        extensions.insert(0, preferred_extension)
        return extensions

    def get_workfile_save_extensions(self):
        return [get_license_workfile_extension()]

    def save_workfile_with_context(
        self,
        filepath,
        *args,
        prepared_data=None,
        **kwargs,
    ):
        # 'save_workfile' saves with the license's extension, so Core must
        # record that path on the workfile entity.
        filepath = to_license_workfile_path(filepath)
        if prepared_data is not None and prepared_data.rootless_path:
            prepared_data.rootless_path = to_license_workfile_path(
                prepared_data.rootless_path
            )
        super().save_workfile_with_context(
            filepath,
            *args,
            prepared_data=prepared_data,
            **kwargs,
        )

    def save_workfile(self, dst_path=None):
        if dst_path:
            # Force forwards slashes to avoid segfault
            dst_path = to_license_workfile_path(dst_path.replace("\\", "/"))
        hou.hipFile.save(file_name=dst_path,
                         save_to_recent_files=True)
        return dst_path

    def open_workfile(self, filepath):
        # Force forwards slashes to avoid segfault
        filepath = filepath.replace("\\", "/")

        # Houdini's '-n' launch argument only covers the scene opened at
        # startup, so re-apply the launch update mode before loading another
        # workfile. Set before the load so the scene never cooks on open.
        lib.apply_launch_update_mode()

        try:
            hou.hipFile.load(filepath,
                             suppress_save_prompt=True,
                             ignore_load_warnings=False)
        except hou.LoadWarning as exc:
            log.warning(exc)

        return filepath

    def get_current_workfile(self):
        current_filepath = hou.hipFile.path()
        filename, extension = os.path.splitext(
            os.path.basename(current_filepath)
        )
        if (
            filename == "untitled"
            and extension in WORKFILE_EXTENSIONS
            and not os.path.exists(current_filepath)
        ):
            # Houdini gives new scenes an 'untitled' path before they are
            # saved. A file that really exists under that name is a workfile.
            return None

        return current_filepath

    def get_containers(self):
        return ls()

    def _register_callbacks(self):
        for event in self._op_events.copy().values():
            if event is None:
                continue

            try:
                hou.hipFile.removeEventCallback(event)
            except RuntimeError as e:
                log.info(e)

        self._op_events[on_file_event_callback] = hou.hipFile.addEventCallback(
            on_file_event_callback
        )

    @staticmethod
    def create_context_node():
        """Helper for creating context holding node.

        Returns:
            hou.Node: context node

        """
        parent_name, name  = CONTEXT_CONTAINER.rsplit("/", 1)
        obj_network = hou.node(parent_name)
        op_ctx = obj_network.createNode("subnet",
                                        node_name=name,
                                        run_init_scripts=False,
                                        load_contents=False)

        op_ctx.moveToGoodPosition()
        op_ctx.setBuiltExplicitly(False)
        op_ctx.setCreatorState("AYON")
        op_ctx.setComment("AYON node to hold context metadata")
        op_ctx.setColor(hou.Color((0.081, 0.798, 0.810)))
        op_ctx.setDisplayFlag(False)
        op_ctx.hide(True)
        return op_ctx

    @staticmethod
    def get_context_node() -> "Optional[hou.OpNode]":
        return (
            hou.node(CONTEXT_CONTAINER)
            or hou.node(LEGACY_CONTEXT_CONTAINER)
        )

    def update_context_data(self, data, changes):
        context_node = self.get_context_node() or self.create_context_node()
        lib.imprint(context_node, data, update=True)

    def get_context_data(self) -> dict:
        context_node = self.get_context_node()
        if not context_node:
            return {}
        return lib.read(context_node)

    def _after_context_change(self, context_change_data: ContextChangeData):
        """Offer to match the scene to the new context when saving into it.

        Args:
            context_change_data (ContextChangeData): Object with information
                about context change.
        """
        super()._after_context_change(context_change_data)
        if IS_HEADLESS:
            return

        if context_change_data.reason == ContextChangeReason.workfile_save:
            lib.prompt_reset_context()


def on_file_event_callback(event):
    if event == hou.hipFileEventType.AfterLoad:
        emit_event("open")
    elif event == hou.hipFileEventType.AfterSave:
        emit_event("save")
    elif event == hou.hipFileEventType.BeforeSave:
        emit_event("before.save")
    elif event == hou.hipFileEventType.AfterClear:
        emit_event("new")


def containerise(name,
                 namespace,
                 nodes,
                 context,
                 loader=None,
                 suffix=""):
    """Move `nodes[0]` into `AYON_CONTAINERS` and imprint it with metadata.

    Containerisation enables tracking of version, author and origin
    for loaded products. The first node in `nodes` becomes the container
    itself (it is moved under `AYON_CONTAINERS`, renamed, and imprinted).

    Args:
        name (str): Name of resulting assembly.
        namespace (str): Namespace under which to host container.
        nodes (list[hou.Node]): Created nodes with the container root first;
            `nodes[0]` itself becomes the container node.
        context (dict): Loaded product context information.
        loader (str, optional): Name of loader used to produce this container.
        suffix (str, optional): Suffix of container, defaults to `_CON`.

    Returns:
        hou.Node: Container node inside `AYON_CONTAINERS`.

    """
    container = nodes[0]

    # Move before renaming so uniqueness and node type are validated against
    # AYON_CONTAINERS rather than /obj.
    subnet = get_or_create_ayon_container()
    container = hou.moveNodesTo([container], subnet)[0]

    container_name = "{}_{}".format(name, suffix or "CON")
    container.setName(container_name, unique_name=True)

    data = {
        "schema": "ayon:container-3.0",
        "id": AYON_CONTAINER_ID,
        "name": name,
        "namespace": namespace,
        "loader": str(loader),
        "representation": context["representation"]["id"],
        "project_name": context["project"]["name"]
    }

    lib.imprint(container, data)
    container.moveToGoodPosition()

    return container


def parse_container(container):
    """Return the container node's full container data.

    Args:
        container (hou.Node): A container node name.

    Returns:
        dict: The container schema data for this container node.

    """
    # Read only relevant parms
    # TODO: Clean up this hack replacing `lib.read(container)`

    data = {}
    for name in ["name", "namespace", "loader", "representation", "id"]:
        parm = container.parm(name)
        if not parm:
            return {}

        value = parm.eval()

        # test if value is json encoded dict
        if isinstance(value, str) and value.startswith(JSON_PREFIX):
            try:
                value = json.loads(value[len(JSON_PREFIX):])
            except json.JSONDecodeError:
                # not a json
                pass
        data[name] = value

    # Support project name in container as optional attribute
    for name in ["project_name"]:
        parm = container.parm(name)
        if not parm:
            continue
        data[name] = parm.eval()

    # Backwards compatibility pre-schemas for containers
    data["schema"] = data.get("schema", "ayon:container-3.0")

    # Append transient data
    data["objectName"] = container.path()
    data["node"] = container

    return data


def ls():
    containers = []
    for identifier in (
        AYON_CONTAINER_ID,
        AVALON_CONTAINER_ID
    ):
        containers += lib.lsattr("id", identifier)

    for container in sorted(containers,
                            # Hou 19+ Python 3 hou.ObjNode are not
                            # sortable due to not supporting greater
                            # than comparisons
                            key=lambda node: node.path()):
        if not container.isEditableInsideLockedHDA():
            continue

        yield parse_container(container)


def before_save():
    return lib.validate_fps()


def on_save():
    if not hou.isUIAvailable():
        log.debug("Batch mode detected, ignoring `on_save` callbacks..")
        return

    log.info("Running callback on save..")

    # update houdini vars
    lib.update_houdini_vars_context_dialog()


def _show_outdated_content_popup():
    # Get main window
    parent = lib.get_main_window()
    if parent is None:
        log.info("Skipping outdated content pop-up "
                 "because Houdini window can't be found.")
        return

    from ayon_core.tools.utils import SimplePopup

    # Show outdated pop-up
    def _on_show_inventory():
        from ayon_core.tools.utils import host_tools
        host_tools.show_scene_inventory(parent=parent)

    dialog = SimplePopup(parent=parent)
    dialog.setWindowTitle("Houdini scene has outdated content")
    dialog.set_message("There are outdated containers in "
                      "your Houdini scene.")
    dialog.on_clicked.connect(_on_show_inventory)
    dialog.show()


def on_open():
    # Local import because 'hda_utils' imports from this package
    from ayon_houdini.api import hda_utils

    hda_utils.cache_loader_expressions()

    if not hou.isUIAvailable():
        log.debug("Batch mode detected, ignoring `on_open` callbacks..")
        return

    log.info("Running callback on open..")

    # update houdini vars
    lib.update_houdini_vars_context_dialog()

    # Validate FPS after update_task_from_path to
    # ensure it is using correct FPS for the folder
    lib.validate_fps()

    if any_outdated_containers():
        parent = lib.get_main_window()
        if parent is None:
            # When opening Houdini with last workfile on launch the UI hasn't
            # initialized yet completely when the `on_open` callback triggers.
            # We defer the dialog popup to wait for the UI to become available.
            # We assume it will open because `hou.isUIAvailable()` returns True
            import hdefereval
            hdefereval.executeDeferred(_show_outdated_content_popup)
        else:
            _show_outdated_content_popup()

        log.warning("Scene has outdated content.")


def on_new():
    """Set project resolution and fps when create a new file"""

    if hou.hipFile.isLoadingHipFile():
        # This event also triggers when Houdini opens a file due to the
        # new event being registered to 'afterClear'. As such we can skip
        # 'new' logic if the user is opening a file anyway
        log.debug("Skipping on new callback due to scene being opened.")
        return

    log.info("Running callback on new..")
    _set_context_settings()

    # It seems that the current frame always gets reset to frame 1 on
    # new scene. So we enforce current frame to be at the start of the playbar
    # with execute deferred
    def _enforce_start_frame():
        start = hou.playbar.playbackRange()[0]
        hou.setFrame(start)

    if hou.isUIAvailable():
        import hdefereval
        hdefereval.executeDeferred(lib.start_workfile_template_builder)
        hdefereval.executeDeferred(_enforce_start_frame)
    else:
        # Run without execute deferred when no UI is available because
        # without UI `hdefereval` is not available to import
        _enforce_start_frame()


def get_or_create_ayon_container() -> "hou.OpNode":
    ayon_container = hou.node(AYON_CONTAINERS)
    if ayon_container:
        return ayon_container

    # Allow legacy name for the containers
    legacy_ayon_container = hou.node(LEGACY_AVALON_CONTAINERS)
    if legacy_ayon_container:
        return legacy_ayon_container

    parent_path, name = AYON_CONTAINERS.rsplit("/", 1)
    parent = hou.node(parent_path)
    return parent.createNode(
        "subnet", node_name=name
    )


def get_or_create_avalon_container():
    """Deprecated, please use `get_or_create_ayon_container` instead."""
    warnings.warn(
        "get_or_create_avalon_container is deprecated, "
        "please use get_or_create_ayon_container instead.",
        DeprecationWarning
    )
    return get_or_create_ayon_container()


def _set_context_settings():
    """Apply the project settings from the project definition

    Settings can be overwritten by a folder if the folder.attrib contains
    any information regarding those settings.

    Examples of settings:
        fps
        resolution
        renderer

    Returns:
        None
    """

    lib.reset_framerange()
    lib.update_houdini_vars_context()
