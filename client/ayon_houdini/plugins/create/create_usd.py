# -*- coding: utf-8 -*-
"""Creator plugin for creating USDs."""
import inspect

from ayon_houdini.api import plugin
from ayon_houdini.api.usd import DEFAULT_PRIM_EXPRESSION
from ayon_core.lib import EnumDef

import hou


class CreateUSD(plugin.HoudiniCreator):
    """Universal Scene Description"""
    identifier = "io.openpype.creators.houdini.usd"
    label = "USD"
    product_type = "usd"
    product_base_type = "usd"
    icon = "cubes"
    enabled = False
    description = "Create USD for generic use"

    # Default render target
    render_target = "local"

    additional_parameters = {}

    def create(self, product_name, instance_data, pre_create_data):

        if (
            pre_create_data.get("use_selection")
            and not self._confirm_selection(hou.selectedNodes())
        ):
            self.log.info("USD creation cancelled by user.")
            return

        instance_data.update({"node_type": "usd"})
        creator_attributes = instance_data.setdefault(
            "creator_attributes", dict())
        creator_attributes["render_target"] = pre_create_data["render_target"]

        instance = super(CreateUSD, self).create(
            product_name,
            instance_data,
            pre_create_data)

        instance_node = hou.node(instance.get("instance_node"))

        parms = {
            "enableoutputprocessor_simplerelativepaths": False,
        }
        parms.update(self.additional_parameters)

        if self.selected_nodes and isinstance(
            self.selected_nodes[0], hou.LopNode
        ):
            parms["loppath"] = self.selected_nodes[0].path()

        instance_node.setParms(parms)

        # Lock any parameters in this list
        to_lock = [
            # Lock some AYON attributes
            "productType",
            "productBaseType",
            "id",
        ]
        self.lock_parameters(instance_node, to_lock)

        return instance

    def _confirm_selection(self, selected_nodes) -> bool:
        """Ask the user whether to continue when selection is not a LOP node.

        Only the first selected node is used as the LOP path, so only that
        one is checked.

        Returns:
            bool: Whether to continue with the creation.

        """
        if not selected_nodes or isinstance(selected_nodes[0], hou.LopNode):
            return True

        node = selected_nodes[0]
        node_type = node.type()
        category = node_type.category().name()
        label = node_type.description() if category == "Lop" else category
        message = (
            f"Selected node '{node.path()}' ({label}) does not output "
            "a USD stage, so it can't be used as the LOP path."
        )
        if not hou.isUIAvailable():
            self.log.warning(f"{message} The LOP path is left empty.")
            return True

        choice = hou.ui.displayMessage(
            message,
            buttons=("Continue", "Cancel"),
            severity=hou.severityType.Warning,
            default_choice=0,
            close_choice=1,
            help="Continue creates the USD instance with an empty LOP path, "
                 "to be set on the node afterwards.",
            title="Selected node is not a LOP node",
        )
        return choice == 0

    def set_node_staging_dir(
            self, node, staging_dir, instance, pre_create_data):
        node.parm("lopoutput").set(f"{staging_dir}/$OS.usd")

    def get_network_categories(self):
        return [
            hou.ropNodeTypeCategory(),
            hou.lopNodeTypeCategory()
        ]

    def get_publish_families(self):
        return ["usd", "usdrop", "publish.hou"]

    def get_instance_attr_defs(self):
        render_target_items = {
            "local": "Local machine rendering",
            "local_no_render": "Use existing frames (local)",
            "farm": "Farm Rendering",
        }

        return [
            EnumDef("render_target",
                    items=render_target_items,
                    label="Render target",
                    default=self.render_target)
        ]

    def get_pre_create_attr_defs(self):
        attrs = super().get_pre_create_attr_defs()
        return attrs + self.get_instance_attr_defs()


class CreateUSDModel(CreateUSD):
    identifier = "io.ayon.creators.houdini.model.usd"
    label = "USD Asset Model"
    product_type = "model"
    product_base_type = "model"
    enabled = True
    description = "Create USD Asset model"

    additional_parameters = {
        # Set the 'default prim' by default to the folder name being
        # published to
        "defaultprim": DEFAULT_PRIM_EXPRESSION,
    }

    def get_detail_description(self):
        return inspect.cleandoc("""Publish model in USD data.

        From the Houdini Solaris context (LOPs) this will publish a static
        model. Usually used for publishing geometry into a USD asset using
        the USD contribution workflow.
        """)


class CreateUSDAssembly(CreateUSD):
    identifier = "io.ayon.creators.houdini.assembly.usd"
    label = "USD Asset Assembly"
    product_type = "assembly"
    product_base_type = "assembly"
    enabled = True
    description = "Create USD Asset assembly"

    additional_parameters = {
        # Set the 'default prim' by default to the folder name being
        # published to
        "defaultprim": DEFAULT_PRIM_EXPRESSION,

    }

    def get_detail_description(self):
        return inspect.cleandoc("""Publish assembly in USD data.

        From the Houdini Solaris context (LOPs) this will publish an assembly
        product. Usually used for publishing multiple referenced USD assets
        grouped together and positioned to make an assembled asset.
        """)


class CreateUSDGroom(CreateUSD):
    identifier = "io.ayon.creators.houdini.groom.usd"
    label = "USD Asset Groom"
    product_type = "groom"
    product_base_type = "groom"
    icon = "scissors"
    enabled = True
    description = "Create USD Asset groom of fur and or hairs"

    additional_parameters = {
        # Set the 'default prim' by default to the folder name being
        # published to
        "defaultprim": DEFAULT_PRIM_EXPRESSION,
    }

    def get_detail_description(self):
        return inspect.cleandoc("""Publish groom in USD data.

        From the Houdini Solaris context (LOPs) this will usually publish the
        static groom of fur and or hairs. Usually used to define the base
        groom for a character and then used in the `look` to build the final
        materials.
        """)


class CreateUSDLook(CreateUSD):
    """Universal Scene Description Look"""

    identifier = "io.openpype.creators.houdini.usd.look"
    label = "USD Asset Look"
    product_base_type = "look"
    product_type = product_base_type
    icon = "paint-brush"
    enabled = True
    description = "Create USD Asset Look with localized textures"

    additional_parameters = {
        # Set the 'default prim' by default to the folder name being
        # published to
        "defaultprim": DEFAULT_PRIM_EXPRESSION,
    }

    def get_detail_description(self):
        return inspect.cleandoc("""Publish looks in USD data.

        From the Houdini Solaris context (LOPs) this will publish the look for
        an asset as a USD file with the used textures.

        Any assets used by the look will be relatively remapped to the USD
        file and integrated into the publish as `resources`.
        """)

    def get_publish_families(self):
        return ["usd", "look", "usdrop", "publish.hou"]
