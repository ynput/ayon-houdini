import hou
import pyblish.api
from pxr import Usd, UsdGeom

from ayon_houdini.api import plugin
from ayon_houdini.api.usd import (
    get_usd_rop_loppath,
    get_usd_render_rop_rendersettings,
)


class CollectHoudiniReviewData(plugin.HoudiniInstancePlugin):
    """Collect Review Data."""

    label = "Collect Review Data"
    # This specific order value is used so that
    # this plugin runs after CollectRopFrameRange
    # Also after CollectLocalRenderInstances
    # Also before CollectAssetHandles
    order = pyblish.api.CollectorOrder + 0.152
    # 'usdrender' is included because farm USD render instances only carry
    # `instance.data["review"]`; the "review" family is added on the farm.
    families = ["review", "usdrender"]

    def process(self, instance):
        ropnode = hou.node(instance.data["instance_node"])

        is_usd_render = ropnode.type().name() in {
            "usdrender", "usdrender_rop"}

        # Farm USD render instance (no "review" family yet): only collect
        # the focal length, leave handles/fps of the render instance as-is.
        families = set(instance.data.get("families", []))
        families.add(instance.data.get("family"))
        if "review" not in families:
            if instance.data.get("review"):
                self._collect_usd_focal_length(instance, ropnode)
            return

        # This fixes the burnin having the incorrect start/end timestamps
        # because without this it would take it from the context instead
        # which isn't the actual frame range that this instance renders.
        instance.data["handleStart"] = 0
        instance.data["handleEnd"] = 0
        instance.data["fps"] = instance.context.data["fps"]

        # USD Render ROPs reference a USD camera prim, not an OBJ node
        if is_usd_render:
            self._collect_usd_focal_length(instance, ropnode)
            return

        # Get camera based on the instance_node type.
        camera_path = self._get_camera_path(ropnode)
        camera_node = hou.node(camera_path) if camera_path else None
        if not camera_node:
            self.log.warning("No valid camera node found on review node: "
                             "{}".format(camera_path))
            return

        # Collect focal length.
        focal_length_parm = camera_node.parm("focal")
        if not focal_length_parm:
            self.log.warning("No 'focal' (focal length) parameter found on "
                             "camera: {}".format(camera_path))
            return

        if focal_length_parm.isTimeDependent():
            start = instance.data["frameStartHandle"]
            end = instance.data["frameEndHandle"] + 1
            focal_length = [
                focal_length_parm.evalAsFloatAtFrame(t)
                for t in range(int(start), int(end))
            ]
        else:
            focal_length = focal_length_parm.evalAsFloat()

        # Store focal length in `burninDataMembers`
        burnin_members = instance.data.setdefault("burninDataMembers", {})
        burnin_members["focalLength"] = focal_length

    def _collect_usd_focal_length(self, instance, ropnode):
        focal_length = self._get_usd_focal_length(instance, ropnode)
        if focal_length is not None:
            burnin_members = instance.data.setdefault("burninDataMembers", {})
            burnin_members["focalLength"] = focal_length

    def _get_usd_focal_length(self, instance, ropnode):
        """Get focal length from the camera a USD Render ROP renders.

        Camera resolution order: ROP 'override_camera' parm, the render
        settings camera, then the first render product camera.

        Returns:
            Union[float, list[float], None]: Focal length, a per-frame list
                when the attribute has time samples, or None if not found.
        """
        lop_node = get_usd_rop_loppath(ropnode)
        if not lop_node:
            self.log.warning(
                "No LOP node found for USD render ROP: %s", ropnode.path())
            return None
        stage = lop_node.stage()

        camera_path = None
        override_parm = ropnode.parm("override_camera")
        if override_parm:
            camera_path = override_parm.evalAsString()

        if not camera_path:
            settings = get_usd_render_rop_rendersettings(
                ropnode, stage, logger=self.log)
            if settings:
                targets = settings.GetCameraRel().GetForwardedTargets()
                if not targets:
                    for product_path in (
                        settings.GetProductsRel().GetForwardedTargets()
                    ):
                        product = stage.GetPrimAtPath(product_path)
                        rel = product.GetRelationship("camera")
                        targets = rel.GetForwardedTargets() if rel else []
                        if targets:
                            break
                if targets:
                    camera_path = str(targets[0])

        if not camera_path:
            self.log.warning(
                "No camera found for USD render ROP: %s", ropnode.path())
            return None

        camera = UsdGeom.Camera(stage.GetPrimAtPath(camera_path))
        if not camera:
            self.log.warning(
                "Prim at %s is not a valid USD camera.", camera_path)
            return None

        # USD stores focalLength in tenths of a scene unit; convert to mm so
        # it matches the OBJ camera 'focal' parm (e.g. 0.35 -> 35.0 at
        # metersPerUnit=1).
        to_mm = UsdGeom.GetStageMetersPerUnit(stage) * 100.0

        focal_attr = camera.GetFocalLengthAttr()
        if focal_attr.ValueMightBeTimeVarying():
            # Only authored time samples are seen here. A LOP parm animated
            # by expression is cooked at the current frame only.
            start = int(instance.data["frameStartHandle"])
            end = int(instance.data["frameEndHandle"]) + 1
            return [
                focal_attr.Get(Usd.TimeCode(frame)) * to_mm
                for frame in range(start, end)
            ]
        # Static value: resolves the default or the single authored sample
        value = focal_attr.Get(Usd.TimeCode(hou.frame()))
        return value * to_mm if value is not None else None

    def _get_camera_path(self, ropnode):
        """Get the camera path associated with the given rop node.

        This function evaluates the camera parameter according to the
        type of the given rop node.

        Returns:
            Union[str, None]: Camera path or None.

            This function can return empty string if the camera
            path is empty i.e. no camera path.
        """

        if ropnode.type().name() in {
            "opengl", "karma", "ifd", "arnold", "flipbook"
        }:
            return ropnode.parm("camera").eval()

        elif ropnode.type().name() == "Redshift_ROP":
            return ropnode.parm("RS_renderCamera").eval()

        elif ropnode.type().name() == "vray_renderer":
            return ropnode.parm("render_camera").eval()

        return None
