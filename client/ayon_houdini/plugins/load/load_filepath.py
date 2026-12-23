from __future__ import annotations

from typing import Any

import hou
from ayon_core.pipeline.load import (
    ContainerItem,
    LoadItem,
    RepresentationContext,
)

from ayon_houdini.api import (
    hda_utils,
    plugin,
)
from ayon_houdini.api.pipeline import get_or_create_ayon_container


class FilePathLoader(plugin.HoudiniLoadPlugin):
    """Load a managed filepath to a null node.

    This is useful if for a particular workflow there is no existing loader
    yet. A Houdini artists can load as the generic filepath loader and then
    reference the relevant Houdini parm to use the exact value. The benefit
    is that this filepath will be managed and can be updated as usual.

    """

    label = "Load filepath to node"
    order = 9
    icon = {"type": "awesome-font", "name": "fa.link", "color": "white"}
    product_base_types = {"*"}
    representations = {"*"}

    def _load_representation(self, item: LoadItem) -> list[ContainerItem]:
        context = item.context
        _, node_name = self.get_node_name(item)

        # Create node
        parent_node = get_or_create_ayon_container()
        node = parent_node.createNode("ayon::generic_loader",
                                      node_name=node_name)
        node.moveToGoodPosition()

        hda_utils.set_node_representation_from_context(
            node, context.to_legacy_dict()
        )
        return [self.get_hda_container_item(node, item)]

    def _update_container(
        self, container: ContainerItem, context: RepresentationContext
    ) -> None:
        # First we handle backwards compatibility where this loader still
        # loaded using a `null` node instead of the `ayon::generic_loader`
        node = self.get_container_node(container)
        if node.type().name() == "null":
            # Update the legacy way
            self.update_legacy(node, context)
            return

        hda_utils.set_node_representation_from_context(
            node, context.to_legacy_dict()
        )

    def update_legacy(
        self, node: hou.OpNode, context: RepresentationContext
    ) -> None:
        # Update the file path
        filepath = hda_utils.get_filepath_from_context(
            context.to_legacy_dict()
        )

        node.setParms({"filepath": filepath})
        self.set_container_representation(node, context)

        # Update the parameter default value (cosmetics)
        parm_template_group = node.parmTemplateGroup()
        parm = parm_template_group.find("filepath")
        parm.setDefaultValue((filepath,))
        parm_template_group.replace(parm_template_group.find("filepath"),
                                    parm)
        node.setParmTemplateGroup(parm_template_group)

    def create_load_placeholder_node(
        self, node_name: str, placeholder_data: dict[str, Any]
    ) -> hou.OpNode:
        """Define how to create a placeholder node for this loader for the
        Workfile Template Builder system."""
        # Create node
        parent_node = get_or_create_ayon_container()
        node = parent_node.createNode("ayon::generic_loader",
                                      node_name=node_name)
        node.moveToGoodPosition()
        return node
