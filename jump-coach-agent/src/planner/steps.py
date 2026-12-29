"""Model and tool calls shared by the planner's steps: structured answers, token and time accounting."""

from __future__ import annotations

import time

from langchain_core.messages import AIMessage, ToolMessage

from src.agent import run_tool
from src.progress import report
from src.trace import usage

MAX_STEPS = 16  # model calls in one agent loop (research, change)


def new_usage() -> dict:
    """Tokens, model calls and time of one planner step; seconds is model time, tool_seconds library tools."""
    return {"input_tokens": 0, "output_tokens": 0, "calls": 0, "seconds": 0.0, "tool_seconds": 0.0}


def call_model(total: dict, runnable, messages) -> AIMessage:
    """runnable.invoke(messages), adding its tokens and time to total."""
    t = time.monotonic()
    out = runnable.invoke(messages)
    total["seconds"] += time.monotonic() - t
    total["calls"] += 1
    used = usage(out)
    for k in ("input_tokens", "output_tokens"):
        total[k] += used.get(k, 0)
    return out


def without_thinking(messages: list) -> list:
    """The messages without Claude's hidden thinking. Each thinking block is tied to the exact system prompt, tools and
    messages it followed: Claude refuses the whole request when one of those has changed since."""
    def bare(m):
        if not isinstance(m, AIMessage) or not isinstance(m.content, list):
            return m
        kept = [b for b in m.content if not (isinstance(b, dict) and b.get("type") in ("thinking", "redacted_thinking"))]
        return m.model_copy(update={"content": kept or ("" if m.tool_calls else "(no answer)")})
    return [bare(m) for m in messages]


def structured(llm, schema, messages: list, what: str, tries: int = 2) -> tuple:
    """(the model's answer as `schema`, usage). Plain tool calling, validated here: the plan schema is too large for
    strict structured output, and a model can answer in words. A bad answer is sent back with what was wrong."""
    total, bound, messages = new_usage(), llm.bind_tools([schema]), list(messages)
    for _ in range(tries):
        out = call_model(total, bound, messages)
        call = out.tool_calls[0] if out.tool_calls else None
        try:
            if call is None:
                raise ValueError(f"answer by calling {schema.__name__}, not in words")
            return schema.model_validate(call["args"]), total
        except ValueError as e:  # pydantic's ValidationError is one
            error = e
        fix = f"The {what} did not validate: {error}. Send it again whole, fixed."
        # every tool call must be answered by its own result, not a plain message
        messages += [out, *([ToolMessage(fix, tool_call_id=c["id"], status="error") for c in out.tool_calls]
                            or [("human", fix)])]
    raise ValueError(f"no valid {what}: {error}")


def call_tool(total: dict, tools: dict, call: dict, shown: set[str]) -> ToolMessage:
    """A library tool call, timed and reported; the ids of the passages it returns are added to shown."""
    args = call["args"]
    report(f"searching: {args.get('query')}" if call["name"] == "search_library"
           else f"reading {args.get('video_id')} @ {args.get('time')}")
    t = time.monotonic()
    message = run_tool(tools, call)
    total["tool_seconds"] += time.monotonic() - t
    shown.update(r["chunk_id"] for r in message.artifact or [])
    return message


