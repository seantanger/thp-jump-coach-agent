"""The athlete's profile, deficit and plan as the chat and Claude Desktop see them."""

import asyncio
from datetime import timedelta

import pytest
from mcp.server.mcpserver.exceptions import ToolError

from mcp_server.server import build_server
from src.coach.athlete_tools import my_deficit, my_profile, save_profile
from src.coach.context import plan_context
from src.deficit import diagnose
from src.planner import store
from src.planner.schema import Profile
from tests.planner_fixtures import C, DEC, day, profile, saved_plan, session, week, write_library

NEW = {"goal": "Dunk", "training_age_years": 1, "lifts": {"back_squat_lb": 185}, "days_per_week": 3,
       "available_days": ["mon", "wed", "fri"], "session_minutes": 60, "equipment": ["barbell"]}
WEEK2 = DEC + timedelta(weeks=1)
NEXT = WEEK2 + timedelta(weeks=1)


# --- profile ---------------------------------------------------------------------------


def test_a_profile_update_is_shown_first_and_keeps_everything_else():
    store.save_profile(profile(methods={"approach_vertical_in": "jump_and_reach"}))
    before = store.load_profile()
    changes = {"standing_vertical_in": 24.5, "lifts": {"power_clean_lb": 140}, "goal": None}  # null: left as it is
    out = save_profile.invoke({"changes": changes})
    assert out.startswith("NOT saved") and "- standing_vertical_in: 28.0 -> 24.5" in out and "goal" not in out
    assert store.load_profile() == before
    assert save_profile.invoke({"changes": changes, "confirmed": True}).startswith("Saved")
    assert store.load_profile() == before.model_copy(update={
        "standing_vertical_in": 24.5, "lifts": {"back_squat_lb": 315.0, "power_clean_lb": 140.0}})
    assert save_profile.invoke({"changes": changes, "confirmed": True}).startswith("Nothing to save")


def test_a_new_profile_lists_what_was_not_given():
    assert "no profile yet" in my_profile.invoke({})
    out = save_profile.invoke({"changes": NEW})
    assert "standing_vertical_in" in out.split("Not given")[1] and store.load_profile() is None
    save_profile.invoke({"changes": NEW, "confirmed": True})
    assert store.load_profile().goal == "Dunk" and '"goal": "Dunk"' in my_profile.invoke({})


@pytest.mark.parametrize("changes, error", [
    ({k: v for k, v in NEW.items() if k != "goal"}, "goal"), ({**NEW, "lifts": {"back_squat": 185}}, "_lb")])
def test_an_incomplete_or_bad_profile_is_refused(changes, error):
    with pytest.raises(ValueError, match=error):
        save_profile.invoke({"changes": changes, "confirmed": True})
    assert store.load_profile() is None


# --- deficit -----------------------------------------------------------------------------

BASE = dict(training_age_years=2, lifts={}, standing_vertical_in=None, approach_vertical_in=None,
            standing_reach_in=None, height_in=None, days_per_week=3, available_days=["mon", "wed", "fri"],
            session_minutes=60, equipment=[], goal="dunk", knee_pain=None)


@pytest.mark.parametrize("numbers, expected, primary", [
    (dict(bodyweight_lb=180, lifts={"back_squat_lb": 270}, standing_vertical_in=22, approach_vertical_in=32, rsi=1.9),
     {"strength": "ok", "elastic": "deficit", "technique": "ok", "power": "unknown"}, "elastic"),
    (dict(bodyweight_lb=180, lifts={"back_squat_lb": 405, "power_clean_lb": 185}),
     {"strength": "ok", "power": "deficit"}, "power"),
    (dict(bodyweight_lb=200, lifts={"back_squat_lb": 225, "power_clean_lb": 150}, rsi=2.0),
     {"strength": "deficit", "elastic": "watch"}, "strength"),
    (dict(standing_vertical_in=30, approach_vertical_in=33), {"technique": "deficit"}, "technique"),
    (dict(bodyweight_lb=190, lifts={"back_squat_lb": 400, "power_clean_lb": 300}, rsi=2.5), {"elastic": "deficit"},
     "elastic"),
    (dict(bodyweight_lb=130, lifts={"back_squat_lb": 200, "power_clean_lb": 150}, rsi=2.5), {"elastic": "ok"}, None)])
def test_deficit(numbers, expected, primary):
    d = diagnose(Profile(**{**BASE, **numbers}))
    assert {c.quality: c.status for c in d.checks}.items() >= expected.items()
    assert (d.primary and d.primary.quality) == primary


def test_my_deficit_works_without_the_videos_it_cites(data):
    write_library(data)  # none of the diagnosis's videos
    store.save_profile(profile())
    assert "not in this library" in my_deficit.invoke({})


# --- the plan in the chat ------------------------------------------------------------------


def test_plan_context_shows_the_week_that_holds_today():
    saved = (17, saved_plan())
    assert plan_context(None, DEC) == "# The athlete's saved plan\nNone yet."
    assert "First week (the plan starts 2026-12-21)" in plan_context(saved, DEC - timedelta(days=7))
    week1, week2 = plan_context(saved, DEC), plan_context(saved, DEC + timedelta(days=9))
    assert week1.index("pause squat") < week1.index("Next week, normal") < week1.index("belt squat")
    assert "pause squat" not in week2 and "- Tue 2026-12-29: rest" in week2 and "Sprint base (elastic)  <- now" in week2
    assert "Next week is not written yet." in week2
    assert "the written weeks ended 2027-01-03." in plan_context(saved, DEC + timedelta(days=20))


# --- Claude Desktop (MCP) ---------------------------------------------------------------------


@pytest.fixture
def server(data):
    write_library(data)
    store.save_profile(profile())
    s = build_server(today=WEEK2)

    def call(name, **args) -> str:
        return asyncio.run(s.call_tool(name, args)).content[0].text
    return call


def ref(on, n):
    return {"date": str(on), "index": n}


def move(to, *refs):
    return {"change_summary": "Monday's lift moves", "needs_program_change": None, "days": [
        {"date": str(WEEK2), "day_type": "rest", "sessions": []},
        {"date": str(to), "day_type": "lift", "sessions": list(refs)}]}


def test_mcp_reschedule_saves_only_on_approve(server):
    store.save_plan(saved_plan().model_dump(mode="json"), None)
    assert "[0] belt squat 4x5 @ 160 lb" in server("editable_plan")
    wed = WEEK2 + timedelta(days=2)
    with pytest.raises(ToolError, match=r"there is no session \[3\] on 2026-12-28"):
        server("submit_reschedule", reschedule=move(wed, ref(WEEK2, 0), ref(WEEK2, 3)))
    first, second = (server("submit_reschedule", reschedule=move(wed, ref(WEEK2, 0))).split()[1] for _ in range(2))
    assert store.latest_version() == 1
    assert server("approve_draft", draft_id=first) == "Saved as plan version 2."
    assert [d.date for d in store.current_plan()[1].weeks[1].days] == [wed]
    with pytest.raises(ToolError):  # made from version 1
        server("approve_draft", draft_id=second)
    assert store.latest_version() == 2


def test_mcp_change_may_cite_only_what_was_shown(server):
    store.save_plan(saved_plan().model_dump(mode="json"), None)
    new = "vidBBBBBBBB@60#0"
    change = {"change_summary": "lighter", "days": [day(WEEK2, sessions=[session(cites=(new,))]).model_dump(mode="json")]}
    with pytest.raises(ToolError, match="not a passage you were shown"):
        server("submit_change", change=change)
    server("read_around", video_id="vidBBBBBBBB", time="01:00")
    assert "Draft" in server("submit_change", change=change)


def test_mcp_new_plan_written_a_week_at_a_time(server):
    outline = saved_plan().model_dump(mode="json", include={"change_summary", "macrocycle", "mesocycles", "tendon_track"})
    outline["macrocycle"]["start"] = str(NEXT)
    outline["mesocycles"][0] |= {"start": str(NEXT + timedelta(days=1)), "end": str(NEXT + timedelta(days=27))}
    with pytest.raises(ToolError, match="not on the plan's start date"):
        server("start_plan", outline=outline)
    outline["mesocycles"][0]["start"] = str(NEXT)
    server("read_around", video_id="vidAAAAAAAA", time="01:35")
    with pytest.raises(ToolError, match="No plan is being written"):
        server("write_week", week=week(NEXT).model_dump(mode="json"))
    server("start_plan", outline=outline)
    weeks = [week(NEXT + timedelta(weeks=n), days=[day(NEXT + timedelta(weeks=n), sessions=[session(cites=(C,))])])
             for n in range(4)]
    for w in weeks[:3]:
        server("write_week", week=w.model_dump(mode="json"))
    with pytest.raises(ToolError, match="Write the first 4 week"):
        server("finish_plan")
    server("write_week", week=weeks[3].model_dump(mode="json"))
    out = server("finish_plan")
    assert "not saved yet" in out and store.latest_version() == 0
    assert server("approve_draft", draft_id=out.split()[1]) == "Saved as plan version 1."


def test_mcp_profile_needs_two_calls(server, data):
    (data / "athlete" / "profile.json").unlink()
    with pytest.raises(ToolError, match="goal"):
        server("save_profile", changes={"days_per_week": 3})
    assert server("save_profile", changes=NEW).startswith("NOT saved") and store.load_profile() is None
    assert server("save_profile", changes=NEW, confirmed=True).startswith("Saved")
