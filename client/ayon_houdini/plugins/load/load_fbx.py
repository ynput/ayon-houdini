# -*- coding: utf-8 -*-
"""Fbx Loader for houdini. """
from __future__ import annotations

import hou
from ayon_core.pipeline.load import (
    ContainerItem,
    LoadError,
    LoadItem,
    RepresentationContext,
)

from ayon_houdini.api import plugin


class FbxLoader(plugin.HoudiniLoadPlugin):
    """Load fbx files. """

    label = "Load FBX"
    order = -10

    product_base_types = {"*"}
    representations = {"*"}
    extensions = {"fbx"}

    placeholder_category = "Object"
    placeholder_network = "/obj"

    def _load_representation(self, item: LoadItem) -> list[ContainerItem]:
        context = item.context
        # get file path from context
        file_path = self.filepath_from_context(context)
        file_path = file_path.replace("\\", "/")

        # get necessary data
        namespace, node_name = self.get_node_name(item)

        # create load tree
        nodes = self.create_load_node_tree(
            file_path, node_name, context.product_name
        )

        # Moves the created nodes to the AYON_CONTAINERS subnetwork
        return [self.containerise(item, node_name, namespace, nodes)]

    def _update_container(
        self, container: ContainerItem, context: RepresentationContext
    ) -> None:
        node = self.get_container_node(container)
        file_node = next(
            (n for n in node.children() if n.type().name() == "file"),
            None
        )
        if file_node is None:
            raise LoadError("Could not find node of type `file`")

        # Update the file path from representation
        file_path = self.filepath_from_context(context)
        file_path = file_path.replace("\\", "/")

        file_node.setParms({"file": file_path})
        self.set_container_representation(node, context)

    def create_load_node_tree(self, file_path, node_name, product_name):
        """Create Load network.

        you can start building your tree at any obj level.
        it'll be much easier to build it in the root obj level.

        Afterwards, your tree will be automatically moved to
        '/obj/AYON_CONTAINERS' subnetwork.
        """
        # Get the root obj level
        obj = hou.node("/obj")

        # Create a new obj geo node
        parent_node = obj.createNode("geo", node_name=node_name)

        # In older houdini,
        # when reating a new obj geo node, a default file node will be
        # automatically created.
        # so, we will delete it if exists.
        file_node = parent_node.node("file1")
        if file_node:
            file_node.destroy()

        # Create a new file node
        file_node = parent_node.createNode("file", node_name=node_name)
        file_node.setParms({"file": file_path})

        # Create attribute delete
        attribdelete_name = "attribdelete_{}".format(product_name)
        attribdelete = parent_node.createNode("attribdelete",
                                              node_name=attribdelete_name)
        attribdelete.setParms({"ptdel": "fbx_*"})
        attribdelete.setInput(0, file_node)

        # Create a Null node
        null_name = "OUT_{}".format(product_name)
        null = parent_node.createNode("null", node_name=null_name)
        null.setInput(0, attribdelete)

        # Ensure display flag is on the file_node input node and not on the OUT
        # node to optimize "debug" displaying in the viewport.
        file_node.setDisplayFlag(True)

        # Set new position for children nodes
        parent_node.layoutChildren()

        # Return all the nodes
        return [parent_node, file_node, attribdelete, null]
