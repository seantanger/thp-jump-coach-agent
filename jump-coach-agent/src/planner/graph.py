"""Planner graph: draft a plan or a change to it, check it in code, pause for the athlete, save on approval.

    new, next_weeks:  context -> research -> write -> check -> approve -> save
    change:           context -> change -> check -> approve -> save
    reschedule:       context -> reschedule -> check -> approve -> save   (or -> change, when sessions must change)

- new: a whole outline and the first phase's weeks, written from what the research read.
- next_weeks keeps the saved outline and writes the rest of the phase after the last written week, at most 4.
- change edits days from this week on; reschedule only moves, drops or combines sessions as written: the model returns
  references to them and code builds the days, so no session can change.
A failed check goes back to the writer, at most MAX_RETRIES times. The run pauses at approve for {"decision": "approve"
| "reject" | "revise", "comment": ...}; revise goes back to the writer with the comment. Nothing is saved before that.
"""

from __future__ import annotations

import json
import time
from collections import Counter
from datetime import date, timedelta
from typing import TypedDict

from langgraph.graph import END, START, StateGraph
from langgraph.types import interrupt

from src.kb.evidence import passages, source_index
from src.llm import get_llm
from src.planner import store
from src.planner.edit import Reschedule, change_plan, numbered_days, reschedule_plan
from src.planner.log import log_since
from src.planner.plan_checks import cite_problems, outline_problems, plan_cites, schedule_problems, week_problems
from src.planner.schema import Plan, Profile
from src.planner.write import diagnosis_cites, next_monday, research, write_plan, write_weeks
from src.progress import report
from src.trace import Tracer

MAX_RETRIES = 2
EDITS = ("change", "reschedule")
OUTLINE = ("change_summary", "macrocycle", "mesocycles", "tendon_track")


class PlanState(TypedDict, total=False):
    action: str          # new | next_weeks | change | reschedule (becomes change when it needs one)
    today: str           # ISO date; plain JSON values keep checkpoints simple
    request: str | None  # the athlete's words
    profile: dict
    notes: str           # the researcher's notes
    shown: list[str]     # chunk ids the library tools showed in this run
    program: dict        # the latest draft (Plan)
    failures: list[str]
    comment: str | None  # the athlete's last revise request
    attempts: int        # failed checks since the last draft the athlete saw
    based_on: int        # edits: the saved version they start from
    base: dict           # edits: that version's plan
    due: list[dict]      # next_weeks: the weeks to write, [{"start", "mesocycle_index"}]
    changed: list[dict] | None  # change, reschedule: the days the writer returned
    ref_errors: list[str]       # reschedule: session references that point at nothing
    version: int         # the saved version
    status: str          # planning | awaiting_approval | approved | saved | rejected | failed | stale | needs_profile |
                         # needs_plan | plan_complete (every phase written or past) | no_weeks (none from this week on)


def next_weeks_due(p: Plan, today: date) -> list[dict]:
    """The weeks after the last written one, or from this week if those are past (missed weeks stay unwritten), to the
    end of that phase, at most 4; [] once every phase is written or past."""
    start = max(p.weeks[-1].start + timedelta(weeks=1) if p.weeks else p.macrocycle.start,
                today - timedelta(days=today.weekday()))
    meso = next((m for m in p.mesocycles if m.start <= start <= m.end), None)
    if meso is None:
        return []
    n = min(4, ((meso.end - start).days + 7) // 7)
    return [{"start": (start + timedelta(weeks=i)).isoformat(), "mesocycle_index": meso.index} for i in range(n)]


def build_plan_graph(llm=None, tracer: Tracer | None = None, checkpointer=None):
    llm = llm or get_llm("planner")
    tracer = tracer or Tracer()

    def context(s: PlanState) -> dict:
        profile = store.load_profile()
        out = start_state(s["action"], date.fromisoformat(s["today"])) if profile else {"status": "needs_profile"}
        tracer.log("context", action=s["action"], request=s.get("request"), status=out["status"])
        return out

    def research_node(s: PlanState) -> dict:
        request = s.get("request")
        if s.get("due"):  # research this phase of the saved plan
            m = next(m for m in s["base"]["mesocycles"] if m["index"] == s["due"][0]["mesocycle_index"])
            request = (f"The next weeks of the athlete's saved plan: {m['name']} ({m['emphasis']}), "
                       f"{s['due'][0]['start']} to {m['end']}. Goal: {m['goal']}." + (f" {request}" if request else ""))
        report("researching the library...")
        notes, shown, used = research(llm, Profile.model_validate(s["profile"]), request)
        report(f"research done: {len(shown)} passages read")
        tracer.log("research", passages=len(shown), **used)
        return {"notes": notes, "shown": sorted(shown)}

    def write(s: PlanState) -> dict:
        source = (f"# The athlete's request\n{s['request']}\n\n" if s.get("request") else "") + \
            f"# Researcher's notes\n{s['notes']}\n\n# Library passages\n{passages(s['shown'])}"
        base, due, profile = s.get("base"), s.get("due"), Profile.model_validate(s["profile"])
        if due:
            since = date.fromisoformat(base["weeks"][0]["start"] if base["weeks"] else base["macrocycle"]["start"])
            source = (f"# The saved plan (version {s['based_on']})\n{json.dumps({k: base[k] for k in OUTLINE})}\n\n"
                      f"# Its written weeks\n{json.dumps(base['weeks'])}\n\n"
                      f"# Training log since the plan started\n{log_since(since)}\n\n# Write these weeks\n"
                      + "\n".join(f"- {w['start']}, mesocycle_index {w['mesocycle_index']}" for w in due)
                      + f"\n\n{source}")
        if draft := s.get("program"):  # a retry or a revise: the writer changes its last draft
            draft = {k: v for k, v in draft.items() if k != "profile_snapshot"}
            if due:  # only the new weeks are the writer's
                draft = {"change_summary": draft["change_summary"], "weeks": draft["weeks"][len(base["weeks"]):]}
            source += _again("draft", draft, s)
        if due:
            report(f"writing the weeks from {due[0]['start']}...")
            out, used = write_weeks(llm, profile, source, date.fromisoformat(due[0]["start"]))
            program = {**base, "change_summary": out.change_summary, "profile_snapshot": s["profile"],
                       "weeks": base["weeks"] + [w.model_dump(mode="json") for w in out.weeks]}
        else:
            report("writing the plan...")
            out, used = write_plan(llm, profile, source, next_monday(date.fromisoformat(s["today"])))
            program = out.model_dump(mode="json")
        tracer.log("write", **used)
        return {"program": program, "failures": []}

    def change(s: PlanState) -> dict:
        base, today = s["base"], date.fromisoformat(s["today"])
        source = (f"# The athlete's request\n{s['request']}\n\n# Today\n{s['today']}\n\n"
                  f"# The saved plan (version {s['based_on']})\n{json.dumps({k: base[k] for k in OUTLINE})}\n\n"
                  f"# Recent changes (why days were moved or cleared; keep to them)\n{store.recent_changes(today)}\n\n"
                  f"# Its weeks from this week on (you may change these)\n{json.dumps(editable_weeks(s))}\n\n"
                  f"# Training log, last 4 weeks\n{log_since(today - timedelta(days=28))}")
        if s.get("changed") is not None:
            source += _again("change", s["changed"], s)
        report("changing the plan...")
        out, shown, used = change_plan(llm, Profile.model_validate(s["profile"]), source,
                                       source_index(plan_cites(Plan.model_validate(base))))
        report(f"changed {len(out.days)} day(s)")
        tracer.log("change", days=len(out.days), passages=len(shown), **used)
        return {**edited(s, {d.date.isoformat(): d.model_dump(mode="json") for d in out.days}, out.change_summary),
                "shown": sorted({*s.get("shown", []), *shown}), "failures": []}

    def reschedule(s: PlanState) -> dict:
        p, today, weeks = s["profile"], date.fromisoformat(s["today"]), editable_weeks(s)
        source = (f"# The athlete's request\n{s['request']}\n\n# Today\n{today} ({today:%A})\n\n"
                  f"# Their schedule\ndays_per_week {p['days_per_week']}, available_days "
                  f"{', '.join(p['available_days'])}, session_minutes {p['session_minutes']}\n\n"
                  f"# Recent changes\n{store.recent_changes(today)}\n\n"
                  f"# The plan from this week on\n{numbered_days(weeks)}")
        if s.get("changed") is not None:
            source += _again("reschedule", s["changed"], s)
        report("rescheduling...")
        out, used = reschedule_plan(llm, source)
        tracer.log("reschedule", needs_program_change=out.needs_program_change, **used)
        if out.needs_program_change:
            report(f"needs a program change: {out.needs_program_change}")
            return {"action": "change", "changed": None, "failures": []}
        days, errors = reschedule_days(weeks, out)
        return {**edited(s, days, out.change_summary), "ref_errors": errors, "failures": []}

    def check(s: PlanState) -> dict:
        t = time.monotonic()
        failures = plan_failures(s)
        attempts = s.get("attempts", 0) + bool(failures)
        tracer.log("check", failures=failures, attempts=attempts, seconds=round(time.monotonic() - t, 3))
        if not failures:
            report("checks passed")
            return {"status": "awaiting_approval"}
        report(f"checks failed ({len(failures)}): {failures[0]}")
        return {"failures": failures, "attempts": attempts,
                "status": "failed" if attempts > MAX_RETRIES else "planning"}

    def approve(s: PlanState) -> dict:
        decision = interrupt({"summary": s["program"]["change_summary"]})
        tracer.log("approve", decision=decision)
        if decision.get("decision") == "approve":
            return {"status": "approved"}
        if decision.get("decision") == "revise":
            return {"comment": decision.get("comment") or "Please revise the plan.", "attempts": 0,
                    "status": "planning"}
        return {"status": "rejected"}

    def save(s: PlanState) -> dict:
        try:  # a new plan is not a change of the old one, so its based_on stays null
            version = store.save_plan(s["program"], s.get("based_on"))
        except store.StaleProgramError as exc:
            tracer.log("save", status="stale", reason=str(exc))
            return {"status": "stale"}
        tracer.log("save", status="saved", version=version)
        return {"version": version, "status": "saved"}

    def writer(s: PlanState) -> str:
        return s["action"] if s["action"] in EDITS else "write"

    graph = StateGraph(PlanState)
    for name, node in (("context", context), ("research", research_node), ("write", write), ("change", change),
                       ("reschedule", reschedule), ("check", check), ("approve", approve), ("save", save)):
        graph.add_node(name, node)
    graph.add_edge(START, "context")
    graph.add_conditional_edges("context", lambda s: END if s["status"] != "planning" else
                                s["action"] if s["action"] in EDITS else "research",
                                ["research", "change", "reschedule", END])
    graph.add_edge("research", "write")
    graph.add_edge("write", "check")
    graph.add_edge("change", "check")
    graph.add_conditional_edges("reschedule", lambda s: "change" if s["action"] == "change" else "check",
                                ["change", "check"])
    graph.add_conditional_edges("check", lambda s: {"awaiting_approval": "approve", "planning": writer(s)}.get(
        s["status"], END), ["approve", "write", "change", "reschedule", END])
    graph.add_conditional_edges("approve", lambda s: {"planning": writer(s), "approved": "save"}.get(s["status"], END),
                                ["write", "change", "reschedule", "save", END])
    graph.add_edge("save", END)
    return graph.compile(checkpointer=checkpointer)


def start_state(action: str, today: date) -> dict:
    """What an action starts from (the profile must exist): the profile and, for an edit, the saved plan. "status" is
    "planning", or why it can't start."""
    out = {"action": action, "today": today.isoformat(), "attempts": 0, "status": "planning",
           "profile": store.load_profile().model_dump(mode="json")}
    if action == "new":
        return out
    saved = store.current_plan()
    if saved is None:
        return {"status": "needs_plan"}
    out |= {"based_on": saved[0], "base": saved[1].model_dump(mode="json")}
    if action in EDITS:
        return out if editable_weeks(out) else {"status": "no_weeks"}
    due = next_weeks_due(saved[1], today)
    return {**out, "due": due} if due else {"status": "plan_complete"}


def _again(what: str, last, s: PlanState) -> str:
    """The end of a retry's or a revise's message: the last answer and what to change in it."""
    asks = [*s.get("failures", []), *([f"The athlete asked: {s['comment']}"] if s.get("comment") else [])]
    return f"\n\n# Your last {what}\n{json.dumps(last)}\n\n# Change it\n" + "\n".join(f"- {a}" for a in asks)


def plan_failures(s: PlanState) -> list[str]:
    """What the draft in s fails: its citations and schedule, and per action a new plan's outline and weeks, next weeks
    other than the due ones, days outside the weeks an edit may change, a reschedule's references and copies."""
    plan, profile = Plan.model_validate(s["program"]), Profile.model_validate(s["profile"])
    base = Plan.model_validate(s["base"]) if s.get("base") else None
    allowed = {*s.get("shown", []), *diagnosis_cites(profile), *(plan_cites(base) if base else ())}
    failures = cite_problems(plan, allowed) + schedule_problems(plan, profile, base)
    if s["action"] == "new":
        failures += outline_problems(plan) + [x for w in plan.weeks for x in week_problems(w, plan.mesocycles)]
        failures += [] if plan.weeks else ["write the first mesocycle's weeks day by day"]
    elif s["action"] == "next_weeks":
        new = plan.weeks[len(base.weeks):]
        if [{"start": w.start.isoformat(), "mesocycle_index": w.mesocycle_index} for w in new] != s["due"]:
            failures.append("write exactly these weeks (start, mesocycle_index): "
                            + "; ".join(f"{w['start']}, {w['mesocycle_index']}" for w in s["due"]))
        failures += [x for w in new for x in week_problems(w, plan.mesocycles)]
    else:
        dates = {d for w in editable_weeks(s) for d in week_dates(w)}
        failures += [f"{d['date']} is not a day of the weeks you may change" for d in s["changed"]
                     if d["date"] not in dates]
    if s["action"] == "reschedule":
        failures += s.get("ref_errors", []) + used_twice(s)
    return failures


def week_dates(week: dict) -> set[str]:
    """The seven dates of a week, whether or not each has a day entry."""
    start = date.fromisoformat(week["start"])
    return {(start + timedelta(days=i)).isoformat() for i in range(7)}


def this_monday(s: PlanState) -> str:
    today = date.fromisoformat(s["today"])
    return (today - timedelta(days=today.weekday())).isoformat()


def editable_weeks(s: PlanState) -> list[dict]:
    """The saved plan's weeks from this week on: the ones a change or reschedule may edit."""
    return [w for w in s["base"]["weeks"] if w["start"] >= this_monday(s)]


def edited(s: PlanState, days: dict[str, dict], summary: str) -> dict:
    """The state after an edit: the saved plan with these days (by date) replaced, or added in date order. A day left
    with no sessions is dropped: a day off is a date with no entry."""
    def merged(w: dict) -> dict:
        mine = {d["date"]: d for d in w["days"]} | {k: v for k, v in days.items() if k in week_dates(w)}
        return {**w, "days": [mine[k] for k in sorted(mine) if mine[k]["sessions"] or k not in days]}
    editable = this_monday(s)
    return {"changed": list(days.values()), "program": {
        **s["base"], "change_summary": summary, "profile_snapshot": s["profile"],
        "weeks": [merged(w) if w["start"] >= editable else w for w in s["base"]["weeks"]]}}


def reschedule_days(weeks: list[dict], out: Reschedule) -> tuple[dict[str, dict], list[str]]:
    """The days a reschedule returns, built from its references to the sessions in these weeks (so no session can
    change), by date; and the references that point at nothing."""
    sessions = {d["date"]: d["sessions"] for w in weeks for d in w["days"]}
    errors, days = [], {}
    for d in out.days:
        held = []
        for r in d.sessions:
            listed = sessions.get(r.date.isoformat(), [])
            if 0 <= r.index < len(listed):
                held.append(listed[r.index])
            else:
                errors.append(f"{d.date}: there is no session [{r.index}] on {r.date}")
        days[d.date.isoformat()] = {"date": d.date.isoformat(), "day_type": d.day_type, "sessions": held}
    return days, errors


def used_twice(s: PlanState) -> list[str]:
    """Sessions a reschedule placed more often than the plan had them (moved without leaving their old day)."""
    def counts(weeks):
        return Counter(json.dumps(x, sort_keys=True) for w in weeks for d in w["days"] for x in d["sessions"])
    extra = counts(w for w in s["program"]["weeks"] if w["start"] >= this_monday(s)) - counts(editable_weeks(s))
    return [f"{json.loads(k)['exercise']} is now in the plan {n} more time(s) than before: when you move a session, "
            "leave it off its old day" for k, n in extra.items()]
