"""Small project tasks, separate from official CaP-Gym success definitions."""
from math import isfinite
TASK_SET = "capgym_robosuite_cube"
TASKS = {
    "open_gripper": "Open the empty gripper fully. Keep the arm at its starting pose.",
    "close_gripper": "Close the empty gripper fully. Keep the arm at its starting pose.",
    "reach_up": ("Move the tool center point straight upward by 0.05 metres from its starting "
                 "position. Keep its x, y, and orientation unchanged, and leave the gripper open. "
                 "Use the robot's measured starting pose to calculate the target. Do not grasp anything."),
}
POSITION_TOLERANCE_M = 0.015
GRIPPER_THRESHOLD = 0.8
MAX_STEPS = 120
RESET_VERSION = 2


def achieved(task, *, steps, distance_m, gripper_closed, orientation_dot=1.0):
    if task not in TASKS:
        raise ValueError(f"unknown primitive task {task!r}")
    if not all(isfinite(value) for value in (distance_m, gripper_closed, orientation_dot)):
        return False
    if steps < 1 or distance_m > POSITION_TOLERANCE_M:
        return False
    if task == "close_gripper":
        return gripper_closed >= GRIPPER_THRESHOLD
    if task in ("open_gripper", "reach_up"):
        return gripper_closed <= 1.0 - GRIPPER_THRESHOLD and orientation_dot >= 0.99
    raise ValueError(f"unknown primitive task {task!r}")
