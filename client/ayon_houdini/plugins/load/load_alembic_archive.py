from __future__ import annotations

import os

import hou
from ayon_core.pipeline.load import (
    ContainerItem,
    LoadItem,
    RepresentationContext,
)

from ayon_houdini.api import plugin


class AbcArchiveLoader(plugin.HoudiniLoadPlugin):
    """Load Alembic as full geometry network hierarchy """

    product_base_types = {"model", "animation", "pointcache", "gpuCache"}
    label = "Load Alembic as Archive"
    representations = {"*"}
    extensions = {"abc"}
    order = -5

    placeholder_category = "Object"
    placeholder_network = "/obj"

    def _load_representation(self, item: LoadItem) -> list[ContainerItem]:
        context = item.context
        # Format file name, Houdini only wants forward slashes
        file_path = self.filepath_from_context(context)
        file_path = os.path.normpath(file_path)
        file_path = file_path.replace("\\", "/")

        namespace, node_name = self.get_node_name(item)

        # Create an Alembic archive node
        node = hou.node("/obj").createNode(
            "alembicarchive", node_name=node_name
        )
        node.moveToGoodPosition()

        # TODO: add FPS of project / folder
        node.setParms({"fileName": file_path,
                       "channelRef": True})

        # Apply some magic
        node.parm("buildHierarchy").pressButton()
        node.moveToGoodPosition()

        return [self.containerise(item, node_name, namespace, [node])]

    def _update_container(
        self, container: ContainerItem, context: RepresentationContext
    ) -> None:
        node = self.get_container_node(container)

        # Update the file path
        file_path = self.filepath_from_context(context)
        file_path = file_path.replace("\\", "/")

        node.setParms({"fileName": file_path})
        self.set_container_representation(node, context)

        # Rebuild
        node.parm("buildHierarchy").pressButton()
