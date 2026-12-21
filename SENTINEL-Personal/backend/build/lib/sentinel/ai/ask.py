from collections.abc import Callable
from dataclasses import dataclass, field
import json
import re
from typing import Any

from sentinel.ai.redact import redact

_WRITE_INTENT_RE = re.compile(r"\b(restart|stop|start|kill|reboot|delete|modify|change|run fix)\b", re.I)

READ_ONLY_TOOLS = {
    "list_apps",
    "app_health",
    "query_metric",
    "search_logs",
    "list_problems",
    "list_changes",
    "forecast_disks",
}


@dataclass
class AskAnswer:
    text: str
    sources: list[dict[str, Any]] = field(default_factory=list)


def ask(
    question: str,
    user: str,
    tools: dict[str, Callable[..., Any]] | None = None,
    model_fn: Callable[[list[dict[str, Any]]], dict[str, Any]] | None = None,
) -> AskAnswer:
    """Answer a question using at most 5 read-only tool calls with redacted outputs."""
    if _WRITE_INTENT_RE.search(question):
        return AskAnswer(
            text="SENTINEL Ask can only read data and cannot make changes. Use the fix-action controls on /hosts or /apps instead.",
            sources=[],
        )

    available = tools or {}
    if model_fn is None:
        return AskAnswer(text="AI unavailable, try again", sources=[])

    messages: list[dict[str, Any]] = [{"role": "user", "content": redact(question)}]
    sources: list[dict[str, Any]] = []

    for _ in range(5):
        reply = model_fn(messages)
        if "tool" not in reply:
            return AskAnswer(text=str(reply.get("text", "")), sources=sources)

        tool_name = reply["tool"]
        args = reply.get("args") or {}
        if tool_name not in READ_ONLY_TOOLS or tool_name not in available:
            return AskAnswer(text=f"Tool '{tool_name}' is not available.", sources=sources)

        result = available[tool_name](**args)
        redacted_result = redact(json.dumps(result, default=str))
        sources.append({"tool": tool_name, "args": args})
        messages.append({"role": "tool", "name": tool_name, "content": redacted_result})

    return AskAnswer(text="Tool call limit (5) reached.", sources=sources)
