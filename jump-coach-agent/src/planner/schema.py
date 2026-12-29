"""Athlete profile, plans and program versions. Unknown keys fail; values are coerced (a model's tool call sends dates
as strings)."""

from __future__ import annotations

import re
from datetime import date, datetime
from typing import Any, Literal, get_args

from pydantic import BaseModel, ConfigDict, create_model, field_validator

from src.units import Quantity

Weekday = Literal["mon", "tue", "wed", "thu", "fri", "sat", "sun"]
WEEKDAYS: tuple[str, ...] = get_args(Weekday)
# Flight time reads a few inches under jump and reach (it starts from toe-off), so compare jumps measured alike.
Method = Literal["flight_time", "jump_and_reach", "estimate"]
JumpStyle = Literal["one_foot", "two_foot", "both"]
# Plans cite this method's chunk ids. Ids are only unique within one method, so everything that reads or checks a plan
# uses it, whatever the chat searches.
PLAN_METHOD = "charsplit_matched"
JUMPS = ("standing_vertical_in", "approach_vertical_in", "squat_jump_in", "drop_jump_in")


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Event(_Strict):
    date: date
    name: str


class KneePain(_Strict):
    status: Literal["none", "ache", "in_tendon_track"]
    notes: str = ""


class Profile(_Strict):
    training_age_years: float
    lifts: dict[str, float]                 # keys end in _lb, e.g. back_squat_lb
    standing_vertical_in: float | None
    approach_vertical_in: float | None
    standing_reach_in: float | None
    height_in: float | None
    bodyweight_lb: float | None = None
    rsi: float | None = None            # reactive strength index, e.g. 4-jump repeat test: air time / ground time
    squat_jump_in: float | None = None  # from a paused squat, no countermovement
    drop_jump_in: float | None = None   # off an 18-24 in box
    drop_jump_box_in: float | None = None  # box height used; the drop jump threshold assumes 18-24 in
    methods: dict[str, Method] = {}     # how each jump was measured, e.g. {"standing_vertical_in": "flight_time"}
    days_per_week: int
    available_days: list[Weekday]
    session_minutes: int
    equipment: list[str]
    event: Event | None = None
    goal: str
    knee_pain: KneePain | None
    injury_notes: str = ""
    jump_style: JumpStyle | None = None  # takeoff: one foot, two feet, or both
    birth_year: int | None = None        # not age: age goes stale; derive it when read

    @field_validator("methods")
    @classmethod
    def _jumps(cls, methods: dict[str, str]) -> dict[str, str]:
        bad = [k for k in methods if k not in JUMPS]
        if bad:
            raise ValueError(f"methods are for jump heights {JUMPS}, not {bad}")
        return methods

    @field_validator("birth_year")
    @classmethod
    def _born(cls, year: int | None) -> int | None:
        if year is not None and not 1900 <= year <= date.today().year:
            raise ValueError(f"birth_year {year} is not a plausible year")
        return year

    @field_validator("lifts")
    @classmethod
    def _pounds(cls, lifts: dict[str, float]) -> dict[str, float]:
        bad = [k for k in lifts if not k.endswith("_lb")]
        if bad:
            raise ValueError(f"lift keys must end in _lb (pounds): {bad}")
        return lifts

    @field_validator("days_per_week")
    @classmethod
    def _days(cls, n: int) -> int:
        if not 1 <= n <= 7:
            raise ValueError("days_per_week must be 1-7")
        return n


# What save_profile takes: any of Profile's fields; one left out or null stays as it is
ProfileChanges = create_model("ProfileChanges", __base__=_Strict, __module__=__name__,
                              **{name: (f.annotation | None, None) for name, f in Profile.model_fields.items()})


class Deviation(_Strict):
    reason: str
    cites: list[str]
    requested_by_user: bool = False
    equipment: list[str] = []  # what a swapped-in exercise needs; the template has no entry to check


class Session(_Strict):
    exercise: str
    sets: int | None
    reps: int | None
    intensity: Quantity | None
    rest: str | None
    notes: str | None
    cites: list[str]
    deviation: Deviation | None = None


class Day(_Strict):
    date: date
    day_type: str
    sessions: list[Session]


class Week(_Strict):
    start: date
    mesocycle_index: int
    kind: Literal["normal", "unload", "taper"]
    volume_modifier: float
    days: list[Day]


class Mesocycle(_Strict):
    index: int
    cycle_id: str
    name: str
    emphasis: str
    start: date
    end: date
    goal: str
    entry_criteria: str
    exit_criteria: str
    primes_next: str | None
    cites: list[str]


class Macrocycle(_Strict):
    model: str
    template_id: str
    start: date
    event_date: date | None = None
    end: Literal["taper", "unload"]
    cites: list[str]


class TendonTrack(_Strict):
    template_id: str
    stage_id: str
    entered_on: date
    gate_to_next: str
    allowed_jumping: list[str]
    cites: list[str]


class Outline(_Strict):
    macrocycle: Macrocycle
    mesocycles: list[Mesocycle]
    tendon_track: TendonTrack | None


class Plan(_Strict):
    """A plan as the planner writes it; Program is a saved version of one."""
    change_summary: str
    profile_snapshot: Profile
    macrocycle: Macrocycle
    mesocycles: list[Mesocycle]
    tendon_track: TendonTrack | None
    weeks: list[Week]


class Program(Plan):
    version: int
    based_on: int | None
    created_at: datetime


class Reason(_Strict):
    text: str
    cites: list[str]


class Proposal(_Strict):
    kind: Literal["new", "roll_forward", "life_change", "checkin", "edit"]
    request: str | None = None
    decision: Literal["accept", "adjust", "decline"]
    summary: str
    reasons: list[Reason] = []                 # a decline often has nothing else to say; don't fail it on missing keys
    profile_changes: dict[str, Any] | None = None
    replace_outline: Outline | None = None
    replace_weeks: list[Week] | None = None


class GateResult(_Strict):
    track: str
    decision: Literal["hold", "progress", "unload", "step_back", "undecided"]
    rule_id: str | None
    inputs: dict[str, Any]
    cites: list[str]


def parse_proposal(raw: str) -> Proposal:
    """Planner output → Proposal; tolerates ``` fences and prose around the JSON object."""
    text = re.sub(r"```(?:json)?", "", raw)
    start, end = text.find("{"), text.rfind("}")
    if start == -1 or end < start:
        raise ValueError("no JSON object in the Planner output")
    return Proposal.model_validate_json(text[start:end + 1])


def cites_in(obj) -> set[str]:
    """Every chunk ID under a "cites" key anywhere in a dumped (JSON-mode) structure."""
    if isinstance(obj, dict):
        found = set(obj["cites"]) if isinstance(obj.get("cites"), list) else set()
        return found.union(*(cites_in(v) for k, v in obj.items() if k != "cites"))
    if isinstance(obj, list):
        return set().union(*(cites_in(v) for v in obj))
    return set()
