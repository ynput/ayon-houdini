from __future__ import annotations

import hou
from ayon_core.pipeline.load import (
    ContainerItem,
    LoadItem,
    RepresentationContext,
)

from ayon_houdini.api import plugin


class USDReferenceLoader(plugin.HoudiniLoadPlugin):
    """Reference USD file in Solaris"""

    product_base_types = {
        "usd",
        "usdCamera",
    }
    label = "Reference USD"
    representations = {"*"}
    extensions = {"usd", "usda", "usdlc", "usdnc", "abc"}
    order = -8

    use_ayon_entity_uri = False

    placeholder_category = "Lop"
    placeholder_network = "/stage"

    def _load_representation(self, item: LoadItem) -> list[ContainerItem]:
        context = item.context
        # Format file name, Houdini only wants forward slashes
        file_path = self.filepath_from_context(context)
        file_path = file_path.replace("\\", "/")

        namespace, node_name = self.get_node_name(item)

        # Create USD reference
        container = hou.node("/stage").createNode(
            "reference", node_name=node_name
        )
        container.setParms({"filepath1": file_path})
        container.moveToGoodPosition()

        # todo: add folder="AYON"
        return [self.imprint_container(
            container, item, node_name, namespace
        )]

    def _update_container(
        self, container: ContainerItem, context: RepresentationContext
    ) -> None:
        node = self.get_container_node(container)

        # Update the file path
        file_path = self.filepath_from_context(context)
        file_path = file_path.replace("\\", "/")

        node.setParms({"filepath1": file_path})
        self.set_container_representation(node, context)

        # Reload files
        node.parm("reload").pressButton()
