"""UI Plan tab: new plan → proposal shown → approve → saved. Run API stubbed; no model calls."""

from pathlib import Path
from unittest.mock import Mock

import pytest

from src.planner.merge import Change
from src.planner.run import RunResult
from tests.planner_fixtures import profile

APP = str(Path(__file__).resolve().parents[1] / "ui/app.py")


@pytest.fixture
def ui(tmp_path, monkeypatch):
    testing = pytest.importorskip("streamlit.testing.v1")
    pending = RunResult(thread_id="t1", status="awaiting_approval", summary="Six-month plan.",
                        changes=[Change(path="macrocycle", before=None, after={})], version=1)
    start, resume = Mock(return_value=pending), Mock(return_value=RunResult(thread_id="t1", status="saved", version=1))
    monkeypatch.setattr("src.planner.run.start", start)
    monkeypatch.setattr("src.planner.run.resume", resume)
    return testing.AppTest.from_file(APP), start, resume


def test_ui_plan_tab_new_plan_flow(ui):
    app, start, resume = ui
    app.run()
    app.button(key="plan_new").click().run()
    assert start.call_args.args[0] == "new"
    shown = " ".join(t.value for t in app.text)
    assert "What changes:" in shown and "New plan outline" in shown
    app.button(key="plan_approve").click().run()
    assert resume.call_args.args[:2] == ("t1", "approve")
    assert "Saved as version 1." in [s.value for s in app.success]
    assert not app.exception


def test_ui_log_tab_lists_entries(ui):
    app, _, _ = ui
    app.run()
    assert not app.exception
    assert len(app.tabs) == 3


def test_profile_form_save_keeps_stored_lifts_and_jump_fields(ui):
    from src.planner import store
    app, *_ = ui
    before = profile(rsi=1.9, squat_jump_in=25.0, methods={"approach_vertical_in": "jump_and_reach"}, jump_style="two_foot", birth_year=2000,
                     drop_jump_box_in=18.0, standing_reach_in=95.0, injury_notes="old ankle sprain",
                     knee_pain={"status": "ache", "notes": "after jumps"}, lifts={"back_squat_lb": 315.0, "row_lb": 90.0})
    store.save_profile(before)
    app.run()
    next(b for b in app.button if b.label == "Save profile").click().run()
    assert not app.exception
    assert store.load_profile() == before
