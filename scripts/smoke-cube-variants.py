"""Check real variant scenes, deterministic resets and positive/negative physical grading."""
import json
from pathlib import Path
import numpy as np
from PIL import Image
from amp.routing.manipulation_adapter import PairedRobosuiteAdapter
from amp.routing.manipulation_tasks import TASK_SET
from amp.routing.cube_variants import VARIANTS


def put(adapter, key, world_position):
    rs = adapter.env.robosuite_env
    obj = {"red": rs.cubeA, "green": rs.cubeB, "blue": getattr(rs, "distractor", None)}[key]
    rs.sim.data.set_joint_qpos(obj.joints[0], np.r_[world_position, [1.0, 0.0, 0.0, 0.0]])
    rs.sim.forward()


def settle(adapter, count=15):
    q = adapter.observe().q
    for _ in range(count):
        adapter.apply([*q, 0.0])


def stack(adapter):
    rs = adapter.env.robosuite_env
    sim = rs.sim
    green = sim.data.body_xpos[sim.model.body_name2id(rs.cubeB.root_body)].copy()
    green[2] = rs.table_offset[2] + rs.cube_B_length
    put(adapter, "green", green)
    put(adapter, "red", green + [0, 0, rs.cube_B_length + rs.cube_A_length + 0.001])
    settle(adapter)


adapter = PairedRobosuiteAdapter(task_set=TASK_SET)
results = []
Path('.local').mkdir(exist_ok=True)
try:
    for task in VARIANTS:
        adapter.load(task)
        adapter.reset(0)
        first = adapter.fingerprint()
        assert first and not adapter.success()[0], f'{task}: initial scene already passes'
        frame = adapter.observe()
        Image.fromarray(next(iter(frame.cameras.values())).rgb).save(f'.local/{task}.png')
        adapter.reset(0)
        assert adapter.fingerprint() == first, f'{task}: same-seed reset mismatch'
        adapter.reset(1)
        assert adapter.fingerprint() != first, f'{task}: different seed did not vary'
        adapter.reset(0)
        stack(adapter)
        if task == 'cube_relocate_stack':
            assert not adapter.success()[0], 'final stacking skipped relocation but passed'
            adapter.reset(0)
            rs = adapter.env.robosuite_env
            root = rs.sim.model.body_name2id('robot0_base')
            rotation = rs.sim.data.xmat[root].reshape(3, 3)
            waypoint = rotation @ np.asarray(adapter.sequence_grade.waypoint) + rs.sim.data.xpos[root]
            put(adapter, 'red', waypoint)
            settle(adapter)
            assert adapter.sequence_grade.waypoint_released, 'released waypoint did not register'
            stack(adapter)
        assert adapter.success()[0], f'{task}: known-valid physical completion failed: {adapter.state_record()}'
        if task == 'cube_select_stack':
            rs = adapter.env.robosuite_env
            blue = rs.sim.data.body_xpos[rs.sim.model.body_name2id(rs.distractor.root_body)].copy()
            put(adapter, 'blue', blue + [0.08, 0, 0])
            settle(adapter)
            assert not adapter.success()[0], 'moving the distractor did not fail grading'
        results.append({'task': task, 'passed': True, 'positions': adapter.positions(),
                        'grading': adapter.state_record()})
    print(json.dumps({'model_calls': 0, 'physical_checks': results}, indent=2))
finally:
    adapter.close()
