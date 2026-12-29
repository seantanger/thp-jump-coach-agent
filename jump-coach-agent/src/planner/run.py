"""Start, look up and decide Planner runs: shared by the chat, the CLI and the UI. Paused runs live in SQLite."""

from __future__ import annotations

import sqlite3
import uuid
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Literal, get_args

from langchain_core.language_models import BaseChatModel
from langgraph.types import Command

from src.kb.paths import athlete_dir, traces_dir
from src.planner import store
from src.planner.graph import build_plan_graph
from src.planner.merge import Change, diff_programs
from src.planner.schema import PLAN_METHOD, Plan
from src.tools import retrieval_config, retrieval_settings
from src.trace import Tracer

Action = Literal["new", "next_weeks", "change", "reschedule"]


def plan_retrieval():
    """Keep the caller's search mode and k, but read the chunk ids that plans cite."""
    return retrieval_settings({**retrieval_config(), "method": PLAN_METHOD})


@dataclass
class RunResult:
    thread_id: str
    status: str  # PlanState's status
    summary: str = ""
    changes: list[Change] = field(default_factory=list)
    failures: list[str] = field(default_factory=list)
    version: int | None = None  # the saved version, or the one approving would save
    trace: Path | None = None


_SAVER = None


def checkpointer():
    """One SQLite checkpointer per process, in the athlete data dir (chats and paused drafts survive restarts)."""
    global _SAVER
    if _SAVER is None:
        from langgraph.checkpoint.sqlite import SqliteSaver
        path = athlete_dir() / "checkpoints.sqlite"
        path.parent.mkdir(parents=True, exist_ok=True)
        _SAVER = SqliteSaver(sqlite3.connect(path, check_same_thread=False))
    return _SAVER


def _graph(thread_id: str, llm):
    tracer = Tracer(traces_dir(), run_id=f"plan-{thread_id}")
    return (build_plan_graph(llm=llm, tracer=tracer, checkpointer=checkpointer()),
            {"configurable": {"thread_id": thread_id}}, tracer)


def _result(thread_id: str, s: dict, tracer: Tracer) -> RunResult:
    out = RunResult(thread_id, s.get("status", "failed"), failures=s.get("failures") or [], version=s.get("version"),
                    trace=tracer.path)
    if s.get("program"):
        plan = Plan.model_validate(s["program"])
        out.summary = plan.change_summary
        out.changes = diff_programs(Plan.model_validate(s["base"]) if s.get("base") else None, plan)
    if out.status == "awaiting_approval":
        out.version = (s.get("based_on") or store.latest_version()) + 1
    return out


def start(action: Action, request: str | None = None, llm: BaseChatModel | None = None, thread_id: str | None = None,
          today: date | None = None) -> RunResult:
    if action not in get_args(Action):
        raise ValueError(f"action must be one of {get_args(Action)}, not {action!r}")
    if action in ("change", "reschedule") and not request:
        raise ValueError(f"{action} needs a request")
    thread_id = thread_id or uuid.uuid4().hex[:12]
    graph, config, tracer = _graph(thread_id, llm)
    with plan_retrieval():
        state = graph.invoke({"action": action, "request": request, "today": (today or date.today()).isoformat()},
                             config)
    return _result(thread_id, state, tracer)


def load(thread_id: str, llm: BaseChatModel | None = None) -> RunResult:
    """A run as it stands, e.g. a draft in a chat opened again."""
    graph, config, tracer = _graph(thread_id, llm)
    return _result(thread_id, graph.get_state(config).values, tracer)


def resume(thread_id: str, decision: Literal["approve", "reject", "revise"], comment: str | None = None,
           llm: BaseChatModel | None = None) -> RunResult:
    graph, config, tracer = _graph(thread_id, llm)
    with plan_retrieval():
        state = graph.invoke(Command(resume={"decision": decision, "comment": comment}), config)
    return _result(thread_id, state, tracer)
