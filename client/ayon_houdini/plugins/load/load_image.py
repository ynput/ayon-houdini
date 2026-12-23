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
)


def get_image_ayon_container():
    """The COP2 files must be in a COP2 network.

    So we maintain a single entry point within AYON_CONTAINERS,
    just for ease of use.

    """
    root_container = pipeline.get_or_create_ayon_container()
    image_container = root_container.node("IMAGES")
    if not image_container:
        image_container = root_container.createNode(
            "cop2net", node_name="IMAGES"
        )
        image_container.moveToGoodPosition()

    return image_container


class ImageLoader(plugin.HoudiniLoadPlugin):
    """Load images into COP2"""

    product_base_types = {
        "imagesequence",
        "review",
        "render",
        "plate",
        "image",
        "online",
    }
    label = "Load Image (COP2)"
    representations = {"*"}
    order = -9

    placeholder_category = "Cop2"
    placeholder_network = "/img/copnet1"

    def _load_representation(self, item: LoadItem) -> list[ContainerItem]:
        context = item.context
        # Get the root node
        parent = get_image_ayon_container()

        namespace, node_name = self.get_node_name(item)

        node = parent.createNode("file", node_name=node_name)
        node.moveToGoodPosition()

        parms = {"filename1": self.format_path(context)}
        parms.update(
            self.get_colorspace_parms(context.representation_entity)
        )

        node.setParms(parms)

        # todo: add folder="AYON"
        return [self.imprint_container(node, item, node_name, namespace)]

    def _update_container(
        self, container: ContainerItem, context: RepresentationContext
    ) -> None:
        node = self.get_container_node(container)

        # Update the file path
        parms = {"filename1": self.format_path(context)}
        parms.update(
            self.get_colorspace_parms(context.representation_entity)
        )
        node.setParms(parms)
        self.set_container_representation(node, context)

    def _remove_container(self, container: ContainerItem) -> None:
        node = self.get_container_node(container)

        # Let's clean up the IMAGES COP2 network
        # if it ends up being empty and we deleted
        # the last file node. Store the parent
        # before we delete the node.
        parent = node.parent()

        node.destroy()

        if not parent.children():
            parent.destroy()

    def get_colorspace_parms(self, representation: dict) -> dict:
        """Return the color space parameters.

        Returns the values for the colorspace parameters on the node if there
        is colorspace data on the representation.

        Arguments:
            representation (dict): The representation entity.

        Returns:
            dict: Parm to value mapping if colorspace data is defined.

        """
        # Using OCIO colorspace on COP2 File node is only supported in Hou 20+
        major, _, _ = hou.applicationVersion()
        if major < 20:
            return {}

        data = representation.get("data", {}).get("colorspaceData", {})
        if not data:
            return {}

        colorspace = data["colorspace"]
        if colorspace:
            return {
                "colorspace": 3,  # Use OpenColorIO
                "ocio_space": colorspace
            }

        return {}
