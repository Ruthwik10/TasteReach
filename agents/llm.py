"""The only place an LLM is created or called.

Swap the model in .env, or the provider in `make_model`, without touching the agents.
"""
import json
import logging
import os
import re
import threading
import time
from collections import deque

from dotenv import load_dotenv
from langchain_core.messages import AIMessage, HumanMessage
from pydantic import BaseModel, ValidationError

import config

NOT_CONNECTED = "Your marketing team is not connected yet. You can still build a campaign in Create campaign."
BUSY = "Our marketing team is busy right now. Please try again in a minute."
UNAVAILABLE = "Our marketing team is not available right now. Please try again, or use Create campaign instead."
NOT_UNDERSTOOD = "We could not work that out. Please try saying it another way."


class LLMError(Exception):
    """The message is safe to show to a merchant."""


def make_model(role: str):
    """role is "manager" or "worker"."""
    load_dotenv(config.ROOT / ".env", override=True)  # read each time, so a new key works without a restart
    if not os.getenv("NVIDIA_API_KEY"):
        logging.warning("NVIDIA_API_KEY is missing. Add it to the .env file.")  # terminal only
        raise LLMError(NOT_CONNECTED)
    from langchain_nvidia_ai_endpoints import ChatNVIDIA
    return ChatNVIDIA(
        model=os.environ[f"{role.upper()}_MODEL"], base_url=os.environ["NVIDIA_BASE_URL"],
        api_key=os.environ["NVIDIA_API_KEY"], temperature=0,
        max_completion_tokens=config.MAX_TOKENS[role], timeout=config.LLM_TIMEOUT_SECONDS)


_calls: deque[float] = deque()
_lock = threading.Lock()


def _wait_for_slot() -> None:
    """Keep the whole app under the requests-per-minute limit."""
    while True:
        with _lock:
            now = time.monotonic()
            while _calls and now - _calls[0] >= 60:
                _calls.popleft()
            if len(_calls) < config.LLM_REQUESTS_PER_MINUTE:
                _calls.append(now)
                return
            wait = 60 - (now - _calls[0])
        time.sleep(wait)


def invoke(model, messages: list) -> AIMessage:
    """One call, waiting and retrying when the endpoint is too busy or briefly down."""
    for wait in [*config.LLM_RETRY_WAITS, None]:
        _wait_for_slot()
        try:
            return model.invoke(messages)
        except Exception as e:
            if not re.search(r"\b(429|502|503|504)\b|too many requests", str(e), re.I):
                raise LLMError(UNAVAILABLE) from e
            if wait is None:
                raise LLMError(BUSY) from e
            time.sleep(wait)


def text_of(message: AIMessage) -> str:
    """The reply without any <think> section."""
    return re.sub(r"<think>.*?(</think>|$)", "", message.text or "", flags=re.S).strip()


def parse_json(message: AIMessage, schema: type[BaseModel]) -> BaseModel:
    text = text_of(message)
    start, end = text.find("{"), text.rfind("}")
    return schema.model_validate(json.loads(text[start:end + 1]))


class Models:
    """Calls the right model for each role. Tests pass their own `make`."""

    def __init__(self, make=make_model):
        self._make = make
        self.calls = 0
        self.notes: list[str] = []  # such as "used the manager model instead"

    def _ask(self, role, messages, tools=None):
        self.calls += 1
        model = self._make(role)
        if tools:
            model = model.bind_tools(tools, tool_choice="auto")  # never "required"
        return invoke(model, messages)

    def structured(self, role: str, messages: list, schema: type[BaseModel]) -> BaseModel:
        """Ask for plain JSON and validate it. Retry once, then stop."""
        for _ in range(2):
            reply = self._ask(role, messages)
            try:
                return parse_json(reply, schema)
            except (ValidationError, ValueError) as e:
                messages = [*messages, AIMessage(text_of(reply) or "(empty)"),
                            HumanMessage(f"That was not valid: {str(e)[:300]}\nReply with only the JSON object.")]
        raise LLMError(NOT_UNDERSTOOD)

    def text(self, role: str, messages: list) -> str:
        return text_of(self._ask(role, messages))

    def tool_call(self, role: str, messages: list, tool, run):
        """Let the model call `tool` until `run(args)` returns (result, None) rather than (None, problem).

        At most MAX_TOOL_CALLS tries. If the worker gives no valid call twice, or fails, the manager model takes over.
        """
        problem = None
        for attempt in range(config.MAX_TOOL_CALLS):
            if attempt == 2 and role == "worker":
                role = self._switch_to_manager()
            try:
                reply = self._ask(role, messages, [tool])
            except LLMError:
                if role != "worker":
                    raise
                role = self._switch_to_manager()
                continue
            call = next((c for c in reply.tool_calls if c["name"] == tool.name), None)
            if call is None:
                problem = f"Please call the {tool.name} tool."
            else:
                result, problem = run(call["args"])
                if problem is None:
                    return result
            messages = [*messages, AIMessage(text_of(reply) or "(no answer)"),
                        HumanMessage(f"{problem} Call {tool.name} again.")]
        raise LLMError(NOT_UNDERSTOOD)

    def _switch_to_manager(self) -> str:
        self.notes.append("Manager: one step needed a second try")
        return "manager"
