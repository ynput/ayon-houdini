# -*- coding: utf-8 -*-
from __future__ import annotations

import hou
from ayon_core.pipeline.load import (
    ContainerItem,
    LoadError,
    LoadItem,
    RepresentationContext,
)

from ayon_houdini.api import plugin


class BgeoLoader(plugin.HoudiniLoadPlugin):
    """Load bgeo files to Houdini."""

    label = "Load bgeo"
    product_base_types = {"*"}
    representations = {"*"}
    extensions = {
        "bgeo", "bgeosc", "bgeogz",
        "bgeo.sc", "bgeo.gz", "bgeo.lzma", "bgeo.bz2"}
    order = -10

    placeholder_category = "Sop"
    placeholder_network = "/obj/geo1"

    def _load_representation(self, item: LoadItem) -> list[ContainerItem]:
        context = item.context
        namespace, node_name = self.get_node_name(item)

        # Create a new geo node
        container = hou.node("/obj").createNode("geo", node_name=node_name)

        # Remove the file node, it only loads static meshes
        # Houdini 17 has removed the file node from the geo node
        file_node = container.node("file1")
        if file_node:
            file_node.destroy()

        # Explicitly create a file node
        file_node = container.createNode("file", node_name=node_name)
        file_node.setParms(
            {"file": self.format_path(context)})

        # Set display on last node
        file_node.setDisplayFlag(True)

        return [self.containerise(
            item, node_name, namespace, [container, file_node]
        )]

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

        file_node.setParms({"file": self.format_path(context)})
        self.set_container_representation(node, context)
