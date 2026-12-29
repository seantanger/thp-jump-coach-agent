"""Code checks on every plan draft: citations, the schedule, and the shape of an outline and its weeks. Each returns
sentences the writer can act on; [] means it passes."""

from __future__ import annotations

from datetime import timedelta

from src.planner.schema import WEEKDAYS, Plan, Profile, Week, cites_in

PLACEHOLDERS = {"rest", "rest day", "off", "day off"}  # not exercises: light work (isometrics, core) is real


def plan_cites(plan: Plan) -> set[str]:
    return cites_in(plan.model_dump(mode="json", exclude={"profile_snapshot"}))


def cite_problems(plan: Plan, allowed: set[str]) -> list[str]:
    """Citations of anything but `allowed` (passages shown in this run, the saved plan's sources, the diagnosis), and
    sessions that cite nothing."""
    return [f"cite {c} is not a passage you were shown or one of the plan's sources: cite only those"
            for c in sorted(plan_cites(plan) - allowed)] + [
        f"{d.date}: {s.exercise} cites nothing" for w in plan.weeks for d in w.days for s in d.sessions if not s.cites]


def schedule_problems(plan: Plan, profile: Profile, base: Plan | None = None) -> list[str]:
    """Too many training days, days they can't train, placeholder sessions. Days as `base` (the saved plan) has them
    were approved before, and the athlete's schedule may have changed since: only what differs is checked."""
    before = {d.date: d for w in base.weeks for d in w.days} if base else {}
    out = []
    for w in plan.weeks:
        days = [d for d in w.days if d.sessions]
        changed = [d for d in days if d != before.get(d.date)]
        out += [f'{d.date}: a session named "{s.exercise}" is not a session: clear a day by giving it no sessions'
                for d in changed for s in d.sessions if s.exercise.strip().lower() in PLACEHOLDERS]
        if changed and len(days) > profile.days_per_week:
            out.append(f"week of {w.start}: {len(days)} training days, athlete has {profile.days_per_week}")
        out += [f"{d.date} ({WEEKDAYS[d.date.weekday()]}): not an available day" for d in changed
                if WEEKDAYS[d.date.weekday()] not in profile.available_days]
    return out


def outline_problems(p) -> list[str]:
    """A plan's (or an Outline's) phases: numbered from 0, each starting the day after the last one ends, the first on
    the plan's start date."""
    ms = p.mesocycles
    if not ms:
        return ["the plan has no mesocycles"]
    out = []
    if [m.index for m in ms] != list(range(len(ms))):
        out.append(f"mesocycle indexes must count up from 0: {[m.index for m in ms]}")
    if ms[0].start != p.macrocycle.start:
        out.append(f"the first mesocycle starts {ms[0].start}, not on the plan's start date {p.macrocycle.start}")
    out += [f"mesocycle {m.index} ends {m.end}, before it starts ({m.start})" for m in ms if m.end < m.start]
    out += [f"mesocycle {b.index} starts {b.start}: it must start the day after mesocycle {a.index} ends ({a.end})"
            for a, b in zip(ms, ms[1:]) if b.start != a.end + timedelta(days=1)]
    return out


def week_problems(w: Week, mesocycles) -> list[str]:
    """One week against the outline: a Monday start, a phase that exists and holds it, days inside the week."""
    out = [] if w.start.weekday() == 0 else [f"week {w.start} is a {w.start:%A}: weeks start on a Monday"]
    m = next((m for m in mesocycles if m.index == w.mesocycle_index), None)
    if m is None:
        out.append(f"week {w.start}: mesocycle_index {w.mesocycle_index} is not one of the plan's "
                   f"({', '.join(str(m.index) for m in mesocycles)})")
    elif not m.start <= w.start <= m.end:
        out.append(f"week {w.start} is outside mesocycle {m.index} ({m.start} to {m.end})")
    return out + [f"{d.date} is not in the week of {w.start}" for d in w.days
                  if not w.start <= d.date <= w.start + timedelta(days=6)]
