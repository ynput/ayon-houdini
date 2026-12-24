from __future__ import annotations

import os
import platform
import subprocess
import hou

from ayon_core.lib.vendor_bin_utils import find_executable
from ayon_core.pipeline.load import ContainerItem, LoadError, LoadItem

from ayon_houdini.api import plugin


class ShowInUsdview(plugin.HoudiniLoadPlugin):
    """Open USD file in usdview"""

    label = "Show in usdview"
    representations = {"*"}
    product_base_types = {"*"}
    extensions = {"usd", "usda", "usdlc", "usdnc", "abc"}
    order = 15

    icon = {"type": "awesome-font", "name": "fa.code-fork", "color": "white"}

    def _load_representation(self, item: LoadItem) -> list[ContainerItem]:
        from pathlib import Path

        if platform.system() == "Windows":
            if hou.applicationVersion()[0] >= 20:
                executable = "usdview.cmd"
            else:
                executable = "usdview.bat"
        else:
            executable = "usdview"

        usdview = find_executable(executable)
        if not usdview:
            raise RuntimeError("Unable to find usdview")

        # For some reason Windows can return the path like:
        # C:/PROGRA~1/SIDEEF~1/HOUDIN~1.435/bin/usdview
        # convert to resolved path so `subprocess` can take it
        usdview = str(Path(usdview).resolve().as_posix())

        filepath = self.filepath_from_context(item.context)
        filepath = os.path.normpath(filepath)
        filepath = filepath.replace("\\", "/")

        if not os.path.exists(filepath):
            raise LoadError(f"File does not exist: {filepath}")

        self.log.info("Start houdini variant of usdview...")

        subprocess.Popen([usdview, filepath, "--renderer", "GL"])
        return []
