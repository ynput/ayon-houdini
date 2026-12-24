from __future__ import annotations

import hou
from ayon_core.pipeline.load import (
    ContainerItem,
    LoadError,
    LoadItem,
    RepresentationContext,
)

from ayon_houdini.api import plugin


class RedshiftProxyLoader(plugin.HoudiniLoadPlugin):
    """Load Redshift Proxy"""

    product_base_types = {"redshiftproxy"}
    label = "Load Redshift Proxy"
    representations = {"*"}
    extensions = {"rs"}
    order = -10

    placeholder_category = "Object"
    placeholder_network = "/obj"

    def _load_representation(self, item: LoadItem) -> list[ContainerItem]:
        context = item.context
        namespace, node_name = self.get_node_name(item)

        # Create a new geo node
        container = hou.node("/obj").createNode("geo", node_name=node_name)

        # Check whether the Redshift parameters exist - if not, then likely
        # redshift is not set up or initialized correctly
        if not container.parm("RS_objprop_proxy_enable"):
            container.destroy()
            raise LoadError("Unable to initialize geo node with Redshift "
                            "attributes. Make sure you have the Redshift "
                            "plug-in set up correctly for Houdini.")

        # Enable by default
        container.setParms({
            "RS_objprop_proxy_enable": True,
            "RS_objprop_proxy_file": self.format_path(context)
        })

        # Remove the file node, it only loads static meshes
        # Houdini 17 has removed the file node from the geo node
        file_node = container.node("file1")
        if file_node:
            file_node.destroy()

        # Add this stub node inside so it previews ok
        proxy_sop = container.createNode("redshift_proxySOP",
                                         node_name=node_name)
        proxy_sop.setDisplayFlag(True)

        return [self.containerise(
            item, node_name, namespace, [container, proxy_sop]
        )]

    def _update_container(
        self, container: ContainerItem, context: RepresentationContext
    ) -> None:
        node = self.get_container_node(container)
        node.setParms({
            "RS_objprop_proxy_file": self.format_path(context)
        })
        self.set_container_representation(node, context)
