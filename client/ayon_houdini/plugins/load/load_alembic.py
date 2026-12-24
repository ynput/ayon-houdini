from __future__ import annotations

import os

import hou
from ayon_core.pipeline.load import (
    ContainerItem,
    LoadError,
    LoadItem,
    RepresentationContext,
)

from ayon_houdini.api import plugin


class AbcLoader(plugin.HoudiniLoadPlugin):
    """Load Alembic"""

    product_base_types = {"model", "animation", "pointcache", "gpuCache"}
    label = "Load Alembic"
    representations = {"*"}
    extensions = {"abc"}
    order = -10

    placeholder_category = "Sop"
    placeholder_network = "/obj/geo1"

    def _load_representation(self, item: LoadItem) -> list[ContainerItem]:
        context = item.context
        file_path = self.filepath_from_context(context)
        namespace, node_name = self.get_node_name(item)

        # Create a new geo node
        container = hou.node("/obj").createNode("geo", node_name=node_name)

        # Remove the file node, it only loads static meshes
        # Houdini 17 has removed the file node from the geo node
        file_node = container.node("file1")
        if file_node:
            file_node.destroy()

        # Create an alembic node (supports animation)
        alembic = container.createNode("alembic", node_name=node_name)
        alembic.setParms({"fileName": file_path})

        # Position nodes nicely
        container.moveToGoodPosition()
        container.layoutChildren()

        return [self.containerise(
            item, node_name, namespace, [container, alembic]
        )]

    def _update_container(
        self, container: ContainerItem, context: RepresentationContext
    ) -> None:
        node = self.get_container_node(container)
        alembic_node = next(
            (n for n in node.children() if n.type().name() == "alembic"),
            None
        )
        if alembic_node is None:
            raise LoadError("Could not find node of type `alembic`")

        file_path = self.filepath_from_context(context)
        alembic_node.setParms({"fileName": file_path})
        self.set_container_representation(node, context)

    def filepath_from_context(self, context: RepresentationContext) -> str:
        file_path = super().filepath_from_context(context)
        # Format file name, Houdini only wants forward slashes
        return os.path.normpath(file_path).replace("\\", "/")
