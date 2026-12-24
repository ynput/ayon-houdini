from __future__ import annotations

import hou
from ayon_core.pipeline.load import (
    ContainerItem,
    LoadItem,
    RepresentationContext,
)

from ayon_houdini.api import plugin


class AssLoader(plugin.HoudiniLoadPlugin):
    """Load .ass with Arnold Procedural"""

    product_base_types = {"ass"}
    label = "Load Arnold Procedural"
    representations = {"*"}
    extensions = {"ass"}
    order = -10

    placeholder_category = "Sop"
    placeholder_network = "/obj"

    def _load_representation(self, item: LoadItem) -> list[ContainerItem]:
        context = item.context
        namespace, node_name = self.get_node_name(item)

        # Create a new geo node
        procedural = hou.node("/obj").createNode(
            "arnold::procedural", node_name=node_name
        )
        procedural.setParms({"ar_filename": self.format_path(context)})

        return [self.containerise(
            item, node_name, namespace, [procedural]
        )]

    def _update_container(
        self, container: ContainerItem, context: RepresentationContext
    ) -> None:
        procedural = self.get_container_node(container)
        procedural.setParms({"ar_filename": self.format_path(context)})
        self.set_container_representation(procedural, context)
