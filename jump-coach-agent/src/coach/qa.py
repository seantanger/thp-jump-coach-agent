"""Ask the coach: run the graph, check and render its citations. Shared by the chat, the CLI and the QA eval."""

from __future__ import annotations

import json
import time
from datetime import datetime
from pathlib import Path

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage

from src.agent import SEARCH_TOOL
from src.coach.athlete_tools import ATHLETE_TOOLS
from src.coach.citations import check_citations, render, render_compact
from src.coach.context import athlete_context
from src.coach.graph import build_graph
from src.kb.paths import athlete_dir, read_jsonl, traces_dir
from src.planner import run
from src.progress import report
from src.tools import retrieval_config, retrieval_settings
from src.trace import Tracer, usage

RECURSION_LIMIT = 40  # 4 searches, reads and athlete tools, two steps each
NUDGE = "nudge"  # name of a message the code sent, not the athlete
STEPS = {"search_library": "searching the videos...", "read_around": "reading a video...",
         "read_log": "reading your log...", "my_profile": "reading your profile...",
         "my_deficit": "checking your numbers...", "log_workout": "writing in your log...",
         "save_profile": "checking your profile...", "propose_plan_change": "working on your plan..."}


def answer_question(question: str, llm: BaseChatModel | None = None, trace_dir: Path | None = None,
                    retrieval: dict | None = None, athlete: bool = False, chat_id: str | None = None) -> dict:
    """The answer and everything about it (see `_turn`). `athlete=True` is the chat: it sees the saved plan, can use the
    athlete's data, and may draft a plan change for approval. `chat_id` keeps the conversation under that id.
    The answer is reported as it is written (src.progress)."""
    with retrieval_settings(retrieval):
        tracer = Tracer(traces_dir() if trace_dir is None else trace_dir)
        tracer.log("start", question=question, chat=chat_id, retrieval=retrieval_config())
        t0 = time.perf_counter()
        graph = build_graph(llm, tracer=tracer, require_search=not athlete, extra_tools=ATHLETE_TOOLS if athlete else (),
                            context=athlete_context if athlete else None,
                            checkpointer=run.checkpointer() if chat_id else None)
        config = {"recursion_limit": RECURSION_LIMIT, "configurable": {"thread_id": _thread(chat_id)}}
        before = graph.get_state(config).values.get("messages", []) if chat_id else []
        if chat_id and not before:
            _remember(chat_id, question)
        # tool calls a crash cut off: models refuse a conversation where a call has no result
        cut_off = [ToolMessage("Stopped before it finished.", tool_call_id=c["id"])
                   for c in (getattr(before[-1], "tool_calls", None) or [] if before else [])]
        messages = _run(graph, [*cut_off, HumanMessage(question)], config, {"search_calls": 0, "plan_calls": 0})
        if not messages[-1].text.strip():  # went quiet, e.g. after a refused tool call
            nudge = HumanMessage("Give the athlete your answer now.", name=NUDGE)
            messages = _run(graph, [nudge] if chat_id else [*messages, nudge], config)
        turn = messages[len(before) + len(cut_off):]
        out = _turn(turn, _shown(messages))
        out |= {"latency_s": time.perf_counter() - t0, "trace": tracer.path}
        tracer.log("end", latency_s=round(out["latency_s"], 3), tokens=out["tokens"], queries=out["queries"],
                   retrieved=list(out["retrieved"]), cited=out["check"]["cited"], check=out["check"],
                   answer=out["answer"])
        return out


def _thread(chat_id: str | None) -> str:
    return f"chat-{chat_id}"


def _run(graph, new: list, config: dict, counters: dict | None = None) -> list:
    """Run the graph on new messages, reporting the coach's words and tool calls; all messages so far."""
    state, last = {}, None
    for mode, data in graph.stream({"messages": new, **(counters or {})}, config, stream_mode=["messages", "values"]):
        if mode == "values":
            state = data
            continue
        chunk, meta = data
        if meta.get("langgraph_node") != "coach" or not isinstance(chunk, AIMessage):
            continue  # a tool's result, or the planner's own model
        if chunk.text:  # words before a tool call are a message of their own
            report(chunk.text if last in (None, chunk.id) else f"\n\n{chunk.text}", kind="text")
            last = chunk.id
        for c in chunk.tool_calls:
            if c["name"] in STEPS:
                report(STEPS[c["name"]])
    return state["messages"]


def _shown(messages: list) -> dict[str, dict]:
    """Every passage the tools showed in the conversation, by chunk id: a follow-up may cite an earlier one."""
    return {r["chunk_id"]: r for m in messages if isinstance(m, ToolMessage) and isinstance(m.artifact, list)
            for r in m.artifact}


def _turn(messages: list, shown: dict[str, dict]) -> dict:
    """One question's messages as a result: the answer as written, for athletes (compact) and developers (rendered),
    its citation check, and the plan draft it started, if any."""
    said = [m for m in messages if isinstance(m, AIMessage)]
    answer = "\n\n".join(m.text for m in said if m.text.strip())
    check = check_citations(answer, shown)
    tokens: dict[str, int] = {}
    for m in said:
        for k, v in usage(m).items():
            tokens[k] = tokens.get(k, 0) + v
    drafts = [m.artifact["draft_id"] for m in messages
              if isinstance(m, ToolMessage) and isinstance(m.artifact, dict) and "draft_id" in m.artifact]
    return {"answer": answer, "rendered": render(answer, shown, check), "compact": render_compact(answer, shown, check),
            "check": check, "tokens": tokens, "retrieved": _shown(messages), "latency_s": None, "trace": None,
            "queries": [c["args"].get("query", "") for m in said for c in m.tool_calls if c["name"] == SEARCH_TOOL],
            "plan": run.load(drafts[-1]) if drafts else None}


# --- saved chats: messages are in the checkpointer, this file only lists them ---------


def _chats_path() -> Path:
    return athlete_dir() / "chats.jsonl"


def _remember(chat_id: str, question: str) -> None:
    path = _chats_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a") as f:
        f.write(json.dumps({"id": chat_id, "title": " ".join(question.split())[:80],
                            "started": datetime.now().isoformat(timespec="seconds")}) + "\n")


def list_chats() -> list[dict]:
    """{id, title, started} of every saved chat, newest first."""
    return read_jsonl(_chats_path())[::-1] if _chats_path().exists() else []


def load_chat(chat_id: str) -> list[tuple[str, dict]]:
    """A saved chat as [(question, result)]."""
    saved = run.checkpointer().get_tuple({"configurable": {"thread_id": _thread(chat_id)}})
    messages = saved.checkpoint["channel_values"].get("messages", []) if saved else []
    asked = [i for i, m in enumerate(messages) if isinstance(m, HumanMessage) and m.name != NUDGE]
    return [(messages[i].text, _turn(messages[i:end], _shown(messages[:end])))
            for i, end in zip(asked, [*asked[1:], len(messages)])]
