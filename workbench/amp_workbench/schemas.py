from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

TASKS = ("cube_lifting", "cube_stack", "cube_restack", "cube_relocate_stack", "cube_select_stack")
MODELS = {"tamu-strong": "GPT-4.1", "tamu-gpt54": "GPT-5.4", "tamu-sonnet46": "Claude Sonnet 4.6"}
TERMINAL = {"completed", "failed", "cancelled", "interrupted"}


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class ConfigurationInput(StrictModel):
    name: str = Field(min_length=1, max_length=100)
    model: Literal["tamu-strong", "tamu-gpt54", "tamu-sonnet46"] = "tamu-strong"
    preset_id: Literal["basic_full", "assistive_full", "basic_no_perception"] = "assistive_full"
    max_model_calls: int = Field(default=16, ge=1, le=64)
    max_output_tokens: int = Field(default=4096, ge=256, le=8192)
    episode_timeout_s: int = Field(default=300, ge=30, le=600)


class ExperimentInput(StrictModel):
    name: str = Field(min_length=1, max_length=100)
    config_id: str
    tasks: list[str] = Field(default_factory=lambda: ["cube_stack"], min_length=1, max_length=5)
    episodes: int = Field(default=1, ge=1, le=5)
    episode_start: int = Field(default=0, ge=0, le=94)
    mode: Literal["preflight", "evaluation"] = "preflight"

    @model_validator(mode="after")
    def valid_tasks(self):
        if len(set(self.tasks)) != len(self.tasks) or set(self.tasks) - set(TASKS):
            raise ValueError("select unique tasks from the task catalog")
        if len(self.tasks) * self.episodes > 20:
            raise ValueError("a run may contain at most 20 episodes")
        return self


class ImportInput(StrictModel):
    relative_path: str = Field(min_length=1, max_length=400)
    name: str = Field(default="Imported AMP evaluation", min_length=1, max_length=100)


class ComparisonInput(StrictModel):
    baseline_id: str
    candidate_id: str
    max_success_drop: float = Field(default=0, ge=0, le=1, allow_inf_nan=False)
    max_token_increase: float = Field(default=0.25, ge=0, le=10, allow_inf_nan=False)
