"""The coach's answers: citations, the athlete chat (tools, plan drafts, saved conversations) and the chat page."""

import importlib
from datetime import timedelta
from pathlib import Path
from unittest.mock import Mock

import pytest
from langchain_core.messages import AIMessage, HumanMessage, SystemMessage, ToolMessage

from src.coach import qa
from src.coach.citations import check_citations, render, render_compact
from src.coach.qa import answer_question
from src.planner import run, store
from src.progress import reporting
from tests.planner_fixtures import DEC, profile, saved_plan, write_library
from tests.test_graph import ScriptedChatModel
from tests.test_qa import RETRIEVED, fake_search, search_call  # noqa: F401 - fixture

A, B = "vidAAAAAAAA@95#0", "vidBBBBBBBB@0#1"


def call(name, i="1", **args):
    return AIMessage("", tool_calls=[{"name": name, "args": args, "id": i}])


def test_citations_are_checked_and_linked():
    text = f"Hold it [{A}]."
    check = check_citations(text, RETRIEVED)
    assert check["passed"] and check["cited"] == [A] and not check["not_covered"]
    assert render(text, RETRIEVED, check) == \
        "Hold it [Synth Channel – Knee Pain Fix @ 01:35](https://www.youtube.com/watch?v=vidAAAAAAAA&t=95s)."
    assert render_compact(f"Hold it `[{A}]`.", RETRIEVED, check).startswith("Hold it [1].")
    bad = check_citations("Hold it [notRETRIEVE@1#0].", RETRIEVED)
    assert not bad["passed"] and bad["fabricated"] == ["notRETRIEVE@1#0"]
    assert check_citations("The library does not cover that.", RETRIEVED)["not_covered"]


def test_compact_render_numbers_sources_once():
    text = f"- Hold it [{A}]\n- Squat deep [{B}, {A}]"
    out = render_compact(text, RETRIEVED, check_citations(text, RETRIEVED))
    assert "- Hold it [1]\n- Squat deep [2][1]" in out and out.count("](https://") == 2
    assert out.endswith("2. [Synth Channel – Squats (Part 2) @ 00:00](https://www.youtube.com/watch?v=vidBBBBBBBB&t=0s)")
    text = "- Hold it [notRETRIEVE@1#0]"
    failed = render_compact(text, RETRIEVED, check_citations(text, RETRIEVED))
    assert failed.startswith("> ⚠") and "- Hold it [⚠]" in failed


def test_search_required_before_final(fake_search):  # noqa: F811
    model = ScriptedChatModel(responses=[AIMessage("Not covered."), AIMessage("Not covered.")])
    assert answer_question("Question", llm=model)["queries"] == ["Question"]


def test_chat_keeps_the_conversation_and_reads_the_plan_each_time(fake_search):  # noqa: F811
    store.save_plan(saved_plan().model_dump(mode="json"), None)
    model = ScriptedChatModel(responses=[
        AIMessage("", tool_calls=[search_call("holds", 1)]), AIMessage(f"Hold it [{A}]."),
        AIMessage(f"As I said, hold it [{A}].")])
    answer_question("Do holds help?", llm=model, athlete=True, chat_id="c1")
    second = answer_question("Why?", llm=model, athlete=True, chat_id="c1")
    sent = model.seen[-1]
    assert isinstance(sent[0], SystemMessage) and "The athlete's saved plan (version 1)" in sent[0].text
    assert [m.text for m in sent if isinstance(m, HumanMessage)] == ["Do holds help?", "Why?"]
    assert second["check"]["passed"] and second["queries"] == []  # an earlier turn's source may be cited
    assert [c["title"] for c in qa.list_chats()] == ["Do holds help?"]
    assert [(q, r["answer"]) for q, r in qa.load_chat("c1")] == [
        ("Do holds help?", f"Hold it [{A}]."), ("Why?", f"As I said, hold it [{A}].")]
    assert qa.load_chat("other") == []


def test_search_cap_counts_per_question(fake_search):  # noqa: F811
    four = lambda: AIMessage("", tool_calls=[search_call(f"q{i}", i) for i in range(4)])
    model = ScriptedChatModel(responses=[four(), AIMessage("One."), four(), AIMessage("Two.")])
    for q in ("a", "b"):
        answer_question(q, llm=model, athlete=True, chat_id="c1")
    assert len(fake_search) == 8


def test_a_crash_in_a_tool_call_does_not_break_the_chat(fake_search):  # noqa: F811
    model = ScriptedChatModel(responses=[AIMessage("", tool_calls=[search_call("x", 7)])])
    with pytest.raises(IndexError):  # the script ends after the search: like a model error mid-answer
        answer_question("first", llm=model, athlete=True, chat_id="c1")
    graph = qa.build_graph(model, checkpointer=run.checkpointer())
    config = {"configurable": {"thread_id": "chat-c2"}}
    graph.update_state(config, {"messages": [HumanMessage("q"), AIMessage("", tool_calls=[search_call("x", 8)])]},
                       as_node="coach")
    again = ScriptedChatModel(responses=[AIMessage("Fine.")])
    assert answer_question("still there?", llm=again, athlete=True, chat_id="c2")["answer"] == "Fine."
    assert any(isinstance(m, ToolMessage) and m.tool_call_id == "call_8" for m in again.seen[0])


def test_an_empty_final_answer_is_asked_for_again(fake_search):  # noqa: F811
    model = ScriptedChatModel(responses=[AIMessage(""), AIMessage("Nothing to change.")])
    result = answer_question("anything", llm=model, athlete=True, chat_id="c1")
    assert result["answer"] == "Nothing to change." and len(qa.load_chat("c1")) == 1


def test_the_answer_and_steps_are_reported_as_they_come(fake_search):  # noqa: F811
    events = []
    model = ScriptedChatModel(responses=[AIMessage("", tool_calls=[search_call("x", 1)]), AIMessage("Done.")])
    with reporting(lambda kind, text: events.append((kind, text))):
        answer_question("q", llm=model, athlete=True)
    assert events == [("step", "searching the videos..."), ("text", "Done.")]


def test_chat_drafts_a_plan_change_and_code_saves_it_on_approval(data, monkeypatch, fake_search):  # noqa: F811
    """The planner graph runs, and pauses, inside a tool call of the checkpointed chat graph."""
    write_library(data)
    store.save_profile(profile(available_days=["mon", "tue", "wed", "fri"]))
    store.save_plan(saved_plan().model_dump(mode="json"), None)
    monkeypatch.setattr("src.planner.run.date", Mock(today=lambda: DEC))
    planner = ScriptedChatModel(responses=[call(
        "Reschedule", change_summary="Monday's lift to Tuesday.", needs_program_change=None, days=[
            {"date": str(DEC), "day_type": "rest", "sessions": []},
            {"date": str(DEC + timedelta(days=1)), "day_type": "lift", "sessions": [{"date": str(DEC), "index": 0}]}])])
    monkeypatch.setattr("src.planner.graph.get_llm", lambda role: planner)
    coach = ScriptedChatModel(responses=[
        call("propose_plan_change", action="reschedule", request="can't train Monday"), AIMessage("Your draft is ready.")])
    result = answer_question("I can't train Monday", llm=coach, athlete=True, chat_id="c1")
    assert result["plan"].status == "awaiting_approval" and result["plan"].summary == "Monday's lift to Tuesday."
    assert store.latest_version() == 1  # nothing saved yet
    assert "waiting for the athlete's decision" in coach.seen[-1][-1].content
    reopened = qa.load_chat("c1")[0][1]["plan"]
    assert reopened.status == "awaiting_approval"
    assert run.resume(reopened.thread_id, "approve").version == 2
    assert qa.load_chat("c1")[0][1]["plan"].status == "saved"
    assert [str(d.date) for d in store.current_plan()[1].weeks[0].days] == [str(DEC + timedelta(days=1))]


def test_plan_tool_gives_the_model_the_check_failures(monkeypatch):
    from src.planner.chat_tool import propose_plan_change
    failed = run.RunResult(thread_id="t", status="failed", failures=["2026-12-21: core circuit cites nothing"])
    monkeypatch.setattr("src.planner.run.start", Mock(return_value=failed))
    content, artifact = propose_plan_change.func("change", "add core")
    assert "core circuit cites nothing" in content and artifact is None


def test_import_ui():
    assert callable(importlib.import_module("ui.app").main)


def test_ui_chat_answers_and_opens_a_past_chat(monkeypatch, fake_search):  # noqa: F811
    testing = pytest.importorskip("streamlit.testing.v1")
    model = ScriptedChatModel(responses=[AIMessage("", tool_calls=[search_call("x", 1)]), AIMessage(f"Hold it [{A}].")])
    monkeypatch.setattr("src.llm.get_llm", lambda *a, **kw: model)
    app = testing.AppTest.from_file(str(Path(__file__).resolve().parents[1] / "ui/app.py")).run()
    assert not app.exception
    app.chat_input[0].set_value("Do holds help?").run()
    assert not app.exception and len(app.chat_message) == 2
    assert any("Hold it [1]" in m.value for m in app.markdown)
    next(b for b in app.button if b.label == "New chat").click().run()
    assert len(app.chat_message) == 0
    next(b for b in app.button if b.label == "Do holds help?").click().run()
    assert not app.exception and len(app.chat_message) == 2
