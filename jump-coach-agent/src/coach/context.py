"""The saved plan as background for every chat answer, so plan questions need no tool call."""

from __future__ import annotations

from datetime import date, timedelta

from src.planner import store
from src.planner.edit import dose
from src.planner.schema import Plan


def athlete_context(today: date | None = None) -> str:
    """Read on every model call, so a plan approved mid-chat is in the next answer."""
    today = today or date.today()
    return f"Today is {today:%A} {today}.\n\n{plan_context(store.current_plan(), today)}"


def plan_context(saved: tuple[int, Plan] | None, today: date) -> str:
    """The plan's outline, and day by day the week that holds today (or the first week, before the plan starts) and the
    week after it, if written."""
    if saved is None:
        return "# The athlete's saved plan\nNone yet."
    version, p = saved
    lines = [f"# The athlete's saved plan (version {version})", p.change_summary, "", "Phases:"]
    lines += [f"- {m.start} to {m.end}: {m.name} ({m.emphasis})" + ("  <- now" if m.start <= today <= m.end else "")
              for m in p.mesocycles]
    if p.tendon_track:
        lines.append(f"Knee track: {p.tendon_track.stage_id}; gate to the next stage: {p.tendon_track.gate_to_next}")
    if not p.weeks:
        return "\n".join([*lines, "", "No weeks written day by day yet."])
    end = p.weeks[-1].start + timedelta(days=6)
    week = next((w for w in p.weeks if w.start <= today <= w.start + timedelta(days=6)),
                p.weeks[0] if today < p.weeks[0].start else None)
    lines += ["", f"Weeks written day by day: {p.weeks[0].start} to {end}."]
    if week is None:
        return "\n".join([*lines, "No week is written for today" + (
            f": the written weeks ended {end}." if today > end else " (a skipped week).")])
    following = next((w for w in p.weeks if w.start == week.start + timedelta(weeks=1)), None)
    for w, name in ((week, "This week" if week.start <= today else f"First week (the plan starts {week.start})"),
                    (following, "Next week")):
        if w is None:
            lines += ["", "Next week is not written yet."]
            continue
        lines += ["", f"{name}, {w.kind}, volume x{w.volume_modifier:g}:"]
        days = {d.date: d for d in w.days if d.sessions}
        for on in (w.start + timedelta(days=i) for i in range(7)):  # a date with no entry is a rest day
            lines.append(f"- {on:%a} {on}: " + (f"({days[on].day_type}) " + "; ".join(
                dose(s) + (f" ({s.notes})" if s.notes else "") for s in days[on].sessions) if on in days else "rest"))
    return "\n".join(lines)
