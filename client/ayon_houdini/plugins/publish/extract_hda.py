# -*- coding: utf-8 -*-
import contextlib
import os
import tempfile

import hou
import pyblish.api
from ayon_api.utils import create_entity_id

from ayon_core.pipeline import PublishError
from ayon_houdini.api import lib, plugin


@contextlib.contextmanager
def revert_original_parm_template_group(node: "hou.OpNode"):
    """Restore parm template group after the context"""
    parm_group = node.parmTemplateGroup()
    try:
        yield
    finally:
        # Set the original
        node.setParmTemplateGroup(parm_group)


class ExtractHDA(plugin.HoudiniExtractorPlugin):

    order = pyblish.api.ExtractorOrder
    label = "Extract HDA"
    families = ["hda"]

    def process(self, instance):

        hda_node = hou.node(instance.data.get("instance_node"))
        hda_def = hda_node.type().definition()
        hda_options = hda_def.options()
        hda_options.setSaveInitialParmsAndContents(True)

        next_version = instance.data["anatomyData"]["version"]
        self.log.info("setting version: {}".format(next_version))
        hda_def.setVersion(str(next_version))
        hda_def.setOptions(hda_options)

        hda_file_path = hda_def.libraryFilePath()
        is_embedded = hda_file_path == "Embedded"
        if is_embedded:
            file_name = "{}.hda".format(hda_node.name())
        else:
            file_name = os.path.basename(hda_file_path)

        staging_dir = tempfile.mkdtemp(prefix="ayon_hda_")
        instance.context.data["cleanupFullPaths"].append(staging_dir)
        publish_file_path = os.path.join(staging_dir, file_name)

        with revert_original_parm_template_group(hda_node):
            # Remove our own custom parameters so that if the HDA definition
            # has "Save Spare Parameters" enabled, we don't save our custom
            # attributes
            # Get our custom `Extra` AYON parameters
            parm_group = hda_node.parmTemplateGroup()
            # The name 'Extra' is a hard coded name in AYON.
            parm_folder = parm_group.findFolder("Extra")
            if not parm_folder:
                raise PublishError(
                    "Extra AYON parm folder does not exist"
                    f" on {hda_node.path()}"
                    "\n\nPlease select the node and create an"
                    " HDA product from the publisher UI."
                )

            # Remove `Extra` AYON parameters
            parm_group.remove(parm_folder.name())
            hda_node.setParmTemplateGroup(parm_group)

            # Save the HDA file
            if not is_embedded:
                hda_def.save(hda_file_path, hda_node, hda_options)
            hda_def.save(publish_file_path, hda_node, hda_options)

        representation_id = create_entity_id()
        self._store_container_parms(
            publish_file_path,
            {
                "project_name": instance.context.data["projectName"],
                "representation": representation_id,
            },
        )

        if "representations" not in instance.data:
            instance.data["representations"] = []

        self.log.debug(f"Using HDA from {publish_file_path}")

        representation = {
            'name': 'hda',
            'ext': 'hda',
            'files': file_name,
            "stagingDir": staging_dir,
        }
        instance.data["representations"].append(representation)
        instance.data.setdefault("representationIds", {})[
            representation["name"]
        ] = representation_id

    def _store_container_parms(self, hda_file_path, data):
        """Store container data as parms on the HDA definition in the file.

        Because the parms are part of the HDA definition, their values change
        along with the definition when it is switched, e.g. to another
        published version.

        Args:
            hda_file_path (str): HDA file with a single definition.
            data (dict[str, str]): Parm names and their values.
        """
        definition = hou.hda.definitionsInFile(hda_file_path)[0]
        parm_group = definition.parmTemplateGroup()
        new_templates = []
        for key, value in data.items():
            template = lib.get_template_from_value(key, value)
            if parm_group.find(key):
                parm_group.replace(key, template)
            else:
                new_templates.append(template)

        if new_templates:
            parm_group.append(
                hou.FolderParmTemplate(
                    "ayon_extra", "Extra", parm_templates=new_templates
                )
            )
        # Backups would end up next to the published file.
        definition.setParmTemplateGroup(parm_group, create_backup=False)
