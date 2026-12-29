"""Training log: what the athlete says they did and how it felt. Append-only facts, never a plan change."""

from __future__ import annotations

import json
from datetime import date, datetime

from langchain_core.tools import tool

from src.kb.paths import athlete_dir


def _path():
    return athlete_dir() / "log.jsonl"


def load_log() -> list[dict]:
    """All entries, oldest first (by date, then by when they were noted)."""
    path = _path()
    rows = [json.loads(line) for line in path.read_text().splitlines() if line.strip()] if path.exists() else []
    return sorted(rows, key=lambda r: (r["date"], r["noted_at"]))


def add_entry(day: str, text: str, knee_pain: int | None = None, noted_at: datetime | None = None) -> dict:
    date.fromisoformat(day)  # a bad date raises; the tool turns that into a message for the model
    if len(text.strip()) < 4 or text.strip().lower().startswith("placeholder"):
        raise ValueError("log_workout needs what the athlete actually did or felt, in their words; "
                         "do not log questions, requests or placeholders")
    if knee_pain is not None and not 0 <= knee_pain <= 10:
        raise ValueError("knee_pain is 0-10")
    entry = {"date": day, "text": text.strip(), "knee_pain": knee_pain,
             "noted_at": (noted_at or datetime.now()).isoformat(timespec="seconds")}
    same = [r for r in load_log() if r["date"] == day and r["text"] == entry["text"]]
    if same:  # the model sometimes repeats a call in one turn
        return same[0]
    path = _path()
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a") as f:
        f.write(json.dumps(entry) + "\n")
    return entry


def render_log(entries: list[dict]) -> str:
    return "\n".join(f"- {e['date']}: {e['text']}" + (f" (knee {e['knee_pain']}/10)" if e["knee_pain"] is not None else "")
                     for e in entries) or "(empty)"


def log_since(since: date) -> str:
    """The entries from a day on, for the Planner."""
    return render_log([e for e in load_log() if e["date"] >= since.isoformat()])


@tool
def log_workout(day: str, text: str, knee_pain: int | None = None, add_to_day: bool = False) -> str:
    """Write down what the athlete says they already did or felt, as they said it. Saved at once; it does not change the plan.

    Only for a report of something that happened ("I did 135 today", "knee felt 2/10 after jumps"). Never for a
    question, a request, a hypothetical, to check or test something, or as a placeholder. One call per day reported.

    If the day already has entries, nothing is saved and you get them back. Compare: when the report repeats them, even
    in other words, tell the athlete it is already logged and ask if they want it logged again. When it adds something,
    call again with add_to_day=true and only the new part.

    Args:
        day: the date it happened, YYYY-MM-DD (work out "today" or "Saturday" from today's date).
        text: what they did and felt, with their numbers, in one or two sentences.
        knee_pain: knee pain 0-10 if they gave one, else omit.
        add_to_day: true only after this tool showed you the day's entries, and the report adds something new or the
            athlete said to log it again.
    """
    if date.fromisoformat(day) > date.today():
        raise ValueError(f"{day} is after today ({date.today()}): log only what already happened")
    logged = [e for e in load_log() if e["date"] == day]
    if logged and not add_to_day:
        return (f"NOT saved: {day} already has these entries:\n{render_log(logged)}\nSame thing again: tell the athlete "
                "it is already logged and ask if they want it logged again. Something new: call again with "
                "add_to_day=true and only the new part.")
    entry = add_entry(day, text, knee_pain)
    return f"Logged {entry['date']}: {entry['text']}"


@tool
def read_log(since: str | None = None, limit: int = 60) -> str:
    """Read the athlete's training log: what they did and felt, with knee pain 0-10.

    Use it for questions over time ("how much have I improved since week 1?", "how has my knee been?").

    Args:
        since: oldest date to include, YYYY-MM-DD; omit for the start.
        limit: most entries to return (the newest ones).
    """
    rows = [r for r in load_log() if since is None or r["date"] >= since]
    return render_log(rows[-limit:])
