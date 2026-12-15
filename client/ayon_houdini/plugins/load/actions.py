"""A module containing generic loader actions that will display in the Loader.

"""
from __future__ import annotations

import hou
from ayon_core.pipeline.load import ContainerItem, LoadItem

from ayon_houdini.api import plugin


class SetFrameRangeLoader(plugin.HoudiniLoadPlugin):
    """Set frame range excluding pre- and post-handles"""

    product_base_types = {
        "animation",
        "camera",
        "pointcache",
        "vdbcache",
        "usd",
    }
    representations = {"*"}
    extensions = {"abc", "vdb", "usd", "usda", "usdc", "usdlc", "usdnc"}

    label = "Set frame range"
    order = 11
    icon = {"type": "awesome-font", "name": "fa.clock-o", "color": "white"}

    def load(self, item: LoadItem) -> list[ContainerItem]:
        version_attributes = item.context.version_entity["attrib"]

        start = version_attributes.get("frameStart")
        end = version_attributes.get("frameEnd")

        if start is None or end is None:
            print(
                "Skipping setting frame range because start or "
                "end frame data is missing.."
            )
            return []

        hou.playbar.setFrameRange(start, end)
        hou.playbar.setPlaybackRange(start, end)
        return []


class SetFrameRangeWithHandlesLoader(plugin.HoudiniLoadPlugin):
    """Set frame range including pre- and post-handles"""

    product_base_types = {
        "animation",
        "camera",
        "pointcache",
        "vdbcache",
        "usd",
    }
    representations = {"*"}
    extensions = {"abc", "vdb", "usd", "usda", "usdc", "usdlc", "usdnc"}

    label = "Set frame range (with handles)"
    order = 12
    icon = {"type": "awesome-font", "name": "fa.clock-o", "color": "white"}

    def load(self, item: LoadItem) -> list[ContainerItem]:
        version_attributes = item.context.version_entity["attrib"]

        start = version_attributes.get("frameStart")
        end = version_attributes.get("frameEnd")

        if start is None or end is None:
            print(
                "Skipping setting frame range because start or "
                "end frame data is missing.."
            )
            return []

        # Include handles
        start -= version_attributes.get("handleStart", 0)
        end += version_attributes.get("handleEnd", 0)

        hou.playbar.setFrameRange(start, end)
        hou.playbar.setPlaybackRange(start, end)
        return []
