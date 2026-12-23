"""Check the Houdini load plugins through 'LoadContext' with AYON data.

For each load plugin: load, list, update to another version, switch and
remove a published representation, like the loader tool and scene inventory
do. Also checks that one load operation is one undo step, switching to
another load plugin, the workfile template builder placeholder hooks and
the add-on's users of the host's container records.

Representations are looked up by folder path, product and representation
name in the project, cases without published data are skipped. Nothing is
written to the server.

Without UI 'hou.ui' doesn't exist, some loaders look up the active network
editor with it. The check gives them a 'hou.ui' without network editors.

WARNING: Clears the current scene.

Run with hython, with the ayon-core client of the load API branch and its
python dependencies:

    hython tests/client/ayon_houdini/check_load_api.py
        --ayon-core <ayon-core>/client
        --site-packages <ayon-core>/.venv/Lib/site-packages
        --project <project name>

Needs AYON_SERVER_URL, AYON_API_KEY, AYON_BUNDLE_NAME, AYON_FOLDER_PATH and
AYON_TASK_NAME in the environment.
"""
from __future__ import annotations

import argparse
import glob
import importlib.util
import os
import sys
import traceback
import types

import hou

REPO_ROOT = os.path.abspath(
    os.path.join(os.path.dirname(__file__), "..", "..", "..")
)

# Load plugin, folder path, product name, representation name. The two
#   latest versions with the representation on disk are used, to load the
#   older one and update to the latest.
CASES = [
    ("AbcLoader", "/apps/maya", "pointcacheMain", "abc"),
    ("AbcArchiveLoader", "/apps/maya", "modelMain", "abc"),
    ("CameraLoader", "/apps/blender", "cameraMain", "abc"),
    ("BgeoLoader", "/apps/houdini", "pointcacheCacheNodeTest", "bgeo.sc"),
    ("VdbLoader", "/apps/houdini", "vdbcacheCacheNodeTest", "vdb"),
    ("FbxLoader", "/sweep/ayon-blender/fbx_maya_179", "modelMayaFbx", "fbx"),
    ("HdaLoader", "/film/sh020", "sh020_PR459B", "hda"),
    ("ImageLoader", "/sweep/resolve_issue4/sh030", "plateVideo_1", "exr"),
    (
        "ImageCopernicusLoader",
        "/sweep/resolve_issue4/sh030",
        "plateVideo_1",
        "exr",
    ),
    ("USDSublayerLoader", "/apps/maya", "usdMain", "usd"),
    ("USDReferenceLoader", "/apps/maya", "usdMain", "usd"),
    ("SopUsdImportLoader", "/apps/houdini", "modelMain", "usd"),
    ("LOPLoadAssetLoader", "/apps/houdini", "modelMain", "usd"),
    ("LOPLoadShotLoader", "/apps/maya", "usdMain", "usd"),
    ("FilePathLoader", "/apps/houdini", "pointcacheCacheNodeTest", "bgeo.sc"),
    ("LayoutLoader", "/apps/maya", "layoutMain", "json"),
    ("AssLoader", "/sweep/ayon-maya/ass_looks", "assMain", "ass"),
]
# Plugins of the add-on not covered by CASES, with the reason
NOT_CHECKED = {
    "RedshiftProxyLoader": "needs Redshift and a published 'rs' proxy",
    "ShowInUsdview": "starts usdview",
}


def parse_args():
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--ayon-core", required=True)
    parser.add_argument("--site-packages", required=True)
    parser.add_argument("--project", required=True)
    return parser.parse_args()


def setup(args):
    sys.path[:0] = [
        args.ayon_core,
        os.path.join(args.ayon_core, "ayon_core", "vendor", "python"),
        os.path.join(REPO_ROOT, "client"),
    ]
    sys.path.append(args.site_packages)
    os.environ["AYON_PROJECT_NAME"] = args.project
    os.environ["AYON_HOST_NAME"] = "houdini"

    # Like the add-on's HOUDINI_PATH at launch, kept on 'hipFile.clear'
    otls = os.path.join(REPO_ROOT, "client", "ayon_houdini", "startup", "otls")
    for path in glob.glob(os.path.join(otls, "*.hda")):
        hou.hda.installFile(
            path, oplibraries_file="Scanned Asset Library Directories"
        )

    from ayon_core.pipeline import install_host
    from ayon_houdini.api import HoudiniHost

    host = HoudiniHost()
    install_host(host)
    if not hasattr(hou, "ui"):
        hou.ui = types.SimpleNamespace(paneTabOfType=lambda *args: None)
    return host


def get_contexts(load_context, folder_path, product_name, repre_name):
    """Contexts of the representation in the two latest versions."""
    import ayon_api
    from ayon_core.pipeline.load import get_representation_path_from_context

    project_name = load_context.get_project_name()
    folder = ayon_api.get_folder_by_path(project_name, folder_path)
    if not folder:
        return []
    product = ayon_api.get_product_by_name(
        project_name, product_name, folder["id"]
    )
    if not product:
        return []
    versions = ayon_api.get_versions(
        project_name, product_ids={product["id"]}, hero=False
    )
    repres = ayon_api.get_representations(
        project_name,
        version_ids={version["id"] for version in versions},
        representation_names={repre_name},
    )
    contexts = load_context.get_representation_contexts(
        {repre["id"] for repre in repres}, project_name
    )
    return sorted(
        (
            context
            for context in contexts.values()
            if os.path.exists(
                get_representation_path_from_context(
                    context.to_legacy_dict()
                )
            )
        ),
        key=lambda context: context.version_entity["version"],
    )[-2:]


class Checker:
    def __init__(self):
        self.rows = []

    def check(self, label, condition, message=""):
        self.rows.append((label, bool(condition), message))
        state = "ok" if condition else "FAILED"
        print(f"  [{state}] {label} {message}", flush=True)
        return bool(condition)

    def check_result(self, label, result):
        errors = [
            f"{item.error}\n{item.traceback or ''}" for item in result.errors
        ]
        return self.check(label, result.success, "\n".join(errors))


def get_listed(load_context, container):
    load_context.reset_containers()
    return load_context.get_containers().get(container.id)


def check_case(checker, load_context, identifier, contexts):
    old_context, new_context = contexts[0], contexts[-1]
    name = identifier

    result = load_context.load_representations(identifier, [old_context])
    if not checker.check_result(f"{name} load", result):
        return
    if not checker.check(
        f"{name} load returns one container", len(result.containers) == 1
    ):
        return
    container = result.containers[0]
    node = hou.node(container.scene_identifier)
    checker.check(f"{name} container node exists", node is not None)

    listed = get_listed(load_context, container)
    checker.check(
        f"{name} listed",
        listed is not None
        and listed.load_plugin_identifier == identifier
        and listed.representation_id == old_context.representation_id
        and listed.project_name == old_context.project_name,
        "" if listed is None else f"{listed.representation_id}",
    )
    if listed is None:
        return

    version = new_context.version_entity["version"]
    result = load_context.update_containers([listed], version)
    checker.check_result(f"{name} update to v{version:03d}", result)
    listed = get_listed(load_context, container)
    checker.check(
        f"{name} listed after update",
        listed is not None
        and listed.representation_id == new_context.representation_id,
        "" if listed is None else f"{listed.representation_id}",
    )
    if listed is None:
        return

    # Switch of an own container updates it in place
    result = load_context.switch_containers(
        identifier, [(listed, old_context)]
    )
    checker.check_result(f"{name} switch back", result)
    listed = get_listed(load_context, container)
    checker.check(
        f"{name} listed after switch",
        listed is not None
        and listed.representation_id == old_context.representation_id
        and hou.node(listed.scene_identifier) is not None,
    )
    if listed is None:
        return

    result = load_context.remove_containers([listed])
    checker.check_result(f"{name} remove", result)
    checker.check(
        f"{name} node removed",
        hou.node(container.scene_identifier) is None,
    )
    checker.check(
        f"{name} not listed after remove",
        get_listed(load_context, container) is None,
    )


def check_undo(checker, load_context, contexts):
    """Each operation on a selection is one undo step."""
    if not hou.undos.areEnabled():
        checker.check("undo: undos enabled", False)
        return
    old_context, new_context = contexts[0], contexts[-1]
    hou.hipFile.clear(suppress_save_prompt=True)

    def get_plugin_ids():
        load_context.reset_containers()
        return sorted(
            container.load_plugin_identifier
            for container in load_context.get_containers().values()
        )

    def get_containers(paths):
        load_context.reset_containers()
        containers = load_context.get_containers()
        return [containers.get(path) for path in paths]

    def get_repre_ids(paths):
        return [
            None if container is None else container.representation_id
            for container in get_containers(paths)
        ]

    def check_undo_redo(operation, undone, redone):
        labels = hou.undos.undoLabels()
        checker.check(
            f"undo: {operation} is one step 'AYON {operation}'",
            labels[:1] == (f"AYON {operation}",),
            f"{labels[:2]}",
        )
        hou.undos.performUndo()
        checker.check(
            f"undo: one undo reverts the whole {operation}", undone()
        )
        hou.undos.performRedo()
        checker.check(f"undo: redo restores the whole {operation}", redone())

    def all_exist(paths):
        return all(hou.node(path) is not None for path in paths)

    def none_exist(paths):
        return all(hou.node(path) is None for path in paths)

    result = load_context.load_representations(
        "AbcLoader", [old_context, old_context]
    )
    if not checker.check_result("undo: load 2", result):
        return
    paths = [container.scene_identifier for container in result.containers]
    check_undo_redo(
        "load", lambda: none_exist(paths), lambda: all_exist(paths)
    )

    result = load_context.update_containers(
        get_containers(paths), new_context.version_entity["version"]
    )
    checker.check_result("undo: update 2", result)
    check_undo_redo(
        "update",
        lambda: get_repre_ids(paths) == [old_context.representation_id] * 2,
        lambda: get_repre_ids(paths) == [new_context.representation_id] * 2,
    )

    result = load_context.switch_containers(
        "AbcArchiveLoader",
        [(container, old_context) for container in get_containers(paths)],
    )
    checker.check_result("undo: switch 2 to AbcArchiveLoader", result)
    new_paths = [
        container.scene_identifier for container in result.containers
    ]
    # Check by load plugin, a new node can get the path of an old node
    # removed before it
    check_undo_redo(
        "switch",
        lambda: get_plugin_ids() == ["AbcLoader"] * 2,
        lambda: get_plugin_ids() == ["AbcArchiveLoader"] * 2,
    )

    result = load_context.remove_containers(get_containers(new_paths))
    checker.check_result("undo: remove 2", result)
    check_undo_redo(
        "remove", lambda: all_exist(new_paths), lambda: none_exist(new_paths)
    )


def switch_to_plugin(load_context, identifier, old, context):
    """Switch a container, with the old node's position on its removal.

    The loader of the new node may move nearby nodes out of its way, also
        the old node, so the new node takes the place the old node has
        when it is removed.
    """
    plugin = load_context.get_plugin(old.load_plugin_identifier)
    positions = []

    def remove(container):
        positions.append(hou.node(container.scene_identifier).position())
        type(plugin)._remove_container(plugin, container)

    plugin.remove = remove
    try:
        result = load_context.switch_containers(identifier, [(old, context)])
    finally:
        del plugin.remove
    return result, positions[0] if positions else None


def check_switch_plugin(checker, load_context, contexts):
    """Switch a container to another load plugin."""
    result = load_context.load_representations("AbcLoader", contexts[:1])
    if not checker.check_result("switch plugin: load", result):
        return
    old = result.containers[0]
    result, position = switch_to_plugin(
        load_context, "AbcArchiveLoader", old, contexts[-1]
    )
    checker.check_result("switch plugin: AbcLoader > AbcArchiveLoader", result)
    new = result.containers[0] if result.containers else None
    new_node = None if new is None else hou.node(new.scene_identifier)
    checker.check(
        "switch plugin: old removed, new loaded in its place",
        hou.node(old.scene_identifier) is None
        and new_node is not None
        and new_node.type().name() == "alembicarchive"
        and new_node.position() == position,
    )
    if new is not None:
        listed = get_listed(load_context, new)
        checker.check(
            "switch plugin: listed with the new plugin",
            listed is not None
            and listed.load_plugin_identifier == "AbcArchiveLoader",
        )
        load_context.remove_containers([listed])


def check_switch_connections(checker, load_context, contexts):
    """A switch to another plugin keeps the node's connections."""
    result = load_context.load_representations(
        "USDReferenceLoader", contexts[:1]
    )
    if not checker.check_result("switch connections: load", result):
        return
    old = result.containers[0]
    old_node = hou.node(old.scene_identifier)
    network = old_node.parent()
    upstream = network.createNode("null", "upstream")
    downstream = network.createNode("null", "downstream")
    old_node.setInput(0, upstream)
    downstream.setInput(0, old_node)

    result, position = switch_to_plugin(
        load_context, "USDSublayerLoader", old, contexts[-1]
    )
    checker.check_result(
        "switch connections: USDReferenceLoader > USDSublayerLoader", result
    )
    new_node = None
    if result.containers:
        new_node = hou.node(result.containers[0].scene_identifier)
    checker.check(
        "switch connections: new node takes position and connections",
        hou.node(old.scene_identifier) is None
        and new_node is not None
        and new_node.type().name() == "sublayer"
        and new_node.position() == position
        and new_node.inputs()[:1] == (upstream,)
        and downstream.inputs() == (new_node,),
        f"{new_node} inputs {new_node and new_node.inputs()},"
        f" downstream inputs {downstream.inputs()}",
    )
    load_context.reset_containers()
    load_context.remove_containers(load_context.get_containers().values())


def check_layout_namespaces(checker, load_context, contexts):
    """Layout elements are named after their instance names."""
    import json
    from ayon_core.pipeline.load import get_representation_path_from_context

    context = contexts[-1]
    path = get_representation_path_from_context(context.to_legacy_dict())
    with open(path) as stream:
        instance_names = {
            element["instance_name"] for element in json.load(stream)
        }
    result = load_context.load_representations("LayoutLoader", [context])
    if not checker.check_result("layout: load", result):
        return
    node = hou.node(result.containers[0].scene_identifier)
    names = [
        member.name()
        for member in node.parm("AYON_layout_members").evalAsNodes()
    ]
    checker.check(
        "layout: elements named after their instance names",
        len(names) == len(instance_names)
        and all(
            any(name.startswith(f"{instance}_") for instance in instance_names)
            for name in names
        ),
        f"{names} for {sorted(instance_names)}",
    )
    load_context.reset_containers()
    load_context.remove_containers(load_context.get_containers().values())


def check_frame_range(checker, load_context, contexts):
    context = contexts[-1]
    attrib = context.version_entity["attrib"]
    for identifier, handles in (
        ("SetFrameRangeLoader", False),
        ("SetFrameRangeWithHandlesLoader", True),
    ):
        result = load_context.load_representations(identifier, [context])
        checker.check_result(f"{identifier} load", result)
        start, end = attrib["frameStart"], attrib["frameEnd"]
        if handles:
            start -= attrib.get("handleStart", 0)
            end += attrib.get("handleEnd", 0)
        checker.check(
            f"{identifier} sets {start}-{end}",
            tuple(hou.playbar.frameRange()) == (start, end)
            and not result.containers,
            f"{hou.playbar.frameRange()}",
        )


def check_placeholder(checker, host, contexts):
    """Load placeholder of the workfile template builder."""
    from ayon_houdini.api.workfile_template_builder import (
        HoudiniTemplateBuilder,
    )

    builder = HoudiniTemplateBuilder(host)
    placeholder_plugin = builder.placeholder_plugins["ayon.load.placeholder"]
    context = contexts[-1]
    data = {
        "builder_type": "all_folders",
        "product_type": context.product_base_type,
        "product_name": context.product_name,
        "folder_path": context.folder_path,
        "representation": context.representation_name,
        "loader": "BgeoLoader",
        "loader_args": "",
        "order": 0,
        "keep_placeholder": True,
        "version": "latest",
        "link_type": "",
        "folder_path_regex": "",
        "product_name_regex": "",
    }
    placeholder_plugin.create_placeholder(dict(data))
    placeholders = placeholder_plugin.collect_placeholders()
    checker.check(
        "placeholder: created in a SOP network",
        len(placeholders) == 1
        and hou.node(placeholders[0].scene_identifier).type().category()
        == hou.sopNodeTypeCategory(),
    )
    if not placeholders:
        return
    placeholder = placeholders[0]
    network = hou.node(placeholder.scene_identifier).parent()
    loaded = []
    original = placeholder_plugin.load_succeed

    def load_succeed(_placeholder, container):
        loaded.append(container)
        original(_placeholder, container)

    placeholder_plugin.load_succeed = load_succeed
    placeholder_plugin.populate_load_placeholder(placeholder)
    merges = [
        node for node in network.children()
        if node.type().name() == "object_merge"
    ]
    checker.check(
        "placeholder: populated with an object merge of the container",
        len(loaded) == 1
        and len(merges) == 1
        and merges[0].evalParm("objpath1") == loaded[0].scene_identifier,
        f"{loaded}",
    )


def import_plugin_module(*parts):
    path = os.path.join(REPO_ROOT, "client", "ayon_houdini", "plugins", *parts)
    spec = importlib.util.spec_from_file_location(
        os.path.splitext(parts[-1])[0], path
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def check_scene_inventory(checker, host, load_context, contexts):
    """The scene inventory lists, updates, switches and removes."""
    from ayon_core.tools.sceneinventory import SceneInventoryController

    old_context, new_context = contexts[0], contexts[-1]
    result = load_context.load_representations("AbcLoader", [old_context])
    if not checker.check_result("inventory: load", result):
        return
    item_id = result.containers[0].scene_identifier
    controller = SceneInventoryController(host)

    def get_items(loader_name):
        controller.reset()
        return [
            item for item in controller.get_container_items()
            if item.loader_name == loader_name
        ]

    items = get_items("AbcLoader")
    checker.check(
        "inventory: lists the container by node path",
        [item.item_id for item in items] == [item_id]
        and items[0].representation_id == old_context.representation_id,
    )
    errors = controller.update_containers(
        [item_id], [new_context.version_entity["version"]]
    )
    items = get_items("AbcLoader")
    checker.check(
        "inventory: update",
        not errors
        and len(items) == 1
        and items[0].representation_id == new_context.representation_id,
        f"{errors}",
    )
    errors = controller.switch_containers(
        old_context.project_name,
        "AbcArchiveLoader",
        [item_id],
        [old_context.representation_id],
    )
    items = get_items("AbcArchiveLoader")
    checker.check(
        "inventory: switch to another plugin",
        not errors
        and len(items) == 1
        and items[0].representation_id == old_context.representation_id
        and not get_items("AbcLoader"),
        f"{errors}",
    )
    if not items:
        return
    errors = controller.remove_containers([items[0].item_id])
    checker.check(
        "inventory: remove",
        not errors
        and hou.node(items[0].item_id) is None
        and not get_items("AbcArchiveLoader"),
        f"{errors}",
    )


def check_host_records(checker, host, load_context, contexts):
    """Users of the host's container records get the node."""
    from ayon_core.tools.sceneinventory import SceneInventoryController
    from ayon_houdini.api.lib import (
        get_camera_from_container,
        get_current_task_entity,
        get_resolution_from_entity,
    )

    result = load_context.load_representations("CameraLoader", contexts[:1])
    if not checker.check_result("records: load camera", result):
        return
    node = hou.node(result.containers[0].scene_identifier)
    host_record = next(
        record for record in host.get_containers()
        if record["objectName"] == node.path()
    )
    checker.check(
        "records: host records hold the node", host_record["node"] == node
    )
    checker.check(
        "records: loaded container keeps its record with the node",
        result.containers[0].transient_data["host_record"]["node"] == node,
    )
    # Inventory actions get the records of the listed items
    controller = SceneInventoryController(host)
    controller.get_container_items()
    record = controller.get_containers_by_item_ids([node.path()]).get(
        node.path()
    )
    checker.check(
        "records: scene inventory gives the record with the node",
        record is not None and record["node"] == node,
    )
    if record is None:
        load_context.remove_containers(result.containers)
        return

    collect_inputs = import_plugin_module("publish", "collect_inputs.py")
    camera = get_camera_from_container(node)
    members = collect_inputs.get_container_members(record)
    checker.check(
        "records: collect inputs finds the container members",
        node in members and camera in members,
    )

    resolution = get_resolution_from_entity(get_current_task_entity())
    if resolution:
        camera.parm("resx").set(1)
        action = import_plugin_module(
            "inventory", "set_camera_resolution.py"
        ).SetCameraResolution()
        action.process([record])
        checker.check(
            "records: set camera resolution",
            camera.evalParm("resx") == resolution[0],
            f"resx {camera.evalParm('resx')}, expected {resolution[0]}",
        )
    load_context.remove_containers(result.containers)


def main():
    args = parse_args()
    host = setup(args)

    from ayon_core.pipeline.load import LoadContext
    from ayon_core.pipeline.load.plugins import LegacyLoadPlugin

    hou.hipFile.clear(suppress_save_prompt=True)
    load_context = LoadContext(host)
    plugins = load_context.get_plugins()
    checker = Checker()

    from ayon_houdini.api.pipeline import LOAD_PATH
    load_path = os.path.normcase(os.path.normpath(LOAD_PATH))
    own = {
        identifier: plugin
        for identifier, plugin in plugins.items()
        if os.path.normcase(os.path.dirname(
            sys.modules[type(plugin).__module__].__file__
        )) == load_path
        or (
            isinstance(plugin, LegacyLoadPlugin)
            and os.path.normcase(os.path.dirname(
                sys.modules[plugin.plugin_cls.__module__].__file__
            )) == load_path
        )
    }
    legacy = sorted(
        identifier for identifier, plugin in own.items()
        if isinstance(plugin, LegacyLoadPlugin)
    )
    checker.check(
        f"all {len(own)} plugins of the add-on are load plugins",
        not legacy,
        f"legacy: {legacy}",
    )

    arnold = hou.nodeType(hou.objNodeTypeCategory(), "arnold::procedural")
    skipped = dict(NOT_CHECKED)
    for identifier, folder_path, product_name, repre_name in CASES:
        print(f"{identifier}: {folder_path} {product_name} {repre_name}")
        contexts = get_contexts(
            load_context, folder_path, product_name, repre_name
        )
        if len(contexts) < 2:
            skipped[identifier] = "no two published versions"
            continue
        if identifier == "AssLoader" and arnold is None:
            result = load_context.load_representations(
                identifier, contexts[:1]
            )
            checker.check(
                "AssLoader fails without Arnold, nothing left behind",
                not result.success
                and not hou.node("/obj").children()[1:],
                result.items[0].error,
            )
            skipped[identifier] = "Arnold not installed, load failure only"
            continue
        try:
            check_case(checker, load_context, identifier, contexts)
        except Exception:
            checker.check(
                f"{identifier} raised", False, traceback.format_exc()
            )

    abc = get_contexts(load_context, "/apps/maya", "pointcacheMain", "abc")
    check_undo(checker, load_context, abc)
    check_switch_plugin(checker, load_context, abc)
    check_switch_connections(checker, load_context, get_contexts(
        load_context, "/apps/maya", "usdMain", "usd"
    ))
    check_layout_namespaces(checker, load_context, get_contexts(
        load_context, "/apps/maya", "layoutMain", "json"
    ))
    check_frame_range(checker, load_context, get_contexts(
        load_context, "/apps/maya", "animationrigMain1", "abc"
    ))
    hou.hipFile.clear(suppress_save_prompt=True)
    check_scene_inventory(checker, host, load_context, abc)
    hou.hipFile.clear(suppress_save_prompt=True)
    check_host_records(checker, host, load_context, get_contexts(
        load_context, "/apps/blender", "cameraMain", "abc"
    ))
    hou.hipFile.clear(suppress_save_prompt=True)
    check_placeholder(checker, host, get_contexts(
        load_context, "/apps/houdini", "pointcacheCacheNodeTest", "bgeo.sc"
    ))

    failed = [row for row in checker.rows if not row[1]]
    print()
    print(f"Houdini {hou.applicationVersionString()}:"
          f" {len(checker.rows) - len(failed)}/{len(checker.rows)} checks ok")
    for identifier, reason in sorted(skipped.items()):
        print(f"  not checked: {identifier}: {reason}")
    for label, _, message in failed:
        print(f"  FAILED: {label} {message}")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
