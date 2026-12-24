from __future__ import annotations

import hou
from ayon_core.pipeline.load import (
    ContainerItem,
    LoadItem,
    RepresentationContext,
)

from ayon_houdini.api import hda_utils, plugin
from ayon_houdini.api.lib import find_active_network


class LOPLoadAssetLoader(plugin.HoudiniLoadPlugin):
    """Load reference/payload into Solaris using AYON `lop_import` LOP"""

    product_base_types = {"*"}
    label = "Load Asset (LOPs)"
    representations = {"*"}
    extensions = {"usd", "usda", "usdc", "usdlc", "usdnc", "abc"}
    order = -10

    placeholder_category = "Lop"
    placeholder_network = "/stage"

    def _load_representation(self, item: LoadItem) -> list[ContainerItem]:
        context = item.context
        _, node_name = self.get_node_name(item)

        # Create node
        network = find_active_network(
            category=hou.lopNodeTypeCategory(),
            default="/stage"
        )
        node = network.createNode("ayon::lop_import", node_name=node_name)
        node.moveToGoodPosition()

        hda_utils.set_node_representation_from_context(
            node, context.to_legacy_dict()
        )
        return [self.get_hda_container_item(node, item)]

    def _update_container(
        self, container: ContainerItem, context: RepresentationContext
    ) -> None:
        node = self.get_container_node(container)
        hda_utils.set_node_representation_from_context(
            node, context.to_legacy_dict()
        )
