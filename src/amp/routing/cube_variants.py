"""Project task definitions and sequence grading, independent of model-reported success."""
from math import isfinite, sqrt

VARIANT_VERSION = 1
VARIANTS = ("cube_stack", "cube_restack", "cube_relocate_stack", "cube_select_stack")
INSTRUCTIONS = {
    "cube_relocate_stack": (
        "First pick up the red cube, move its centre 0.10 metres in the positive Y direction "
        "of the robot coordinate frame from its measured starting centre, set it down on the "
        "table and fully open the gripper. Then pick up that red cube again, gently stack it "
        "on the green cube, and release it. Keep the green cube at its starting position. "
        "Use observations to measure the starting centres and verify both stages."),
    "cube_select_stack": (
        "There are red, green and blue cubes. Pick up the red cube, gently stack it on top "
        "of the green cube, and release it. The blue cube is a distractor: do not move it "
        "more than 0.03 metres from its starting centre at any time."),
}


def distance(a, b):
    return sqrt(sum((x-y)**2 for x, y in zip(a, b)))


class SequenceGrade:
    """Track real intermediate states; final stacking alone cannot pass a sequence task."""
    def __init__(self, task, initial):
        self.task = task
        self.initial = initial
        self.waypoint = [initial["red"][0], initial["red"][1] + 0.10, initial["red"][2]]
        self.waypoint_frames = 0
        self.waypoint_released = False
        self.green_max_displacement = 0.0
        self.blue_max_displacement = 0.0
        self.valid = True

    def update(self, positions, gripper_closed):
        values = [v for xyz in positions.values() for v in xyz] + [gripper_closed]
        if not all(isfinite(v) for v in values):
            self.valid = False
            return
        self.green_max_displacement = max(self.green_max_displacement,
                                          distance(positions["green"], self.initial["green"]))
        if "blue" in positions:
            self.blue_max_displacement = max(self.blue_max_displacement,
                                             distance(positions["blue"], self.initial["blue"]))
        red = positions["red"]
        at_waypoint = (distance(red[:2], self.waypoint[:2]) <= 0.03
                       and abs(red[2] - self.waypoint[2]) <= 0.015
                       and gripper_closed <= 0.2)
        self.waypoint_frames = self.waypoint_frames + 1 if at_waypoint else 0
        self.waypoint_released |= self.waypoint_frames >= 2

    def success(self, native_success):
        if not self.valid or not native_success:
            return False
        if self.task == "cube_relocate_stack":
            return self.waypoint_released and self.green_max_displacement <= 0.03
        if self.task == "cube_select_stack":
            return self.blue_max_displacement <= 0.03
        return True

    def metrics(self):
        return {"valid": self.valid, "waypoint_released": self.waypoint_released,
                "green_max_displacement_m": self.green_max_displacement,
                "blue_max_displacement_m": self.blue_max_displacement}
