"""Add a visible blue cube using robosuite's model API; reuse CaP-X control/reset/grading."""
from capx.envs.simulators.robosuite_cubes import FrankaRobosuiteCubesLowLevel
from robosuite.controllers.composite.composite_controller_factory import load_composite_controller_config
from robosuite.environments.manipulation.stack import Stack
from robosuite.models.objects import BoxObject
from robosuite.utils.placement_samplers import UniformRandomSampler


class DistractorStack(Stack):
    def _load_model(self):
        super()._load_model()
        self.distractor = BoxObject(name="distractor", size=[0.02, 0.02, 0.02], rgba=[0, 0, 1, 1])
        self.model.merge_objects([self.distractor])
        self.model.mujoco_objects.append(self.distractor)
        self.placement_initializer.add_objects([self.distractor])


class DistractorCubeEnv(FrankaRobosuiteCubesLowLevel):
    def __init__(self, **kwargs):
        # Reuse the pinned wrapper's initialization and every control/reset/reward method.
        # Replace only its scene; no global monkeypatch or third-party source edit is needed.
        super().__init__(**kwargs)
        self.robosuite_env.close()
        self.robosuite_env = DistractorStack(
            robots=["Panda"], has_renderer=not kwargs.get("privileged", False),
            has_offscreen_renderer=True, camera_names=self.render_camera_names,
            camera_depths=True, renderer="mujoco", camera_heights=self._render_height,
            camera_widths=self._render_width,
            controller_configs=load_composite_controller_config(controller=self.controller_cfg),
            horizon=self.max_steps, reward_shaping=True)
        rs = self.robosuite_env
        rs.placement_initializer = UniformRandomSampler(
            name="ObjectSampler", mujoco_objects=[rs.cubeA, rs.cubeB, rs.distractor],
            x_range=[-0.18, 0.18], y_range=[-0.12, 0.12], rotation=None,
            ensure_object_boundary_in_range=False, ensure_valid_placement=True,
            reference_pos=rs.table_offset, z_offset=0.01, rng=rs.rng)
        self._init_robot_links()
        self._init_viser_debug(False)
