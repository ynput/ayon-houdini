# -*- coding: utf-8 -*-
"""Houdini specific AYON/Pyblish plugin definitions."""
from __future__ import annotations

import collections
import contextlib
import os
import re
from typing import Any, Dict, Optional

import hou

import clique
import pyblish.api
from ayon_core.pipeline import (
    CreatorError,
    Creator,
    CreatedInstance,
    AYON_CONTAINER_ID,
    AYON_INSTANCE_ID,
    AVALON_INSTANCE_ID,
    load,
    publish,
)
from ayon_core.pipeline.load import (
    ContainerItem,
    LoadError,
    LoadItem,
    LoadPlugin,
    RepresentationContext,
)
from ayon_core.lib import BoolDef
from ayon_core.pipeline.staging_dir import StagingDir

from . import pipeline
from .lib import (
    imprint, read_parameters, lsattr, render_rop,
    add_self_publish_button,
    expand_houdini_string,
    find_active_network,
)
from .usd import get_ayon_entity_uri_from_representation_context


SETTINGS_CATEGORY = "houdini"

REMAP_CREATOR_IDENTIFIERS: Dict[str, str] = {
    "io.openpype.creators.houdini.ass":
        "io.ayon.creators.houdini.ass",
    "io.openpype.creators.houdini.arnold_rop":
        "io.ayon.creators.houdini.arnold_rop",
    "io.openpype.creators.houdini.bgeo":
        "io.ayon.creators.houdini.bgeo",
    "io.openpype.creators.houdini.camera":
        "io.ayon.creators.houdini.camera",
    "io.openpype.creators.houdini.hda": "io.ayon.creators.houdini.hda",
    "io.openpype.creators.houdini.imagesequence":
        "io.ayon.creators.houdini.imagesequence",
    "io.openpype.creators.houdini.karma_rop":
        "io.ayon.creators.houdini.karma_rop",
    "io.openpype.creators.houdini.mantra_rop":
        "io.ayon.creators.houdini.mantra_rop",
    "io.openpype.creators.houdini.model": "io.ayon.creators.houdini.model",
    "io.openpype.creators.houdini.pointcache":
        "io.ayon.creators.houdini.pointcache",
    "io.openpype.creators.houdini.redshiftproxy":
        "io.ayon.creators.houdini.redshiftproxy",
    "io.openpype.creators.houdini.redshift_rop":
        "io.ayon.creators.houdini.redshift_rop",
    "io.openpype.creators.houdini.review": "io.ayon.creators.houdini.review",
    "io.openpype.creators.houdini.staticmesh.fbx":
        "io.ayon.creators.houdini.staticmesh.fbx",
    "io.openpype.creators.houdini.usd": "io.ayon.creators.houdini.usd",
    "io.openpype.creators.houdini.usd.look":
        "io.ayon.creators.houdini.usd.look",
    "io.openpype.creators.houdini.usdrender":
        "io.ayon.creators.houdini.usdrender",
    "io.openpype.creators.houdini.vray_rop":
        "io.ayon.creators.houdini.vray_rop",
    "io.openpype.creators.houdini.vdbcache":
        "io.ayon.creators.houdini.vdbcache",
    "io.openpype.creators.houdini.workfile":
        "io.ayon.creators.houdini.workfile",
}

# For backwards compatibility starting from ayon-houdini 0.4.6 we will
# remap the AYON creator identifiers to their legacy ones. This way, for the
# time being no remapping occurs yet. But it will allow for a few releases to
# occur that could still open scenes with the newer identifiers if a user needs
# to downgrade versions.
# When removing this all the Creators should update their `identifier` to the
# new identifier too.
REMAP_CREATOR_IDENTIFIERS = {
    new: old for old, new in REMAP_CREATOR_IDENTIFIERS.items()
}


class HoudiniCreatorBase(object):
    @staticmethod
    def cache_instance_data(shared_data):
        """Cache instances for Creators to shared data.

        Create `houdini_cached_instances` key when needed in shared data and
        fill it with all collected instances from the scene under its
        respective creator identifiers.

        Create `houdini_cached_legacy_instance` key for any legacy instances
        detected in the scene as instances per product type (legacy: family).

        Args:
            Dict[str, Any]: Shared data.

        """
        if shared_data.get("houdini_cached_instances") is None:
            cache = dict()
            cache_legacy = dict()

            nodes = []
            for id_type in [AYON_INSTANCE_ID, AVALON_INSTANCE_ID]:
                nodes.extend(
                    lsattr("id", id_type, recurse_in_locked_nodes=False)
                )
            for node in nodes:

                # Exclude nodes that are not editable because they are
                # inside a locked HDA, because those currently would fail
                # to apply instance attributes, etc. - Fix #332
                # TODO: Implement #333: Support creator instances in HDAs
                if not node.isEditableInsideLockedHDA():
                    continue

                creator_identifier_parm = node.parm("creator_identifier")
                if creator_identifier_parm:
                    # creator instance
                    creator_id = creator_identifier_parm.eval()

                    # Allow legacy creator identifiers to be remapped
                    creator_id = REMAP_CREATOR_IDENTIFIERS.get(
                        creator_id, creator_id)

                    cache.setdefault(creator_id, []).append(node)

                else:
                    # legacy instance
                    family_parm = node.parm("family")
                    if not family_parm:
                        # must be a broken instance
                        continue

                    family = family_parm.eval()
                    cache_legacy.setdefault(family, []).append(node)

            shared_data["houdini_cached_instances"] = cache
            shared_data["houdini_cached_legacy_instance"] = cache_legacy

        return shared_data

    @staticmethod
    def create_instance_node(
        folder_path,
        node_name,
        parent,
        node_type="geometry",
        pre_create_data=None,
        instance_data=None
    ):
        """Create node representing instance.

        Arguments:
            folder_path (str): Folder path.
            node_name (str): Name of the new node.
            parent (str): Name of the parent node.
            node_type (str, optional): Type of the node.
            pre_create_data (Optional[Dict]): Pre create data.
            instance_data (Optional[Dict]): Instance data.

        Returns:
            hou.Node: Newly created instance node.

        """
        parent_node = hou.node(parent)
        instance_node = parent_node.createNode(
            node_type, node_name=node_name)
        instance_node.moveToGoodPosition()
        return instance_node


class HoudiniCreator(Creator, HoudiniCreatorBase):
    """Base class for most of the Houdini creator plugins."""
    selected_nodes = []
    settings_name = None
    add_publish_button = False
    default_staging_dir = "$HIP/ayon"
    enable_staging_path_management = True
    skip_discovery = True

    # Parameter names every instance node stores. Mirrors the private
    # `__immutable_keys` and `__required_keys` of `CreatedInstance` in
    # `ayon_core/pipeline/create/structures.py`. 'instance_id' is not
    # stored, it comes from the node path.
    instance_data_keys = (
        # __immutable_keys
        "id",
        "productType",
        "productBaseType",
        "creator_identifier",
        "creator_attributes",
        "publish_attributes",
        # __required_keys. 'productName' is stored as 'AYON_productName'
        # to avoid clashing with Houdini's built-in 'productName' parameter
        # (e.g. on the Karma ROP).
        "folderPath",
        "task",
        "active",
        "AYON_productName",
        # Set by `CreatedInstance` but not in either list.
        "variant",
        # Legacy OpenPype keys, still read by `CreatedInstance`.
        "asset",
        "subset",
        "family",
    )
    # Top-level keys a specific creator stores in addition to the above.
    extra_instance_data_keys = ()

    settings_category = SETTINGS_CATEGORY

    def get_instance_data_keys(self):
        """Return the parameter names to read from the instance node.

        Yields:
            str: Parameter name.

        """
        yield from self.instance_data_keys
        yield from self.extra_instance_data_keys

    def create(self, product_name, instance_data, pre_create_data):
        try:
            self.selected_nodes = []

            if pre_create_data.get("use_selection"):
                self.selected_nodes = hou.selectedNodes()

            # Get the node type and remove it from the data, not needed
            node_type = instance_data.pop("node_type", None)
            if node_type is None:
                node_type = "geometry"

            folder_path = instance_data["folderPath"]

            instance_node = self.create_instance_node(
                folder_path,
                product_name,
                "/out",
                node_type,
                pre_create_data,
                instance_data=instance_data
            )

            self.customize_node_look(instance_node)

            instance_data["instance_node"] = instance_node.path()
            instance_data["instance_id"] = instance_node.path()
            instance_data["families"] = self.get_publish_families()
            product_type = (
                instance_data.get("productType")
                or self.product_base_type
            )
            instance = CreatedInstance(
                product_type=product_type,
                product_base_type=self.product_base_type,
                product_name=product_name,
                data=instance_data,
                creator=self)

            if self.enable_staging_path_management:
                staging_dir_info = self.get_staging_dir(instance)
                staging_dir = staging_dir_info.directory

                if self.expand_staging_dir:
                    with hou.ScriptEvalContext(instance_node):
                        # Expand vars only without expanding expressions
                        #   to keep dynamic link to ROP parameters.
                        staging_dir = expand_houdini_string(staging_dir)

                self.set_node_staging_dir(
                    instance_node,
                    staging_dir,
                    instance,
                    pre_create_data
                )

            self._add_instance_to_context(instance)
            self.imprint(instance_node, instance.data_to_store())

            if self.add_publish_button:
                add_self_publish_button(instance_node)

            return instance

        except hou.Error as exc:
            raise CreatorError(f"Creator error: {exc}") from exc

    def lock_parameters(self, node, parameters):
        """Lock list of specified parameters on the node.

        Args:
            node (hou.Node): Houdini node to lock parameters on.
            parameters (list of str): List of parameter names.

        """
        for name in parameters:
            parm = node.parm(name)
            if not parm:
                continue
            try:
                parm.lock(True)
            except AttributeError:
                self.log.debug("missing lock pattern {}".format(name))

    def collect_instances(self):
        # cache instances  if missing
        self.cache_instance_data(self.collection_shared_data)
        for instance in self.collection_shared_data[
                "houdini_cached_instances"].get(self.identifier, []):

            # Read only the declared keys so that other parameters on the
            # node (e.g. ramps) are not collected as instance data.
            node_data = read_parameters(
                instance,
                self.get_instance_data_keys()
            )

            # Node paths are always the full node path since that is unique
            # Because it's the node's path it's not written into attributes
            # but explicitly collected
            node_path = instance.path()
            node_data["instance_id"] = node_path
            node_data["instance_node"] = node_path
            node_data["families"] = self.get_publish_families()
            if "AYON_productName" in node_data:
                node_data["productName"] = node_data.pop("AYON_productName")

            created_instance = CreatedInstance.from_existing(
                node_data, self
            )
            self._add_instance_to_context(created_instance)

    def update_instances(self, update_list):
        for created_inst, changes in update_list:
            instance_node = hou.node(created_inst.get("instance_node"))
            new_values = {
                key: changes[key].new_value
                for key in changes.changed_keys
            }
            # Update parm templates and values
            self.imprint(
                instance_node,
                new_values,
                update=True
            )

    def imprint(self, node, values, update=False):
        # Never store instance node and instance id since that data comes
        # from the node's path
        if "productName" in values:
            values["AYON_productName"] = values.pop("productName")
        values.pop("instance_node", None)
        values.pop("instance_id", None)
        values.pop("families", None)

        undeclared = set(values) - set(self.get_instance_data_keys())
        if undeclared:
            self.log.warning(
                f"{self.identifier} stores keys that are not read back on "
                f"collection: {', '.join(sorted(undeclared))}. "
                "Add them to 'extra_instance_data_keys'."
            )
        imprint(node, values, update=update)

    def remove_instances(self, instances):
        """Remove specified instance from the scene.

        This is only removing `id` parameter so instance is no longer
        instance, because it might contain valuable data for artist.

        """
        for instance in instances:
            instance_node = hou.node(instance.data.get("instance_node"))
            if instance_node:
                instance_node.destroy()

            self._remove_instance_from_context(instance)

    def get_pre_create_attr_defs(self):
        return [
            BoolDef("use_selection", default=True, label="Use selection")
        ]

    @staticmethod
    def customize_node_look(
            node, color=None,
            shape="chevron_down"):
        """Set custom look for instance nodes.

        Args:
            node (hou.Node): Node to set look.
            color (hou.Color, Optional): Color of the node.
            shape (str, Optional): Shape name of the node.

        Returns:
            None

        """
        if not color:
            color = hou.Color((0.616, 0.871, 0.769))
        node.setUserData('nodeshape', shape)
        node.setColor(color)

    def get_publish_families(self):
        """Return families for the instances of this creator.

        Allow a Creator to define multiple families so that a creator can
        e.g. specify `usd` and `usdrop`.

        There is no need to override this method if you only have the
        primary family defined by the `product_type` property as that will
        always be set.

        Returns:
            List[str]: families for instances of this creator
        """
        return []

    def get_network_categories(self):
        """Return in which network view type this creator should show.

        The node type categories returned here will be used to define where
        the creator will show up in the TAB search for nodes in Houdini's
        Network View.

        This can be overridden in inherited classes to define where that
        particular Creator should be visible in the TAB search.

        Returns:
            list: List of houdini node type categories

        """
        return [hou.ropNodeTypeCategory()]

    def apply_settings(self, project_settings):
        """Method called on initialization of plugin to apply settings."""

        # Apply General Settings
        houdini_general_settings = project_settings["houdini"]["general"]
        self.add_publish_button = houdini_general_settings.get(
            "add_self_publish_button", False)

        # Apply Creator Settings
        create_settings = project_settings["houdini"]["create"]
        set_rop_output = create_settings["set_rop_output"]
        self.enable_staging_path_management = set_rop_output["enabled"]
        self.expand_staging_dir = set_rop_output["expand_vars"]
        self.default_staging_dir = \
            set_rop_output["default_output_dir"] or self.default_staging_dir

        settings_name = self.settings_name
        if settings_name is None:
            settings_name = self.__class__.__name__


        settings = create_settings.get(settings_name)
        if settings is None:
            self.log.debug(
                "No settings found for {}".format(self.__class__.__name__)
            )
            return

        for key, value in settings.items():
            setattr(self, key, value)

        self.product_type_items = self._convert_product_type_items(
            self.product_type_items
        )

    def get_staging_dir(self, instance) -> Optional[StagingDir]:
        """Get Staging Dir

        Return the staging dir and persistence from instance.

        This method falls back to the default output path defined in settings
        `ayon+settings://houdini/general/rop_output/default_output_dir`

        Args:
            instance (CreatedInstance): Instance for which should be staging
                dir gathered.

        Returns:
            Optional[StagingDir]: Staging dir path
        """

        staging_dir_info = super().get_staging_dir(instance)

        if staging_dir_info is None:
            staging_dir_info = StagingDir(
                self.default_staging_dir,
                is_persistent=False,
                is_custom=True,
            )

        staging_dir_info.directory = (
            staging_dir_info.directory
            .replace("\\", "/")
            .rstrip("/")
        )

        return staging_dir_info

    def set_node_staging_dir(
            self, node: hou.Node,
            staging_dir: str,
            instance: CreatedInstance,
            pre_create_data: dict
    ):
        """Set Node Staging Dir

        Args:
            node (hou.Node): Houdini node to set its output directory.
            staging_dir (str): Staging output directory.
            instance (CreatedInstance): Instance object associated
                with the given node.
            pre_create_data(dict): Data based on pre creation attributes.

        """

        raise NotImplementedError(
            f"{self.__class__.__name__} "
            "doesn't implement `set_node_staging_dir`"
        )


class RenderLegacyProductTypeCreator(HoudiniCreator):
    """Creator for Render ROPs to allow toggling between legacy product types
    and the 'render' product type. This is mostly for backwards
    compatibility. See #214."""

    # Overriding `product_type` avoids linters complaining that the attribute
    # is actually a property that can't be assigned to in `apply_settings`
    # because it inherits as property from `Creator`.
    product_base_type = "render"
    product_type = "render"


def get_collapsible_vars() -> Dict[str, str]:
    """Return which variables keys may be collapsed to if path starts with
    the values."""
    collapsible_vars = {}
    for key, value in os.environ.items():
        if key.startswith("AYON_PROJECT_ROOT_"):
            if not value:
                continue
            collapsible_vars[key] = value.replace("\\", "/")

    # Sort by length to ensure that the longest matching key is first
    # so that the nearest matching root is used
    return {
        key: value
        for key, value
        in sorted(collapsible_vars.items(),
                  key=lambda x: len(x[1]),
                  reverse=True)
    }


def collapse_path_to_root_vars(path: str) -> str:
    """Replace the project root the path starts with by its variable.

    For example 'C:/root/project/file' becomes
        '$AYON_PROJECT_ROOT_WORK/project/file'.
    """
    match_path = path.replace("\\", "/")
    for key, value in get_collapsible_vars().items():
        if match_path.startswith(value):
            # Replace start of string with the key
            return f"${key}" + path[len(value):]
    return path


def replace_with_frame_token(filepath: str) -> str:
    """Replace with frame token

    Replace the frame number within a filepath with
    $F token followed by the correct frame padding.

    Args:
        filepath (str): file path to convert.
    """

    folder, filename = os.path.split(filepath)

    # Assume the frame number is always the last digit
    pattern = re.compile(r"""
        (.*)                 # All before last frame separator (greedy)
        ([._])               # Literal dot / underscore before frame number
        (\d+)                # the frame number
        (\.[^.]+(?:\..+)*)$  # extension (one or more dot segments)
    """, re.VERBOSE)
    match = pattern.match(filename)
    head, sep, frame, tail = match.groups()
    padding = len(frame)

    filename = f"{head}{sep}$F{padding}{tail}"
    return os.path.join(folder, filename)


class HoudiniLoader(load.LoaderPlugin):
    """Base class for Houdini loaders of the legacy load API.

    Load plugins of this add-on use 'HoudiniLoadPlugin'.
    """

    hosts = ["houdini"]
    settings_category = SETTINGS_CATEGORY
    use_ayon_entity_uri = False
    collapse_paths_to_root_vars = False

    @classmethod
    def apply_settings(cls, project_settings):
        # Prepare collapsible variable mapping using entries in `os.environ`
        # that are set to the project root paths
        cls.collapse_paths_to_root_vars: bool = (
            project_settings["houdini"]["load"]
            .get("collapse_path_to_project_root_vars", False)
        )

        super().apply_settings(project_settings)

    @classmethod
    def _get_collapsible_vars(cls) -> Dict[str, str]:
        return get_collapsible_vars()

    @classmethod
    def filepath_from_context(cls, context):
        if cls.use_ayon_entity_uri:
            return get_ayon_entity_uri_from_representation_context(context)

        path = super().filepath_from_context(context)

        # Remap project roots to the collapsible path variables
        if cls.collapse_paths_to_root_vars:
            path = collapse_path_to_root_vars(path)

        return path

    @staticmethod
    def replace_with_frame_token(filepath):
        return replace_with_frame_token(filepath)

    def format_path(self, context):
        """Format file path correctly for single file or file sequence.

        Args:
            context (dict): representation context to be loaded.

        Returns:
             str: Formatted path to be used by the input node.

        """
        path = self.filepath_from_context(context)
        # The path is either a single file or sequence in a folder.
        is_sequence = bool(context["representation"]["context"].get("frame"))
        if is_sequence:
            path = self.replace_with_frame_token(path)

        path = os.path.normpath(path)
        path = path.replace("\\", "/")
        return path


class HoudiniLoadPlugin(LoadPlugin):
    """Base class for Houdini load plugins.

    A container is a node with the container parameters, its path is the
        scene identifier of the container. The scene's containers are
        listed once for all plugins, see 'collect_containers'. Each
        operation is one undo group, see 'operation_scope'.

    Attributes:
        placeholder_category (str | None): Name of the node type category to
            create the load placeholder of the workfile template builder in.
            A 'null' in /out is used when not set.
        placeholder_network (str | None): Network for the load placeholder
            when no network editor shows a network of that category.

    """
    skip_discovery = True
    settings_category = SETTINGS_CATEGORY
    icon = {"type": "awesome-font", "name": "fa.code-fork", "color": "orange"}

    use_ayon_entity_uri = False
    collapse_paths_to_root_vars = False

    placeholder_category: Optional[str] = None
    placeholder_network: Optional[str] = None

    def collect_containers(self) -> list[ContainerItem]:
        data = self.load_context.collection_shared_data
        records_by_loader = data.get("houdini_containers")
        if records_by_loader is None:
            records_by_loader = collections.defaultdict(list)
            for record in pipeline.ls():
                records_by_loader[record.get("loader")].append(record)
            data["houdini_containers"] = records_by_loader
        return [
            self.container_from_record(record)
            for record in records_by_loader.get(self.identifier, [])
        ]

    @contextlib.contextmanager
    def operation_scope(self, operation: str):
        with hou.undos.group(f"AYON {operation}"):
            yield

    def container_from_record(self, record: dict[str, Any]) -> ContainerItem:
        """Container of a node, as 'pipeline.parse_container' reads it.

        The record is kept as 'host_record' for inventory actions.
        """
        return ContainerItem(
            load_plugin_identifier=self.identifier,
            scene_identifier=record["objectName"],
            project_name=(
                record.get("project_name")
                or self.load_context.get_project_name()
            ),
            representation_id=record["representation"],
            label=record["name"],
            namespace=record["namespace"],
            transient_data={"host_record": record},
        )

    def apply_settings(self, project_settings: dict[str, Any]) -> None:
        self.collapse_paths_to_root_vars = (
            project_settings["houdini"]["load"]
            .get("collapse_path_to_project_root_vars", False)
        )
        super().apply_settings(project_settings)

    def filepath_from_context(self, context: RepresentationContext) -> str:
        if self.use_ayon_entity_uri:
            return get_ayon_entity_uri_from_representation_context(
                context.to_legacy_dict()
            )

        path = super().filepath_from_context(context)
        if self.collapse_paths_to_root_vars:
            path = collapse_path_to_root_vars(path)
        return path

    def format_path(self, context: RepresentationContext) -> str:
        """File path with forward slashes and '$F' for frame sequences."""
        path = self.filepath_from_context(context)
        if context.representation_entity["context"].get("frame"):
            path = replace_with_frame_token(path)
        return os.path.normpath(path).replace("\\", "/")

    def get_node_name(self, item: LoadItem) -> tuple[str, str]:
        """Namespace and node name for a representation to load.

        The namespace is the folder name, or the 'namespace' option when
            set by code, e.g. by a layout naming its elements. The option is
            not one of 'get_options', it isn't offered to artists.

        Returns:
            tuple[str, str]: Namespace and node name.

        """
        namespace = (
            item.options.get("namespace")
            or item.context.folder_entity["name"]
        )
        return namespace, f"{namespace}_{item.context.product_name}"

    def containerise(
        self,
        item: LoadItem,
        name: str,
        namespace: str,
        nodes: list[hou.OpNode],
    ) -> ContainerItem:
        """Move 'nodes[0]' into AYON_CONTAINERS as container of the plugin.

        Returns:
            ContainerItem: Container of the moved node.

        """
        node = pipeline.containerise(
            name,
            namespace,
            nodes,
            item.context.to_legacy_dict(),
            self.identifier,
            suffix="",
        )
        return self._get_container_item(
            node, item, self._get_container_data(item.context, name, namespace)
        )

    def imprint_container(
        self,
        node: hou.OpNode,
        item: LoadItem,
        name: str,
        namespace: str,
        folder: str = "Extra",
    ) -> ContainerItem:
        """Make a node a container of the plugin where it is.

        Returns:
            ContainerItem: Container of the node.

        """
        data = self._get_container_data(item.context, name, namespace)
        imprint(node, data, folder=folder)
        return self._get_container_item(node, item, data)

    def get_hda_container_item(
        self, node: hou.OpNode, item: LoadItem
    ) -> ContainerItem:
        """Container of an AYON loader HDA, e.g. 'ayon::generic_loader'.

        The HDA has the container parameters. Its representation id is an
            expression resolved on the server, the context the node was set
            to is used instead.

        Returns:
            ContainerItem: Container of the node.

        """
        return self._get_container_item(
            node,
            item,
            self._get_container_data(item.context, node.name(), node.path()),
        )

    def get_container_node(self, container: ContainerItem) -> hou.OpNode:
        node = hou.node(container.scene_identifier)
        if node is None:
            raise LoadError(
                f"Container node '{container.scene_identifier}' not found"
            )
        return node

    def set_container_representation(
        self, node: hou.OpNode, context: RepresentationContext
    ) -> None:
        """Store the representation a container was updated to."""
        node.setParms({"representation": context.representation_id})
        imprint(node, {"project_name": context.project_name}, update=True)

    def _remove_container(self, container: ContainerItem) -> None:
        self.get_container_node(container).destroy()

    def create_load_placeholder_node(
        self, node_name: str, placeholder_data: dict[str, Any]
    ) -> Optional[hou.OpNode]:
        """Placeholder node of the workfile template builder.

        A 'null' in the network the plugin loads into, so the loaded node
            can take its place and connections.

        Returns:
            Optional[hou.OpNode]: Placeholder node, None when the plugin
                has no 'placeholder_category'.

        """
        if self.placeholder_category is None:
            return None
        category = hou.nodeTypeCategories()[self.placeholder_category]
        network = find_active_network(
            category=category, default=self.placeholder_network
        )
        if network is None and category == hou.sopNodeTypeCategory():
            network = hou.node("/obj").createNode("geo", "geo1")
        node = network.createNode("null", node_name=node_name)
        node.moveToGoodPosition()
        return node

    def _get_container_data(
        self, context: RepresentationContext, name: str, namespace: str
    ) -> dict[str, Any]:
        return {
            "schema": "ayon:container-3.0",
            "id": AYON_CONTAINER_ID,
            "name": name,
            "namespace": namespace,
            "loader": self.identifier,
            "representation": context.representation_id,
            "project_name": context.project_name,
        }

    def _get_container_item(
        self, node: hou.OpNode, item: LoadItem, data: dict[str, Any]
    ) -> ContainerItem:
        """Container of a node with the container data.

        The same container 'collect_containers' lists, without reading the
            parameters back. When the load replaces a container in a
            switch, the node takes its place, see '_take_over'.
        """
        if item.replaces is not None:
            self._take_over(node, item.replaces)
        record = dict(data)
        record["objectName"] = node.path()
        record["node"] = node
        return self.container_from_record(record)


    def _take_over(self, node: hou.OpNode, replaces: ContainerItem) -> None:
        """Put the node where the node of the replaced container is.

        The node gets the position and the connections of the old node when
            both are in the same network, e.g. a USD layer replacing a USD
            reference in a LOP network. The old node is removed after the
            load.
        """
        old_node = hou.node(replaces.scene_identifier)
        if old_node is None or old_node.parent() != node.parent():
            return

        node.setPosition(old_node.position())
        max_inputs = node.type().maxNumInputs()
        for connection in old_node.inputConnections():
            if connection.inputIndex() < max_inputs:
                node.setInput(
                    connection.inputIndex(),
                    connection.inputNode(),
                    connection.outputIndex(),
                )
        max_outputs = node.type().maxNumOutputs()
        for connection in old_node.outputConnections():
            if connection.outputIndex() < max_outputs:
                connection.outputNode().setInput(
                    connection.inputIndex(), node, connection.outputIndex()
                )


class HoudiniInstancePlugin(pyblish.api.InstancePlugin):
    """Base class for Houdini instance publish plugins."""

    hosts = ["houdini"]
    settings_category = SETTINGS_CATEGORY


class HoudiniContextPlugin(pyblish.api.ContextPlugin):
    """Base class for Houdini context publish plugins."""

    hosts = ["houdini"]
    settings_category = SETTINGS_CATEGORY


class HoudiniExtractorPlugin(publish.Extractor):
    """Base class for Houdini extract plugins.

    Note:
        The `HoudiniExtractorPlugin` is a subclass of `publish.Extractor`,
            which in turn is a subclass of `pyblish.api.InstancePlugin`.
        Should there be a requirement to create an extractor that operates
            as a context plugin, it would be beneficial to incorporate
            the functionalities present in `publish.Extractor`.
    """

    hosts = ["houdini"]
    settings_category = SETTINGS_CATEGORY

    def render_rop(self, instance: pyblish.api.Instance):
        """Render the ROP node of the instance.

        If `instance.data["frames_to_fix"]` is set and is not empty it will
        be interpreted as a set of frames that will be rendered instead of the
        full rop nodes frame range.

        Only `instance.data["instance_node"]` is required.
        """
        # Log the start of the render
        rop_node = hou.node(instance.data["instance_node"])
        self.log.debug(f"Rendering {rop_node.path()}")

        frames_to_fix_str = instance.data.get("frames_to_fix", "")
        if not frames_to_fix_str:
            render_rop(rop_node)
            return

        frames_to_fix = clique.parse(frames_to_fix_str, "{ranges}")

        # Render only frames to fix
        for frame_range in frames_to_fix.separate():
            frame_range = list(frame_range)
            first_frame = int(frame_range[0])
            last_frame = int(frame_range[-1])
            self.log.debug(
                f"Rendering frames to fix [{first_frame}, {last_frame}]"
            )
            # for step to be 1 since clique doesn't support steps.
            frame_range = (first_frame, last_frame, 1)
            render_rop(rop_node, frame_range=frame_range)
