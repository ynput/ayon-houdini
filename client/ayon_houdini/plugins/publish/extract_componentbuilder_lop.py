import os
import glob
from typing import List, Tuple
from pathlib import Path

import pyblish.api

from ayon_core.lib import BoolDef
from ayon_core.pipeline import AYONPyblishPluginMixin, PublishError
from ayon_houdini.api import plugin
from ayon_houdini.api.lib import update_mode_context

import hou
from pxr import Sdf, UsdUtils


def expand_udim_tiles(
        layer: Sdf.Layer,
        info: UsdUtils.DependencyInfo) -> UsdUtils.DependencyInfo:
    """Return all UDIM tiles on disk for an asset path with `<UDIM>`.

    USD itself only finds the UDIM tiles 1001-1100.
    """
    if "<UDIM>" not in info.assetPath:
        return info

    path = Sdf.ComputeAssetPathRelativeToLayer(layer, info.assetPath)
    if not os.path.isabs(path):
        return info

    tiles = glob.glob(glob.escape(path).replace("<UDIM>", "[0-9]" * 4))
    if not tiles:
        return info

    # A tile is returned as the asset path, because USD reports a returned
    # `<UDIM>` asset path as unresolved.
    return UsdUtils.DependencyInfo(tiles[0], tiles[1:])


def compute_all_dependencies(
        filepath: str) -> Tuple[list[Sdf.Layer], list[str], list[str]]:
    """Compute all dependencies for the given USD file."""
    return UsdUtils.ComputeAllDependencies(filepath, expand_udim_tiles)


class ExtractComponentBuilderLOPs(plugin.HoudiniExtractorPlugin,
                                  AYONPyblishPluginMixin):
    """Export the Component Output LOP with all the files it depends on."""

    # Run before `ExtractUSD`, which remaps paths to the files of the other
    # instances in the publish using their representations.
    order = pyblish.api.ExtractorOrder - 0.01
    families = ["componentbuilder"]
    label = "Extract Component Builder LOPs"

    # Generate Thumbnail button for each thumbnail mode of the node
    thumbnail_buttons = {
        0: "executefile",  # Existing Image
        1: "executegl",  # Houdini GL
        2: "executerender",  # Render
        3: "executeviewport",  # Viewport
    }

    @classmethod
    def get_attribute_defs(cls):
        return [
            BoolDef(
                "generate_thumbnail",
                label="Generate Component Builder thumbnail",
                tooltip=(
                    "Generate the component's thumbnail on publish, using the"
                    " thumbnail settings of the node.\n"
                    "Turn this off to publish the existing thumbnail."
                ),
                default=True,
            )
        ]

    def process(self, instance):

        node = hou.node(instance.data["instance_node"])
        attr_values = self.get_attr_values_from_data(instance.data)

        # Force cook so `node.errors()` below is up to date. Pressing execute
        # fails silently and doesn't report the cook errors on the node.
        with update_mode_context(hou.updateMode.AutoUpdate):
            try:
                node.cook(force=True)
            except hou.OperationFailed:
                # The cook errors are reported from `node.errors()` below
                pass

            if not node.errors():
                node.parm("execute").pressButton()

                # The exported USD always refers to `thumbnail.png`, whether
                # or not the thumbnail was generated.
                if attr_values.get("generate_thumbnail", True):
                    mode = node.evalParm("thumbnailmode")
                    node.parm(self.thumbnail_buttons[mode]).pressButton()

        errors = node.errors()
        if errors:
            for error in errors:
                self.log.error(error)
            raise PublishError(
                f"Failed to save to disk '{node.path()}'. "
                "Please fix your scene to ensure it renders correctly "
                "and re-publish. Check the log for more information."
            )

        # Define the main asset usd file
        filepath = node.evalParm("lopoutput")
        representations = instance.data.setdefault("representations", [])
        representations.append({
            "name": "usd",
            "ext": "usd",
            "files": os.path.basename(filepath),
            "stagingDir": os.path.dirname(filepath),
        })

        # Get all its files and dependencies
        layers, assets, unresolved_paths = compute_all_dependencies(filepath)
        paths: List[str] = []
        paths.extend(layer.realPath for layer in layers)
        paths.extend(assets)

        # Skip unresolved paths, but warn about them
        for unresolved in unresolved_paths:
            self.log.warning(f"Cannot be resolved: {unresolved}")

        self.log.debug(f"Extracted USD: {filepath}")

        # Used to compare resolved paths against
        filepath = Path(filepath).resolve()
        src_root_dir = filepath.parent

        # We keep the relative paths to the USD file
        transfers = instance.data.setdefault("transfers", [])
        publish_root = instance.data["publishDir"]
        for src in paths:

            src_path = Path(src).resolve()
            if filepath == src_path:
                continue

            # Files outside the component folder only appear when
            # "Localize External Non-USD Files" is off. They are skipped
            # here so extraction doesn't crash (e.g. on another drive);
            # `ValidateComponentBuilderLocalize` fails the publish before it.
            if not src_path.is_relative_to(src_root_dir):
                # Shorten paths under the workfile folder to `$HIP/...`
                hip = Path(hou.getenv("HIP")).resolve().as_posix()
                root_dir = src_root_dir.as_posix().replace(hip, "$HIP", 1)
                dependency = src_path.as_posix().replace(hip, "$HIP", 1)
                self.log.debug(
                    "Skipping dependency outside component directory "
                    f"'{root_dir}': {dependency}"
                )
                continue

            relative_path = src_path.relative_to(src_root_dir)
            self.log.debug(f"Collected dependency: {relative_path}")
            dest = os.path.normpath(os.path.join(publish_root, relative_path))
            transfers.append((src, dest))
