import unittest
from amp.routing.cube_variants import SequenceGrade
from amp.routing.variant_benchmark import SPLITS


class VariantGradeTests(unittest.TestCase):
    def test_benchmark_balances_tasks_and_holds_out_whole_families(self):
        counts = {}
        for split in SPLITS.values():
            for task in split["tasks"]:
                counts[task] = counts.get(task, 0) + split["episodes"]
        self.assertEqual(set(counts.values()), {3})
        self.assertEqual(sum(counts.values())*3, 36)
        self.assertFalse(set(SPLITS["development"]["tasks"]) & set(SPLITS["heldout_tasks"]["tasks"]))

    def initial(self):
        return {"red": [0.5, 0.0, -0.08], "green": [0.7, -0.1, -0.08],
                "blue": [0.4, -0.1, -0.08]}

    def test_final_stack_cannot_skip_relocation_or_release(self):
        grade = SequenceGrade("cube_relocate_stack", self.initial())
        self.assertFalse(grade.success(True))
        waypoint = {**self.initial(), "red": [0.5, 0.1, -0.08]}
        for _ in range(5):
            grade.update(waypoint, 0.8)
        self.assertFalse(grade.success(True))
        grade.update(waypoint, 0.0)
        self.assertFalse(grade.success(True))
        grade.update(waypoint, 0.0)
        self.assertTrue(grade.success(True))
        self.assertFalse(grade.success(False))

    def test_waypoint_requires_table_height_and_fixed_green(self):
        grade = SequenceGrade("cube_relocate_stack", self.initial())
        raised = {**self.initial(), "red": [0.5, 0.1, 0.1]}
        for _ in range(3):
            grade.update(raised, 0.0)
        self.assertFalse(grade.success(True))
        waypoint = {**self.initial(), "red": [0.5, 0.1, -0.08]}
        for _ in range(3):
            grade.update(waypoint, 0.0)
        grade.update({**waypoint, "green": [0.8, -0.1, -0.08]}, 0.0)
        self.assertFalse(grade.success(True))

    def test_distractor_moved_and_restored_still_fails(self):
        grade = SequenceGrade("cube_select_stack", self.initial())
        self.assertTrue(grade.success(True))
        grade.update({**self.initial(), "blue": [0.5, -0.1, -0.08]}, 0.0)
        grade.update(self.initial(), 0.0)
        self.assertFalse(grade.success(True))

    def test_nonfinite_measurements_fail_closed(self):
        grade = SequenceGrade("cube_select_stack", self.initial())
        grade.update({**self.initial(), "red": [float("nan"), 0.0, 0.0]}, 0.0)
        self.assertFalse(grade.success(True))


if __name__ == "__main__":
    unittest.main()
