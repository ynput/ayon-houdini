from __future__ import annotations

import hou
from ayon_core.pipeline.load import (
    ContainerItem,
    LoadError,
    LoadItem,
    RepresentationContext,
)

from ayon_houdini.api import plugin


class SopUsdImportLoader(plugin.HoudiniLoadPlugin):
    """Load USD to SOPs via `usdimport`"""

    label = "Load USD to SOPs"
    product_base_types = {"*"}
    representations = {"*"}
    extensions = {"usd", "usda", "usdc", "usdlc", "usdnc"}
    order = -6

    use_ayon_entity_uri = False

    placeholder_category = "Sop"
    placeholder_network = "/obj/geo1"

    def _load_representation(self, item: LoadItem) -> list[ContainerItem]:
        context = item.context
        # Format file name, Houdini only wants forward slashes
        file_path = self.filepath_from_context(context)
        file_path = file_path.replace("\\", "/")

        namespace, node_name = self.get_node_name(item)

        # Create a new geo node
        container = hou.node("/obj").createNode("geo", node_name=node_name)

        # Create a usdimport node
        usdimport = container.createNode("usdimport", node_name=node_name)
        usdimport.setParms({"filepath1": file_path})

        return [self.containerise(
            item, node_name, namespace, [container, usdimport]
        )]

    def _update_container(
        self, container: ContainerItem, context: RepresentationContext
    ) -> None:
        node = self.get_container_node(container)
        usdimport_node = next(
            (n for n in node.children() if n.type().name() == "usdimport"),
            None
        )
        if usdimport_node is None:
            raise LoadError("Could not find node of type `usdimport`")

        # Update the file path
        file_path = self.filepath_from_context(context)
        file_path = file_path.replace("\\", "/")

        usdimport_node.setParms({"filepath1": file_path})
        self.set_container_representation(node, context)
