"""Training log: append-only store, the tools, and what the chat and Planner see."""

from datetime import date, timedelta

import pytest
from langchain_core.messages import AIMessage

from src.coach.qa import answer_question
from src.planner.log import add_entry, load_log, log_since, log_workout, read_log
from tests.test_graph import ScriptedChatModel
from tests.test_qa import fake_search  # noqa: F401 - fixture


def test_entries_are_appended_and_sorted_by_date():
    add_entry("2026-11-16", "squat 4x9 at 160", knee_pain=2)
    add_entry("2026-11-14", "15 max jumps")
    rows = load_log()
    assert [r["date"] for r in rows] == ["2026-11-14", "2026-11-16"] and rows[1]["knee_pain"] == 2


@pytest.mark.parametrize("day,pain", [("Saturday", None), ("2026-11-14", 11)])
def test_bad_entries_are_rejected(day, pain):
    with pytest.raises(ValueError):
        add_entry(day, "x", pain)
    assert load_log() == []


def test_the_same_entry_twice_is_stored_once():
    add_entry("2026-11-19", "core circuit, felt fine")
    add_entry("2026-11-19", "core circuit, felt fine ")
    assert len(load_log()) == 1


def test_log_since_leaves_out_older_entries():
    add_entry("2026-11-01", "day one")
    add_entry("2026-11-12", "day twelve", knee_pain=2)
    assert log_since(date(2026, 11, 2)) == "- 2026-11-12: day twelve (knee 2/10)"


def test_a_day_with_entries_is_shown_before_anything_is_added():
    log_workout.invoke({"day": "2026-11-14", "text": "Squats 4x6 at 185.", "knee_pain": 2})
    again = log_workout.invoke({"day": "2026-11-14", "text": "Did 185 for 4x6 on squat."})
    assert again.startswith("NOT saved") and "Squats 4x6 at 185. (knee 2/10)" in again and len(load_log()) == 1
    log_workout.invoke({"day": "2026-11-14", "text": "Knee fine in the evening.", "add_to_day": True})
    assert len(load_log()) == 2


def test_a_future_day_is_not_logged():
    with pytest.raises(ValueError, match="after today"):
        log_workout.invoke({"day": str(date.today() + timedelta(days=1)), "text": "squats"})


def test_tools_write_and_read_back():
    assert "Logged 2026-11-14" in log_workout.invoke({"day": "2026-11-14", "text": "knee ache after jumps", "knee_pain": 2})
    add_entry("2026-11-09", "clean 135")
    assert "2026-11-09" in read_log.invoke({}) and "knee 2/10" in read_log.invoke({})
    assert "2026-11-09" not in read_log.invoke({"since": "2026-11-10"})


def test_chat_can_log_a_report(fake_search):  # noqa: F811
    call = AIMessage("", tool_calls=[{"name": "log_workout", "id": "1",
                                      "args": {"day": "2026-11-18", "text": "squat 4x9 at 160"}}])
    model = ScriptedChatModel(responses=[call, AIMessage("Logged your squats.")])
    result = answer_question("I squatted 4x9 at 160", llm=model, athlete=True)
    assert load_log()[0]["text"] == "squat 4x9 at 160" and result["check"]["passed"]
    assert {"log_workout", "read_log"} <= set(model.bound_tools)


def test_placeholder_or_tiny_entries_are_rejected():
    for text in ("placeholder", "ok", "Placeholder for the question"):
        with pytest.raises(ValueError, match="actually did"):
            add_entry("2026-11-19", text)
    assert load_log() == []
