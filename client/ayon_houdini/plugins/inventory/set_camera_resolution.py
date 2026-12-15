import hou

from ayon_core.pipeline import InventoryAction
from ayon_houdini.api.lib import (
    get_camera_from_container,
    set_camera_resolution
)
from ayon_core.pipeline.context_tools import get_current_task_entity


class SetCameraResolution(InventoryAction):

    label = "Set Camera Resolution"
    icon = "desktop"
    color = "orange"

    @staticmethod
    def is_compatible(container):
        return (
            container.get("loader") == "CameraLoader"
        )

    def process(self, containers):
        task_entity = get_current_task_entity()
        for container in containers:
            node = hou.node(container["objectName"])
            camera = get_camera_from_container(node)
            set_camera_resolution(camera, task_entity)
