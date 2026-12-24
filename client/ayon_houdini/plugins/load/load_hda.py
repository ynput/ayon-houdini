# -*- coding: utf-8 -*-
from __future__ import annotations

import os

import hou
from ayon_core.pipeline.load import (
    ContainerItem,
    LoadError,
    LoadItem,
    RepresentationContext,
    get_representation_path_from_context,
)

from ayon_houdini.api import (
    pipeline,
    plugin
)


class HdaLoader(plugin.HoudiniLoadPlugin):
    """Load Houdini Digital Asset file."""

    product_base_types = {"hda"}
    label = "Load Hda"
    representations = {"*"}
    extensions = {"hda"}
    order = -10

    def _load_representation(self, item: LoadItem) -> list[ContainerItem]:
        context = item.context

        # Format file name, Houdini only wants forward slashes
        file_path = self.filepath_from_context(context)
        file_path = os.path.normpath(file_path)
        file_path = file_path.replace("\\", "/")

        namespace, node_name = self.get_node_name(item)

        hou.hda.installFile(file_path)

        hda_defs = hou.hda.definitionsInFile(file_path)
        if not hda_defs:
            raise LoadError(f"No HDA definitions found in file: {file_path}")

        parent_node = self._create_dedicated_parent_node(hda_defs[-1])

        # Get the type name from the HDA definition.
        type_name = hda_defs[-1].nodeTypeName()
        hda_node = parent_node.createNode(type_name, node_name)
        hda_node.moveToGoodPosition()

        return [self.imprint_container(
            hda_node, item, node_name, namespace
        )]

    def _update_container(
        self, container: ContainerItem, context: RepresentationContext
    ) -> None:
        hda_node = self.get_container_node(container)
        file_path = get_representation_path_from_context(
            context.to_legacy_dict()
        )
        file_path = file_path.replace("\\", "/")
        type_name = hda_node.type().name()
        if not any(
            definition.nodeTypeName() == type_name
            for definition in hou.hda.definitionsInFile(file_path)
        ):
            raise LoadError(
                f"'{context.product_name}' does not define node type"
                f" '{type_name}', load it as a new node instead"
            )
        hou.hda.installFile(file_path)
        defs = hda_node.type().allInstalledDefinitions()
        def_paths = [d.libraryFilePath() for d in defs]
        new = def_paths.index(file_path)
        defs[new].setIsPreferred(True)
        self.set_container_representation(hda_node, context)

        # Move the Extra parameter folder to the back.
        parm_group = hda_node.parmTemplateGroup()
        # The name 'Extra' is a hard coded name in AYON.
        parm_folder = parm_group.findFolder("Extra")
        # Remove `Extra` AYON parameters
        parm_group.remove(parm_folder.name())
        # Add `Extra` AYON parameters back
        parm_group.append(parm_folder)
        hda_node.setParmTemplateGroup(parm_group)

    def _remove_container(self, container: ContainerItem) -> None:
        node = self.get_container_node(container)
        parent = node.parent()
        node.destroy()

        if parent.path() == pipeline.AYON_CONTAINERS:
            return

        # Remove parent if empty.
        if not parent.children():
            parent.destroy()

    def _create_dedicated_parent_node(self, hda_def):

        # Get the root node
        parent_node = pipeline.get_or_create_ayon_container()
        node = None
        node_type = None
        if hda_def.nodeTypeCategory() == hou.objNodeTypeCategory():
            return parent_node
        elif hda_def.nodeTypeCategory() == hou.chopNodeTypeCategory():
            node_type, node_name = "chopnet", "MOTION"
        elif hda_def.nodeTypeCategory() == hou.cop2NodeTypeCategory():
            node_type, node_name = "cop2net", "IMAGES"
        elif hda_def.nodeTypeCategory() == hou.dopNodeTypeCategory():
            node_type, node_name = "dopnet", "DOPS"
        elif hda_def.nodeTypeCategory() == hou.ropNodeTypeCategory():
            node_type, node_name = "ropnet", "ROPS"
        elif hda_def.nodeTypeCategory() == hou.lopNodeTypeCategory():
            node_type, node_name = "lopnet", "LOPS"
        elif hda_def.nodeTypeCategory() == hou.sopNodeTypeCategory():
            node_type, node_name = "geo", "SOPS"
        elif hda_def.nodeTypeCategory() == hou.topNodeTypeCategory():
            node_type, node_name = "topnet", "TOPS"
        # TODO: Create a dedicated parent node based on Vop Node vex context.
        elif hda_def.nodeTypeCategory() == hou.vopNodeTypeCategory():
            node_type, node_name = "matnet", "MATSandVOPS"

        node = parent_node.node(node_name)
        if not node:
            node = parent_node.createNode(node_type, node_name)

        node.moveToGoodPosition()
        return node
