"""Select native tasks; their instructions, step limits and graders stay upstream's."""
TASK_SET = "capgym_robosuite_cube"
TASKS = ("cube_lifting", "cube_stack", "cube_restack", "cube_relocate_stack", "cube_select_stack")
RESET_PROTOCOL = "robosuite_rng_in_place_v1"
HARNESSES = ("amp1_basic", "amp1_assistive", "amp1_basic_noperc")
