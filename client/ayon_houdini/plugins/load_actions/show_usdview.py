from __future__ import annotations

import os
import platform
import subprocess
from pathlib import Path
from typing import Any, Optional

import hou

from ayon_core.lib.vendor_bin_utils import find_executable
from ayon_core.pipeline.actions import (
    LoaderActionItem,
    LoaderActionPlugin,
    LoaderActionResult,
    LoaderActionSelection,
)
from ayon_core.pipeline.load import get_representation_path_with_anatomy


class ShowInUsdviewLoaderAction(LoaderActionPlugin):
    """Open published USD files in usdview."""
    identifier = "houdini.show_in_usdview"

    extensions = {"usd", "usda", "usdlc", "usdnc", "abc"}

    def get_action_items(
        self, selection: LoaderActionSelection
    ) -> list[LoaderActionItem]:
        repre_names = {
            repre["name"] for repre in self._get_representations(selection)
        }
        return [
            LoaderActionItem(
                label=repre_name,
                group_label="Show in usdview",
                order=15,
                data={"representation_name": repre_name},
                icon={
                    "type": "material-symbols",
                    "name": "visibility",
                    "color": "#ffffff",
                },
            )
            for repre_name in sorted(repre_names)
        ]

    def execute_action(
        self,
        selection: LoaderActionSelection,
        data: dict[str, Any],
        form_values: dict[str, Any],
    ) -> Optional[LoaderActionResult]:
        if platform.system() == "Windows":
            if hou.applicationVersion()[0] >= 20:
                executable = "usdview.cmd"
            else:
                executable = "usdview.bat"
        else:
            executable = "usdview"

        usdview = find_executable(executable)
        if not usdview:
            return LoaderActionResult(
                "Unable to find usdview", success=False
            )

        # For some reason Windows can return the path like:
        # C:/PROGRA~1/SIDEEF~1/HOUDIN~1.435/bin/usdview
        # convert to resolved path so `subprocess` can take it
        usdview = str(Path(usdview).resolve().as_posix())

        anatomy = selection.get_project_anatomy()
        missing = []
        for repre in self._get_representations(selection):
            if repre["name"] != data["representation_name"]:
                continue
            filepath = get_representation_path_with_anatomy(repre, anatomy)
            filepath = os.path.normpath(filepath).replace("\\", "/")
            if not os.path.exists(filepath):
                self.log.error(f"File does not exist: {filepath}")
                missing.append(filepath)
                continue

            self.log.info(f"Opening in usdview: {filepath}")
            subprocess.Popen([usdview, filepath, "--renderer", "GL"])

        if missing:
            return LoaderActionResult(
                "File does not exist: {}".format(", ".join(missing)),
                success=False,
            )
        return None

    def _get_representations(
        self, selection: LoaderActionSelection
    ) -> list[dict[str, Any]]:
        """Return selected representations with a USD extension."""
        repres = selection.get_selected_representation_entities()
        if selection.versions_selected():
            repres = selection.entities.get_versions_representations(
                selection.selected_ids
            )
        return [
            repre for repre in repres
            if _get_extension(repre) in self.extensions
        ]


def _get_extension(repre: dict[str, Any]) -> str:
    ext = (repre.get("context") or {}).get("ext")
    if not ext:
        path = repre["attrib"].get("path") or ""
        ext = os.path.splitext(path)[-1]
    return ext.lstrip(".").lower()
