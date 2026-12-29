"""The chat's tools for one athlete's own data: profile, deficit, log, and plan drafts."""

from __future__ import annotations

import json
from datetime import date
from typing import get_args

from langchain_core.tools import tool

from src.deficit import diagnose
from src.kb.evidence import chunks_by_id, covering
from src.planner import store
from src.planner.chat_tool import propose_plan_change
from src.planner.log import log_workout, read_log
from src.planner.schema import Profile, ProfileChanges
from src.tools import as_result, retrieval_config


@tool
def my_profile() -> str:
    """The athlete's profile: goal, numbers (lifts in lb, jumps in inches and how each was measured), schedule,
    equipment, knee pain and injury notes, one- or two-foot takeoff, birth year and age."""
    profile = store.load_profile()
    if profile is None:
        return "This athlete has no profile yet."
    body = profile.model_dump(mode="json")
    if profile.birth_year:
        body["age_this_year"] = date.today().year - profile.birth_year
    return json.dumps(body, indent=1)


@tool(response_format="content_and_artifact")
def my_deficit() -> tuple[str, list[dict]]:
    """The athlete's deficit worked out in code from their numbers with THP's thresholds: each quality as deficit / ok /
    watch / unknown with the numbers behind it, the tests that would settle an unknown, and the library passages each
    threshold comes from."""
    profile = store.load_profile()
    if profile is None:
        return "This athlete has no profile yet, so no numbers to check.", []
    d, shown = diagnose(profile), {}
    lines = [f"Primary deficit: {d.primary.quality if d.primary else 'none found'} (first deficit in the order health, "
             "strength, power, velocity, elastic, eccentric, technique)"]
    for c in d.checks:
        ids = covering(c.cites)
        shown |= dict.fromkeys(ids)
        lines.append(f"- {c.quality}: {c.status}. {c.finding}" + (f"; tests: {', '.join(c.tests)}" if c.tests else "")
                     + f". Sources: {' '.join(f'[{i}]' for i in ids) or 'not in this library'}")
    chunks = chunks_by_id(retrieval_config()["method"])
    return "\n".join(lines), [as_result(chunks[i]) for i in shown]


def merge_profile(old: Profile | None, changes: ProfileChanges) -> Profile:
    """The old profile (None: a new one) with the changes in it. lifts and methods merge by key; the rest replace."""
    body = old.model_dump() if old else {
        n: None for n, f in Profile.model_fields.items() if f.is_required() and type(None) in get_args(f.annotation)}
    new = changes.model_dump(exclude_none=True)
    return Profile.model_validate({**body, **new, **{
        k: {**body.get(k, {}), **new[k]} for k in ("lifts", "methods") if k in new}})


@tool
def save_profile(changes: ProfileChanges, confirmed: bool = False) -> str:
    """Create or update the athlete's profile with what they tell you about themselves: goal, lifts, jumps, schedule,
    equipment, takeoff, knee pain, injuries. It does not change the plan.

    Two calls. First without confirmed: nothing is saved and you get what would change. Show the athlete that and ask.
    Only when they say yes, call again with the same changes and confirmed=true.

    Send only what they gave you, never a guess; everything left out stays as it is. For a new profile, ask first for:
    goal, training age, lifts, standing and approach vertical, standing reach, height, bodyweight, days per week and
    which days, minutes per session, equipment, takeoff, knee pain. They may not know every number.

    Args:
        changes: pounds, inches, years. lifts are current one-rep maxes (not a workout's weight), e.g.
            {"back_squat_lb": 225}, merged with the saved ones. With a new jump height, send how it was measured in
            methods if they said. available_days and equipment replace the whole list.
        confirmed: true only after you showed the athlete these changes and they said yes.
    """
    old = store.load_profile()
    new = merge_profile(old, changes)
    before, after = (p.model_dump(mode="json") if p else {} for p in (old, new))

    def shown(v) -> str:
        return "not set" if v is None else json.dumps(v)
    diff = "\n".join(f"- {k}: {shown(before.get(k))} -> {shown(v)}" for k, v in after.items()
                     if v != before.get(k) and (v or before.get(k)))  # empty to empty is no change
    if not diff:
        return "Nothing to save: the profile already says that."
    if not confirmed:
        missing = [k for k, v in after.items() if v is None]
        return (f"NOT saved yet. Show the athlete these changes and ask if they are right:\n{diff}"
                + (f"\nNot given (ask if they know them): {', '.join(missing)}" if old is None and missing else ""))
    store.save_profile(new)
    return f"Saved to the profile:\n{diff}\nThe saved plan has not changed."


ATHLETE_TOOLS = [my_profile, my_deficit, read_log, log_workout, save_profile, propose_plan_change]
