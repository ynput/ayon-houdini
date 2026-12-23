from __future__ import annotations

import hou
from ayon_core.pipeline.load import (
    ContainerItem,
    LoadItem,
    RepresentationContext,
)

from ayon_houdini.api import (
    pipeline,
    plugin,
    lib
)

COPNET_NAME = "COPNET"


def get_image_ayon_container():
    """The Copernicus node must be in a Copernicus network.

    So we maintain a single entry point within AYON_CONTAINERS,
    just for ease of use.

    """
    root_container = pipeline.get_or_create_ayon_container()
    image_container = root_container.node(COPNET_NAME)
    if not image_container:
        image_container = root_container.createNode(
            "copnet", node_name=COPNET_NAME
        )
        image_container.moveToGoodPosition()

    return image_container


class ImageCopernicusLoader(plugin.HoudiniLoadPlugin):
    """Load images into Copernicus network.

    We prefer to create the node inside the 'active' Copernicus network
    because Copernicus does not seem to have the equivalent of an
    "Object Merge" COP node, so we cannot merge nodes from another Cop network.
    """

    product_base_types = {
        "imagesequence",
        "review",
        "render",
        "plate",
        "image",
        "online",
    }
    label = "Load Image (Copernicus)"
    representations = {"*"}
    order = -10

    placeholder_category = "Cop"
    placeholder_network = "/img/copnet1"

    def apply_settings(self, project_settings):
        # Copernicus was introduced in Houdini 20.5.
        if hou.applicationVersion() < (20, 5, 0):
            self.enabled = False
            return
        super().apply_settings(project_settings)

    def _load_representation(self, item: LoadItem) -> list[ContainerItem]:
        context = item.context
        namespace, node_name = self.get_node_name(item)

        # Create node in the active COP network
        network = lib.find_active_network(
            category=hou.copNodeTypeCategory(),
            default=None
        )
        if network is None:
            # If no active network, use a COP network
            network = get_image_ayon_container()

        node = network.createNode("file", node_name=node_name)
        node.moveToGoodPosition()

        node.setParms({
            "filename": self.format_path(context),
            # Add the default "C" file AOV
            "aovs": 1,
            "aov1": "C",
        })

        return [self.imprint_container(
            node, item, node_name, namespace, folder="AYON"
        )]

    def _update_container(
        self, container: ContainerItem, context: RepresentationContext
    ) -> None:
        node = self.get_container_node(container)
        node.setParms({"filename": self.format_path(context)})
        self.set_container_representation(node, context)

    def _remove_container(self, container: ContainerItem) -> None:
        node = self.get_container_node(container)

        # Let's clean up the IMAGES COP2 network
        # if it ends up being empty and we deleted
        # the last file node. Store the parent
        # before we delete the node.
        parent = node.parent()

        node.destroy()

        if (parent.path() == f"{pipeline.AYON_CONTAINERS}/{COPNET_NAME}"
                and not parent.children()):
            parent.destroy()
