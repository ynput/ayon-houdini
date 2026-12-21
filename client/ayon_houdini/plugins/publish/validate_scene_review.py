# -*- coding: utf-8 -*-
import hou

import pyblish.api
from ayon_core.pipeline import PublishValidationError

from ayon_houdini.api import plugin
from ayon_houdini.api.lib import node_matches_filter, update_mode_context


class ValidateSceneReview(plugin.HoudiniInstancePlugin):
    """Validator Some Scene Settings before publishing the review
    1. Scene Path
    2. Resolution
    """

    order = pyblish.api.ValidatorOrder
    families = ["rop.opengl"]
    label = "Scene Setting for review"

    def process(self, instance):

        report = []
        instance_node = hou.node(instance.data.get("instance_node"))

        invalid = self.get_invalid_scene_path(instance_node)
        if invalid:
            report.append(invalid)

        invalid = self.get_invalid_camera_path(instance_node)
        if invalid:
            report.append(invalid)

        invalid = self.get_invalid_resolution(instance_node)
        if invalid:
            report.extend(invalid)

        if report:
            raise PublishValidationError("\n\n".join(report), title=self.label)

    def get_invalid_scene_path(self, rop_node):
        scene_path_parm = rop_node.parm("scenepath")
        scene_path_node = scene_path_parm.evalAsNode()
        if not scene_path_node:
            path = scene_path_parm.evalAsString()
            return "Scene path does not exist: '{}'".format(path)

    def get_invalid_camera_path(self, rop_node):

        import pxr

        opsource = rop_node.parm("opsource").eval()

        if opsource == 0:
            # Object-level
            camera_path_parm = rop_node.parm("camera")
            camera_node = camera_path_parm.evalAsNode()
            path = camera_path_parm.evalAsString()
            if not camera_node:
                return f"Camera path does not exist: '{path}'"

            if not node_matches_filter(
                camera_node,
                hou.nodeTypeFilter.ObjCamera,  # ty: ignore[invalid-argument-type]  hou-types has invalid type for filter EnumValues
            ):
                type_ = camera_node.type().name()
                return f"Camera path is not a camera: '{path}' (type: {type_})"

        elif opsource == 1:
            # LOP-level
            lop_path = rop_node.parm("loppath").evalAsString()
            camera_path = rop_node.parm("cameraprim").evalAsString()

            with update_mode_context(hou.updateMode.AutoUpdate):
                stage = hou.node(lop_path).stage()
            camera_prim = stage.GetPrimAtPath(camera_path)

            if not camera_prim or not camera_prim.IsValid():
                return f"Camera prim path does not exist: '{camera_path}'"

            if not camera_prim.IsA(pxr.UsdGeom.Camera):
                return f"Camera path '{camera_path}' is not a camera."

        else:
            return "Unsupported camera source type: {}".format(opsource)

    def get_invalid_resolution(self, rop_node):

        # The resolution setting is only used when Override Camera Resolution
        # is enabled. So we skip validation if it is disabled.
        override = rop_node.parm("tres").eval()
        if not override:
            return

        invalid = []
        res_width = rop_node.parm("res1").eval()
        res_height = rop_node.parm("res2").eval()
        if res_width == 0:
            invalid.append("Override Resolution width is set to zero.")
        if res_height == 0:
            invalid.append("Override Resolution height is set to zero")

        return invalid
