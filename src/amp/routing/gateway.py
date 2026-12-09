"""Hosted Chat Completions compatibility, reusing AMP's transport, parser and converters."""
from amp.agents.llm.base import ContextOverflow
from amp.agents.llm.openai_chat import CONTEXT_MARGIN, OpenAIChatClient


class GatewayChatClient(OpenAIChatClient):
    def __init__(self, *args, **kwargs):
        # Preserve real function-call IDs/arguments when replaying another model's history.
        kwargs["native_history"] = True
        kwargs.setdefault("transient_attempts", 3)
        kwargs.setdefault("max_attempts", 3)
        kwargs.setdefault("read_timeout_s", 90.0)
        super().__init__(*args, **kwargs)

    def plan_max_tokens(self, prompt_tokens):
        remaining = self.context_tokens - prompt_tokens - CONTEXT_MARGIN
        if remaining < 1:
            raise ContextOverflow("configured gateway context budget is full",
                                  prompt_tokens=prompt_tokens)
        return min(self.max_tokens, remaining)

    def build(self, **kwargs):
        body = super().build(**kwargs)
        # AMP's self-hosted model families use server-specific thinking parameters.
        body.pop("chat_template_kwargs", None)
        body.pop("reasoning_effort", None)
        messages, images = [], []
        for message in body["messages"]:
            if message["role"] != "tool" and images:
                messages.append({"role": "user", "content": images})
                images = []
            if message["role"] == "assistant":
                message.pop("reasoning_content", None)
            if message["role"] == "tool" and isinstance(message.get("content"), list):
                parts = message["content"]
                message["content"] = "\n".join(p.get("text", "") for p in parts
                                                 if p.get("type") == "text") or "(image output follows)"
                images.extend(p for p in parts if p.get("type") == "image_url")
            messages.append(message)
        if images:
            messages.append({"role": "user", "content": images})
        body["messages"] = messages
        return body

    def parse(self, *args, **kwargs):
        turn = super().parse(*args, **kwargs)
        if turn.cost_source == "self_hosted":
            turn.cost_usd, turn.cost_source = None, "unpriced_gateway"
        return turn

    def measured(self, turn, *args, **kwargs):
        super().measured(turn, *args, **kwargs)
        if turn.cost_usd is None:
            turn.billed_cost_usd = None
        return turn

    def failed_cost(self, error):
        if error.cost is None and not self.price:
            return None
        return super().failed_cost(error)
