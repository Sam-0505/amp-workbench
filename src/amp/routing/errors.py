"""Typed resource limits so the original agent loop can distinguish them from API faults."""
from amp.agents.llm.base import Aborted


class ModelCallLimit(Aborted):
    termination_reason = "model_call_limit"
