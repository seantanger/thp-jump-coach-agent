"""Planner graph: every action from its first model call to the saved version. Scripted model only."""

from datetime import timedelta

import pytest
from langchain_core.messages import AIMessage

from src.planner import run, store
from src.planner.edit import Reschedule, numbered_days
from src.planner.graph import next_weeks_due, reschedule_days
from src.planner.plan_checks import outline_problems, schedule_problems, week_problems
from src.planner.render import render_proposal
from src.planner.write import next_monday
from src.progress import reporting
from tests.planner_fixtures import C, C2, DEC, day, profile, saved_plan, session, week, write_library
from tests.test_graph import ScriptedChatModel

WEEK2 = DEC + timedelta(weeks=1)  # its Monday holds "belt squat"; the other days have no entry


@pytest.fixture(autouse=True)
def athlete(data):
    write_library(data)
    store.save_profile(profile())


def call(name, i="1", **args):
    return AIMessage("", tool_calls=[{"name": name, "args": args, "id": i}])


def read(video="vidAAAAAAAA", time="01:35", i="r"):
    return call("read_around", i, video_id=video, time=time, before=0, after=0)


def draft(summary="Strength first.", cites=(C,), start=None):
    """The writer's answer for a new plan starting on this Monday."""
    p = saved_plan().model_dump(mode="json", exclude={"profile_snapshot"})
    start = start or next_monday(DEC)
    p["change_summary"], p["macrocycle"]["start"] = summary, str(start)
    p["mesocycles"][0] |= {"start": str(start), "end": str(start + timedelta(days=27))}
    p["weeks"] = [week(start, days=[day(start, sessions=[session(cites=cites)])]).model_dump(mode="json")]
    return call("Draft", **p)


def ref(on, n):
    return {"date": str(on), "index": n}


def moves(summary, *days, program_change=None):
    return call("Reschedule", change_summary=summary, needs_program_change=program_change,
                days=[{"date": str(d), "day_type": "lift", "sessions": refs} for d, refs in days])


def save_base():
    return store.save_plan(saved_plan().model_dump(mode="json"), None)


def said(messages):
    return "\n".join(m.text if hasattr(m, "text") else m[1] for m in messages)


# --- new -----------------------------------------------------------------------------


def test_new_plan_is_researched_checked_revised_and_saved_only_on_approval():
    model = ScriptedChatModel(responses=[
        read(), AIMessage("Notes: squat first."), draft("one", cites=("notSHOWNxxx@1#0",)), draft("two"), draft("three")])
    steps = []
    with reporting(lambda kind, text: steps.append(text)):
        out = run.start("new", "dunk by March", llm=model, today=DEC)
    assert out.status == "awaiting_approval" and out.summary == "two" and out.version == 1
    assert "dunk by March" in said(model.seen[0]) and "Squat Basics part 2" in said(model.seen[2])
    assert "cite notSHOWNxxx@1#0 is not a passage you were shown" in said(model.seen[3])
    assert any(s.startswith("checks failed (1)") for s in steps) and store.latest_version() == 0
    out = run.resume(out.thread_id, "revise", "only 3 days", llm=model)
    assert out.summary == "three" and "The athlete asked: only 3 days" in said(model.seen[4])
    assert "notSHOWN" not in said(model.seen[4])
    assert run.load(out.thread_id).status == "awaiting_approval"
    done = run.resume(out.thread_id, "approve", llm=model)
    assert (done.status, done.version, store.latest_version()) == ("saved", 1, 1)
    assert store.load_program().based_on is None


def test_a_passage_never_shown_cannot_be_cited_even_if_it_exists():
    model = ScriptedChatModel(responses=[read(), AIMessage("n"), *[draft(cites=(C2,))] * 3])
    out = run.start("new", llm=model, today=DEC)
    assert out.status == "failed" and len(model.seen) == 5 and store.latest_version() == 0
    assert "vidBBBBBBBB@0#1" in out.failures[0]
    assert "cite" in render_proposal(out, full=True) and "vidBBBBBBBB" not in render_proposal(out)


def test_an_answer_in_words_or_that_does_not_validate_is_asked_for_again():
    model = ScriptedChatModel(responses=[read(), AIMessage("n"), AIMessage("Here is your plan: squat."), draft()])
    assert run.start("new", llm=model, today=DEC).status == "awaiting_approval"
    assert "answer by calling Draft" in said(model.seen[3])
    model = ScriptedChatModel(responses=[read(), AIMessage("n"), call("Draft", weeks="none"), draft()])
    assert run.start("new", llm=model, today=DEC).status == "awaiting_approval"


def test_reject_needs_profile_and_needs_plan(data):
    model = ScriptedChatModel(responses=[read(), AIMessage("n"), draft()])
    out = run.start("new", llm=model, today=DEC)
    assert run.resume(out.thread_id, "reject", llm=model).status == "rejected" and store.latest_version() == 0
    for action in ("next_weeks", "change", "reschedule"):
        assert run.start(action, "x", llm=model, today=DEC).status == "needs_plan"
    (data / "athlete" / "profile.json").unlink()
    assert run.start("new", llm=model, today=DEC).status == "needs_profile"


def test_a_draft_of_an_older_version_is_not_saved():
    base = save_base()
    model = ScriptedChatModel(responses=[moves("m", (DEC, []), (DEC + timedelta(days=1), [ref(DEC, 0)]))])
    out = run.start("reschedule", "x", llm=model, today=DEC)
    store.save_plan(saved_plan().model_dump(mode="json"), base)
    assert run.resume(out.thread_id, "approve", llm=model).status == "stale" and store.latest_version() == 2


# --- next weeks ------------------------------------------------------------------------


def test_due_weeks_end_with_the_phase():
    p = saved_plan()  # one 4-week phase, 2 weeks written

    def due(*weeks):
        return [{"start": str(DEC + timedelta(weeks=w)), "mesocycle_index": 0} for w in weeks]
    assert next_weeks_due(p, DEC) == due(2, 3)
    assert next_weeks_due(p, DEC + timedelta(weeks=3)) == due(3)  # the week before is past: skipped
    assert next_weeks_due(p, DEC + timedelta(weeks=4)) == []


def test_next_weeks_keep_the_plan_and_add_exactly_the_due_weeks():
    save_base()

    def answer(summary, *ns):
        return call("NextWeeks", change_summary=summary, weeks=[week(DEC + timedelta(weeks=n), days=[
            day(DEC + timedelta(weeks=n))]).model_dump(mode="json") for n in ns])
    model = ScriptedChatModel(responses=[read(), AIMessage("n"), answer("one", 2), answer("two", 2, 3)])
    out = run.start("next_weeks", llm=model, today=DEC)
    assert out.summary == "two" and out.version == 2
    assert "Sprint base (elastic), 2027-01-04 to 2027-01-17" in said(model.seen[0])
    assert "write exactly these weeks (start, mesocycle_index): 2027-01-04, 0; 2027-01-11, 0" in said(model.seen[3])
    run.resume(out.thread_id, "approve", llm=model)
    new = store.load_program()
    assert new.based_on == 1 and new.weeks[:2] == saved_plan().weeks and new.mesocycles == saved_plan().mesocycles
    assert [str(w.start) for w in new.weeks[2:]] == ["2027-01-04", "2027-01-11"]
    assert run.start("next_weeks", llm=model, today=DEC).status == "plan_complete"


# --- change ------------------------------------------------------------------------------


def days_answer(summary, *days):
    return call("PlanChange", change_summary=summary, days=[d.model_dump(mode="json") for d in days])


def test_change_edits_only_days_from_this_week_on_and_reads_sources_when_asked():
    save_base()
    past, monday, sunday = day(DEC, sessions=[]), day(WEEK2, sessions=[]), day(WEEK2 + timedelta(days=1))
    model = ScriptedChatModel(responses=[
        days_answer("one", past), call("NeedSources", why="pain rules"), read("vidBBBBBBBB", "00:00"),
        days_answer("two", monday, day(WEEK2 + timedelta(days=1), sessions=[session(cites=(C2,))]))])
    out = run.start("change", "knee hurts", llm=model, today=WEEK2)
    assert out.status == "awaiting_approval" and out.summary == "two"
    first, retry = said(model.seen[0]), said(model.seen[1])
    assert "knee hurts" in first and "Squat Basics" not in first  # no library until it asks
    assert "2026-12-21 is not a day of the weeks you may change" in retry
    assert "[vidAAAAAAAA@95#0] 01:35 Squat Basics" in said(model.seen[2])
    run.resume(out.thread_id, "approve", llm=model)
    weeks = store.current_plan()[1].weeks
    assert weeks[0] == saved_plan().weeks[0]
    assert [d.date for d in weeks[1].days] == [sunday.date]  # the cleared Monday is gone


def test_change_needs_weeks_from_this_week_on():
    save_base()
    assert run.start("change", "x", llm=object(), today=DEC + timedelta(weeks=2)).status == "no_weeks"


# --- reschedule -----------------------------------------------------------------------------


def test_reschedule_moves_sessions_by_reference_and_catches_a_copy():
    save_base()
    tue = WEEK2 + timedelta(days=1)
    model = ScriptedChatModel(responses=[
        moves("copied", (tue, [ref(WEEK2, 0)])),
        moves("bad ref", (WEEK2, []), (tue, [ref(WEEK2, 0), ref(WEEK2, 5)])),
        moves("Monday's lift to Tuesday", (WEEK2, []), (tue, [ref(WEEK2, 0)]))])
    out = run.start("reschedule", "can't train Monday", llm=model, today=WEEK2)
    assert out.summary == "Monday's lift to Tuesday"
    assert "[0] belt squat 4x5 @ 160 lb" in said(model.seen[0]) and "pause squat" not in said(model.seen[0])
    assert "belt squat is now in the plan 1 more time(s)" in said(model.seen[1])
    assert "there is no session [5] on 2026-12-28" in said(model.seen[2])
    run.resume(out.thread_id, "approve", llm=model)
    moved = store.current_plan()[1].weeks[1].days
    assert [d.date for d in moved] == [tue] and moved[0].sessions == saved_plan().weeks[1].days[0].sessions


def test_reschedule_hands_over_to_change_when_sessions_must_change():
    save_base()
    model = ScriptedChatModel(responses=[
        moves("", program_change="knee pain: lighten squats"),
        days_answer("lighter squats", day(WEEK2, sessions=[session("belt squat", 3, 5, ("lb", 120.0))]))])
    out = run.start("reschedule", "knee hurts, can't train Monday", llm=model, today=WEEK2)
    assert out.summary == "lighter squats" and [c.path for c in out.changes]


def test_numbered_days_lists_every_date_and_references_are_checked():
    weeks = saved_plan().model_dump(mode="json")["weeks"]
    lines = numbered_days(weeks[1:]).splitlines()
    assert lines[0].startswith("2026-12-28 Mon: (lift) [0] belt squat 4x5") and lines[1] == "2026-12-29 Tue: rest"
    assert len(lines) == 7
    out = Reschedule.model_validate({"change_summary": "s", "needs_program_change": None, "days": [
        {"date": str(WEEK2), "day_type": "rest", "sessions": [ref(WEEK2, 4)]}]})
    assert reschedule_days(weeks, out)[1] == [f"{WEEK2}: there is no session [4] on {WEEK2}"]


# --- checks -----------------------------------------------------------------------------------


def test_schedule_checks_only_what_differs_from_the_saved_plan():
    p, sunday = saved_plan(), DEC + timedelta(days=6)
    fewer = profile(days_per_week=1, available_days=["tue"])
    assert schedule_problems(p, fewer, base=p) == []  # approved before the schedule changed
    assert len(schedule_problems(p, fewer)) == 2
    p.weeks[0].days.append(day(sunday, sessions=[session("Rest")]))
    problems = "\n".join(schedule_problems(p, profile(), base=saved_plan()))
    assert "is not a session" in problems and "(sun): not an available day" in problems


def test_outline_and_week_checks():
    p = saved_plan()
    assert outline_problems(p) == [] and week_problems(p.weeks[0], p.mesocycles) == []
    p.mesocycles.append(p.mesocycles[0].model_copy(update={"index": 2, "start": DEC + timedelta(days=30),
                                                           "end": DEC + timedelta(days=50)}))
    assert len(outline_problems(p)) == 2  # the number, and the gap
    late = week(DEC + timedelta(days=1), mesocycle_index=7)
    assert len(week_problems(late, p.mesocycles)) == 2


def test_an_unknown_action_or_missing_request_is_refused():
    for args in (("edit",), ("change",)):
        with pytest.raises(ValueError):
            run.start(*args)
