from __future__ import annotations
import json
import collections
from typing import Any, Optional, List

import ayon_api

from ayon_houdini.api import plugin, pipeline

from ayon_core.pipeline.load import (
    ContainerItem,
    LoadError,
    LoadItem,
    RepresentationContext,
    get_representation_contexts,
)

import hou

MEMBER_ATTR_NAME = "AYON_layout_members"

# The Extract Layout logic in Maya was built to export transformation matrices
# that match the matrices in Unreal. We will need to convert that back to
# match Houdini's coordinate system and conventions.
def unreal_matrix_to_houdini(unreal_matrix: list[list[float]]) -> hou.Matrix4:
    """
    Convert an Unreal Engine 4x4 matrix to a Houdini hou.Matrix4.

    Args:
        unreal_matrix: list[list[float]] - A 4x4 matrix represented as
            a list of 4 lists, each containing 4 floats.

    Returns:
        hou.Matrix4 in Houdini's right-handed, Y-up coordinate system.
    """

    def _remap(v):
        return hou.Vector3(v[0], v[2], v[1])

    houdini_matrix = hou.Matrix4(unreal_matrix)
    trs = houdini_matrix.explode()
    trs["translate"] = _remap(trs["translate"])
    trs["rotate"] = _remap(trs["rotate"])
    trs["scale"] = _remap(trs["scale"])
    return hou.hmath.buildTransform(trs)


class LayoutLoader(plugin.HoudiniLoadPlugin):
    """Layout Loader (json)

    Elements are loaded with the load plugins of the load context, one
        batch per load plugin. Each element is named after its instance
        name with the 'namespace' option.
    """

    product_base_types = {"layout"}
    representations = {"json"}

    label = "Load Layout"
    order = -10

    # For JSON elements where we don't know what representation
    # to use, prefer to load the representation in this order.
    repre_order_by_name: dict[str, int] = {
        key: i for i, key in enumerate([
            "fbx", "abc", "usd", "vdb", "bgeo"
        ])
    }
    # Settings
    remove_layout_container_members = False

    def _get_repre_contexts_by_version_id(
        self,
        data: list[dict[str, Any]],
        context: RepresentationContext,
    ) -> dict[str, list[RepresentationContext]]:
        """Fetch all representation contexts for all version ids in data
        at once - as optimal query."""
        version_ids = {
            element.get("version")
            for element in data
        }
        version_ids.discard(None)
        if not version_ids:
            return {}

        output = collections.defaultdict(list)
        project_name: str = context.project_name
        repre_entities = ayon_api.get_representations(
            project_name,
            version_ids=version_ids
        )
        repre_contexts = get_representation_contexts(
            project_name,
            repre_entities
        )
        for repre_context in repre_contexts.values():
            version_id = repre_context["version"]["id"]
            output[version_id].append(
                RepresentationContext.from_legacy_dict(repre_context)
            )
        return dict(output)

    def _get_loader_name(self, element: dict[str, Any]) -> Optional[str]:
        """Return the name of the loader plugin to use for the given element
        data.

        Args:
            element (dict[str, Any]): element data from layout json

        Raises:
            LoadError: If the product type or extension is not supported.

        Returns:
            Optional[str]: The name of the loader plugin, or None if not found.
        """

        # Find exact loader if layout was generated from same host
        # hosts: list[str] = element.get("host", [])
        # element_loader: str = element.get("loader")
        # same_host = ...implement same host check...
        # if same_host and element_loader:
        #     # TODO: Check if it exists
        #     return element_loader

        # Otherwise use a dedicated loader based on product type and extension
        product_base_type: str = (
            element.get("product_base_type")
            # Backwards compatibility
            or element.get("product_type")
            or element.get("family")
        )
        extension = element.get("extension", "")

        if product_base_type in {
            "model", "animation", "pointcache", "gpuCache"
        }:
            if extension == "abc":
                return "AbcLoader"
            elif extension == "fbx":
                return "FbxLoader"
            else:
                raise LoadError(
                    f"Unsupported extension '{extension}' "
                    f"for product type '{product_base_type}'"
                )
        elif product_base_type == "vdbcache":
            return "VdbLoader"

        return None

    def _load_elements(
        self,
        elements: list[dict[str, Any]],
        repre_contexts_by_version_id: dict[str, list[RepresentationContext]],
    ) -> list[hou.OpNode]:
        """Load elements from a layout JSON file.

        Each element specifies a version of which a representation
            compatible with the element's load plugin is loaded. Elements
            are loaded in one batch per load plugin.

        Returns:
            list[hou.OpNode]: Container nodes of the loaded elements.

        """
        items_by_identifier = collections.defaultdict(list)
        for element in elements:
            found = self._get_element_load_item(
                element, repre_contexts_by_version_id
            )
            if found is not None:
                identifier, item = found
                items_by_identifier[identifier].append((element, item))

        containers: list[hou.OpNode] = []
        for identifier, element_items in items_by_identifier.items():
            result = self.load_context.load_representations(
                identifier, [item for _, item in element_items]
            )
            for (element, _), item_result in zip(
                element_items, result.items
            ):
                if not item_result.success:
                    self.log.error(
                        f"Failed to load element {element}:"
                        f" {item_result.error}"
                    )
                    continue
                element_containers = [
                    hou.node(container.scene_identifier)
                    for container in item_result.containers
                ]
                # Legacy loaders return their container node
                if isinstance(item_result.legacy_result, hou.Node):
                    element_containers.append(item_result.legacy_result)
                self.log.info(
                    f"Loaded element with loader '{identifier}':"
                    f" {element_containers}"
                )

                # Move the container root node
                for container in element_containers:
                    self.set_transformation(container, element)
                containers.extend(element_containers)
        return containers

    def _get_element_load_item(
        self,
        element: dict[str, Any],
        repre_contexts_by_version_id: dict[str, list[RepresentationContext]],
    ) -> Optional[tuple[str, LoadItem]]:
        """Load plugin identifier and representation to load an element.

        Returns:
            Optional[tuple[str, LoadItem]]: Load plugin identifier and item,
                or None when the element can't be loaded.

        """
        version_id = element.get("version")
        if not version_id:
            self.log.warning(
                f"No version id found in element: {element}")
            return None

        repre_contexts = repre_contexts_by_version_id.get(version_id, [])
        if not repre_contexts:
            self.log.error(
                "No representations found for version id:"
                f" {version_id}")
            return None

        def _sort_by_preferred_order(
            _repre_context: RepresentationContext
        ) -> int:
            return self.repre_order_by_name.get(
                _repre_context.representation_name,
                len(self.repre_order_by_name) + 1
            )

        repre_contexts.sort(key=_sort_by_preferred_order)

        loader_name = self._get_loader_name(element)
        # Find load plugin
        load_plugin = self.load_context.get_plugin(loader_name or "")
        if load_plugin is None:
            self.log.error(
                f"No valid loader '{loader_name}' found for: {element}"
            )
            return None

        # Find a matching representation for the loader among
        # the ordered representations of the version
        # TODO: We should actually figure out from the published data what
        #   representation is actually preferred instead of guessing
        #   a first entry that is compatible with the loader
        supported_repre_context: Optional[RepresentationContext] = None
        for repre_context in repre_contexts:
            if load_plugin.is_representation_compatible(repre_context):
                supported_repre_context = repre_context

        if not supported_repre_context:
            self.log.error(
                f"Loader '{loader_name}' does not support"
                " representations: "
                f"{[c.representation_name for c in repre_contexts]}"
            )
            return None

        instance_name: str = element['instance_name']
        return loader_name, LoadItem(
            supported_repre_context, options={"namespace": instance_name}
        )

    def set_transformation(
            self, container: hou.Node, element: dict[str, Any]) -> None:
        """Set the transformation of the container root node based on the
        element data.

        Args:
            container (hou.Node): container node name.
            element (dict[str, Any]): element data from layout json
        """
        hou_transform_matrix = element["transform_matrix"]
        self._set_transformation_by_matrix(container,
                                           hou_transform_matrix)

    def _set_transformation_by_matrix(
            self, node: hou.Node, matrix: list[float]) -> None:
        """Set the transformation of a node based on a 4x4
        transformation matrix.

        Args:
            node (hou.Node): node name.
            matrix (list): 4x4 transformation matrix as a flat
                list of 16 floats.
        """
        hou_matrix = unreal_matrix_to_houdini(matrix)
        node.setParmTransform(hou_matrix)

    def _read_layout(
        self, context: RepresentationContext
    ) -> list[dict[str, Any]]:
        path = self.filepath_from_context(context)
        self.log.info(f">>> loading json [ {path} ]")
        with open(path, "r") as fp:
            return json.load(fp)

    def load(self, item: LoadItem) -> list[ContainerItem]:
        context = item.context
        namespace, node_name = self.get_node_name(item)

        obj = hou.node("/obj")
        subset_node = obj.createNode("subnet", node_name=node_name)
        subset_node.moveToGoodPosition()

        data = self._read_layout(context)

        # get the list of representations by using version id
        repre_contexts_by_version_id = self._get_repre_contexts_by_version_id(
            data, context
        )
        container_members = self._load_elements(
            data, repre_contexts_by_version_id
        )

        container = self.containerise(
            context, node_name, namespace, [subset_node]
        )
        self._set_members(
            self.get_container_node(container), container_members
        )
        return [container]

    def update(
        self, container: ContainerItem, context: RepresentationContext
    ) -> None:
        data = self._read_layout(context)

        container_node = self.get_container_node(container)
        member_containers = self._get_members(container_node)
        new_elements = []
        for element in data:
            # Find a matching container node among the members
            # TODO: Make this lookup more reliable than just
            #  checking the container node name.
            instance_name: str = element.get("instance_name")
            update_containers: list[hou.Node] = [
                node for node in member_containers
                if instance_name in node.name()
            ]
            # Update existing elements
            for update_container in update_containers:
                self.set_transformation(update_container, element)
            if not update_containers:
                new_elements.append(element)

        # Load new elements and add them to container
        updated_containers: list[hou.Node] = []
        if new_elements:
            repre_contexts_by_version_id = (
                self._get_repre_contexts_by_version_id(new_elements, context)
            )
            updated_containers = self._load_elements(
                new_elements, repre_contexts_by_version_id
            )

        self._set_members(container_node, updated_containers)
        self.set_container_representation(container_node, context)

    def remove(self, container: ContainerItem) -> None:
        node = self.get_container_node(container)
        if self.remove_layout_container_members:
            # Remove the loaded elements through their own load plugins
            elements = []
            for member in self._get_members(node):
                record = pipeline.parse_container(member)
                record.pop("node", None)
                element = self.load_context.container_from_host_record(
                    record
                )
                if element is None:
                    member.destroy()
                else:
                    elements.append(element)

            result = self.load_context.remove_containers(elements)
            for item_result in result.errors:
                self.log.warning(
                    f"Failed to remove {item_result.item.scene_identifier}:"
                    f" {item_result.error}"
                )
        node.destroy()

    def _get_members(self, node: hou.OpNode) -> List[hou.OpNode]:
        """Get the member nodes of the layout container.

        Args:
            node (hou.OpNode): The node representing the layout container.

        Returns:
            List[hou.OpNode]: The list of member nodes of the layout container.
        """
        return node.parm(MEMBER_ATTR_NAME).evalAsNodes()

    def _set_members(
            self, node: hou.OpNode, members: List[hou.OpNode]) -> None:
        """Set the member nodes of the layout container.

        Args:
            node (hou.OpNode): The node representing the layout container.
            members (List[hou.OpNode]): The list of member nodes to set.
        """
        # Add/set a parm of type node operator list
        parm = node.parm(MEMBER_ATTR_NAME)
        if not parm:
            # Add parm
            parm_template = hou.StringParmTemplate(
                name=MEMBER_ATTR_NAME ,
                label="Layout Members",
                num_components=1,
                string_type=hou.stringParmType.NodeReferenceList,
                # only OBJ nodes
                # tags={"opfilter": "!!OBJ!!", "oprelative": "."}
            )
            parm_template_group = node.parmTemplateGroup()
            parm_template_group.append(parm_template)
            node.setParmTemplateGroup(parm_template_group)
            parm = node.parm(MEMBER_ATTR_NAME)

        # Set value
        nodes_str = " ".join(node.path() for node in members)
        parm.set(nodes_str)
