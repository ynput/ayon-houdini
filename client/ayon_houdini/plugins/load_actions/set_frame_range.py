from __future__ import annotations

from typing import Any, Optional

import hou

from ayon_core.pipeline.actions import (
    LoaderActionItem,
    LoaderActionPlugin,
    LoaderActionResult,
    LoaderActionSelection,
)


class SetFrameRangeLoaderAction(LoaderActionPlugin):
    """Set the scene frame range from the selected versions.

    With multiple versions selected the frame range is set from the lowest
    start frame up to the highest end frame of the selection.
    """
    identifier = "houdini.set_frame_range"

    product_base_types = {
        "animation",
        "camera",
        "pointcache",
        "vdbcache",
        "usd",
    }

    def get_action_items(
        self, selection: LoaderActionSelection
    ) -> list[LoaderActionItem]:
        versions = self._get_versions(selection)
        if not versions:
            return []

        icon = {
            "type": "material-symbols",
            "name": "share_eta",
            "color": "#ffffff",
        }
        items = [
            LoaderActionItem(
                label="Without handles",
                group_label="Set frame range",
                order=30,
                data={"handles": False},
                icon=icon,
            )
        ]
        if any(
            version["attrib"].get("handleStart")
            or version["attrib"].get("handleEnd")
            for version in versions
        ):
            items.append(
                LoaderActionItem(
                    label="With handles",
                    group_label="Set frame range",
                    order=31,
                    data={"handles": True},
                    icon=icon,
                )
            )
        return items

    def execute_action(
        self,
        selection: LoaderActionSelection,
        data: dict[str, Any],
        form_values: dict[str, Any],
    ) -> Optional[LoaderActionResult]:
        versions = self._get_versions(selection)
        if not versions:
            return LoaderActionResult(
                "Selected versions have no frame range.", success=False
            )

        frame_ranges = [
            _get_frame_range(version, data["handles"])
            for version in versions
        ]
        frame_start = min(start for start, _ in frame_ranges)
        frame_end = max(end for _, end in frame_ranges)
        hou.playbar.setFrameRange(frame_start, frame_end)
        hou.playbar.setPlaybackRange(frame_start, frame_end)
        return LoaderActionResult(
            f"Frame range set to {frame_start}-{frame_end}"
        )

    def _get_versions(
        self, selection: LoaderActionSelection
    ) -> list[dict[str, Any]]:
        """Return selected versions with a frame range and a valid product."""
        versions = selection.get_selected_version_entities()
        if selection.representations_selected():
            versions = selection.entities.get_representations_versions(
                selection.selected_ids
            )

        products_by_id = {
            product["id"]: product
            for product in selection.entities.get_versions_products(
                {version["id"] for version in versions}
            )
        }
        output = []
        for version in versions:
            product = products_by_id[version["productId"]]
            product_base_type = (
                product.get("productBaseType") or product["productType"]
            )
            attrib = version["attrib"]
            if (
                product_base_type in self.product_base_types
                and attrib.get("frameStart") is not None
                and attrib.get("frameEnd") is not None
            ):
                output.append(version)
        return output


def _get_frame_range(
    version: dict[str, Any], handles: bool
) -> tuple[int, int]:
    attrib = version["attrib"]
    frame_start = attrib["frameStart"]
    frame_end = attrib["frameEnd"]
    if handles:
        frame_start -= attrib.get("handleStart") or 0
        frame_end += attrib.get("handleEnd") or 0
    return frame_start, frame_end
