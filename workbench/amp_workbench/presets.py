"""Compatible combinations of AMP's original harnesses and overlays."""

PRESETS = {
    "basic_full": {
        "id": "basic_full", "name": "Basic control", "harness": "amp1_basic",
        "motion": "Direct trajectories and gripper commands", "perception": "Full perception tools",
        "description": "The model builds manipulation actions using the original basic SDK. RGB, depth, calibration and scene-model tools remain available.",
        "overlay_tags": [], "version": 1,
    },
    "assistive_full": {
        "id": "assistive_full", "name": "Assistive control", "harness": "amp1_assistive",
        "motion": "Basic control plus assisted picks and placements", "perception": "Full perception tools",
        "description": "Adds AMP's original grasp/place proposals, planning and verified manipulation helpers. This is the existing workbench behavior.",
        "overlay_tags": [], "version": 1,
    },
    "basic_no_perception": {
        "id": "basic_no_perception", "name": "Basic control without perception tools", "harness": "amp1_basic_noperc",
        "motion": "Direct trajectories and gripper commands", "perception": "Perception tools removed; RGB, depth and calibration retained",
        "description": "Uses AMP's noperc overlay to block scene-model/object-editing routes and remove object metadata. Collision checks no longer include perceived-object obstacles. This is not RGB-only mode.",
        "overlay_tags": ["noperc"], "version": 1,
    },
}


def architecture(snapshot):
    """Describe historical configurations without changing their saved snapshots."""
    if snapshot.get("architecture"):
        return snapshot["architecture"]
    return next((preset for preset in PRESETS.values() if preset["harness"] == snapshot.get("harness")),
                {"name": "Historical architecture", "harness": snapshot.get("harness", "Not recorded")})
