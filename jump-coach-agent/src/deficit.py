"""What is my deficit? THP's thresholds applied to the profile's numbers, in code so the answer is testable and the
same every time. The agent explains it; it does not redo the arithmetic.

Order and thresholds from the library (cites below): health first if hurt, then strength, power, velocity (rare: very
strong, slow athletes), elastic (low end of the stretch-shortening cycle), eccentric (its high end) and technique. A
weakness is only a deficit when the other qualities are better than it. Concentric push, mobility and body fat are
named in the library without a threshold: listed with what to measure, never scored.
"""
from dataclasses import dataclass, field

from src.planner.schema import Profile


@dataclass(frozen=True)
class Cite:
    """A time range of a video; src.kb.evidence.covering gives the chunk ids that hold it."""
    video_id: str
    start: float
    end: float



FINDING = Cite(video_id="WI3blC__mA4", start=473.96, end=547.6)   # thresholds for all four deficits
POWER_VS_SQUAT = [Cite(video_id="WI3blC__mA4", start=219.28, end=364.44),
                  Cite(video_id="WI3blC__mA4", start=545.08, end=622.2),
                  Cite(video_id="Ud5WNlloxFY", start=51.16, end=95.24)]
JUMP_GAPS = Cite(video_id="WI3blC__mA4", start=620.52, end=672.2)
RSI_TEST = Cite(video_id="IzCQtTY9jCg", start=69.32, end=103.56)
RELATIVE = Cite(video_id="IzCQtTY9jCg", start=100.68, end=154.0)
ORDER = [Cite(video_id="yp59yHZuuDI", start=728.959, end=813.76),
         Cite(video_id="yp59yHZuuDI", start=1128.56, end=1239.92)]
TECHNIQUE_GAP = [Cite(video_id="ZNnQlOabrso", start=0.0, end=43.2),
                 Cite(video_id="yp59yHZuuDI", start=1367.6, end=1442.4)]
HEALTH = Cite(video_id="Ud5WNlloxFY", start=93.8, end=146.6)
LOW_END = Cite(video_id="paBFLfHV4BY", start=151.16, end=276.8)        # CMJ vs squat jump: more sprints and jumps
HIGH_END = [Cite(video_id="WI3blC__mA4", start=670.92, end=746.64),     # drop jump vs CMJ: eccentric, depth jumps
            Cite(video_id="paBFLfHV4BY", start=356.92, end=487.2)]
ECCENTRIC_SIGNS = [Cite(video_id="WbKGZaeShqg", start=445.615, end=626.338),  # single-leg hops, depth jumps
                   Cite(video_id="p7UqIAhjDkM", start=0.0, end=79.759),        # muscular jumpers
                   Cite(video_id="fBLO5uKjFzQ", start=4445.76, end=4510.08)]   # rare: most only think they have it
RSI_FOR_STRENGTH = Cite(video_id="yk1A9eYD8dg", start=922.72, end=981.92)
RSI_BY_STYLE = Cite(video_id="P5ykfXXwhrw", start=0.0, end=44.04)
VELOCITY = [Cite(video_id="bCWzNj-9XmY", start=843.72, end=918.56), Cite(video_id="bCWzNj-9XmY", start=700.959,
            end=795.279), RSI_FOR_STRENGTH]
CONCENTRIC = [Cite(video_id="fBLO5uKjFzQ", start=3518.64, end=3664.8), Cite(video_id="fBLO5uKjFzQ", start=3662.32,
              end=3890.14), Cite(video_id="wTHlI7nhGXs", start=2503.16, end=2603.4)]
MOBILITY = Cite(video_id="ley0NQxo8ao", start=135.24, end=188.4)
BODY_FAT = Cite(video_id="P5ykfXXwhrw", start=42.32, end=70.2)
# Emphasise the biggest deficit, keep the other qualities trained: a cycle that fixes one lets the rest detrain.
MAINTAIN = [Cite(video_id="2HUuWNDBQAQ", start=550.417, end=655.098),
            Cite(video_id="2HUuWNDBQAQ", start=406.415, end=507.577)]

SQUAT_X_BW = 1.5         # back squat (parallel or deep) vs bodyweight
CLEAN_X_BW = 1.0         # power clean vs bodyweight
CLEAN_OF_SQUAT = 0.75    # power clean vs back squat; the preferred, level-independent check
RSI_MIN = 2.4
# An RSI that is fine for a 200 lb squatter is poor for a 400 lb one (who should have 3+).
# shortcut: "400 lb" read as 2x bodyweight; revisit if THP gives a relative number.
RSI_MIN_STRONG = (2.0, 3.0)    # (squat x bodyweight, RSI needed)
RSI_TOP = {"two_foot": 3.0, "one_foot": 4.0}   # minimums for the top 1% of jumpers, by takeoff: a target, not a deficit
VELOCITY_SQUAT_X_BW = (2.0, 3.0)   # deep squat x bodyweight to qualify: 5'11" and taller, or shorter / height unknown
TALL_IN = 71.0
VELOCITY_RSI = 2.2           # multi-jump stiffness hops
VELOCITY_APPROACH_IN = 32.0
DROP_BOX_IN = (18.0, 24.0)   # box height the drop jump threshold assumes
JUMP_STEP_IN = 2.0       # countermovement jump over squat jump, and drop jump over countermovement jump
TECHNIQUE_GAP_IN = (5.0, 8.0)   # approach over standing vertical: under 5 a deficit, 5-8 the working range


@dataclass
class Check:
    quality: str                # health, strength, power, velocity, elastic, eccentric, technique, then
                                # unscored: concentric, mobility, body_fat
    status: str                 # deficit, ok, watch, unknown
    finding: str                # the numbers behind the status
    cites: list[Cite]
    tests: list[str] = field(default_factory=list)   # what to measure to decide an unknown


@dataclass
class Diagnosis:
    checks: list[Check]

    @property
    def primary(self) -> Check | None:
        """The first deficit in checking order: fix the biggest bottleneck first."""
        return next((c for c in self.checks if c.status == "deficit"), None)


def _alike(p: Profile, a: str, b: str) -> str:
    """A warning when jump a - jump b compares two methods; says which way it leans when one is flight time."""
    ma, mb = p.methods.get(a), p.methods.get(b)
    if not (ma and mb and ma != mb):
        return ""
    lean = {("jump_and_reach", "flight_time"): "; flight time reads lower, so measured alike the gap would likely be "
                                               "even smaller than shown: a deficit here is firmer, not weaker",
            ("flight_time", "jump_and_reach"): "; flight time reads lower, so measured alike the gap would likely be "
                                               "larger than shown: a deficit here is less certain"}
    return f" [measured differently: {ma} vs {mb}{lean.get((ma, mb), '')}; retest both alike]"


def _x(a: float, b: float) -> str:
    return f"{a:g} / {b:g} = {a / b:.2f}"


def diagnose(p: Profile) -> Diagnosis:
    bw, squat, clean = p.bodyweight_lb, p.lifts.get("back_squat_lb"), p.lifts.get("power_clean_lb")
    checks = []

    pain = p.knee_pain.status if p.knee_pain else "none"
    checks.append(Check("health", {"in_tendon_track": "deficit", "ache": "watch"}.get(pain, "ok"),
                        f"knee pain: {pain}" + (f" ({p.knee_pain.notes})" if p.knee_pain and p.knee_pain.notes else ""),
                        [HEALTH]))

    if bw and squat:
        status = "deficit" if squat < SQUAT_X_BW * bw else "ok"
        checks.append(Check("strength", status, f"back squat x bodyweight {_x(squat, bw)} (need {SQUAT_X_BW:g})",
                            [FINDING, ORDER[0]]))
    else:
        checks.append(Check("strength", "unknown", "needs bodyweight and back squat", [FINDING],
                            [t for t, have in [("bodyweight", bw), ("back squat max", squat)] if not have]))

    if clean and (squat or bw):
        parts, low = [], False
        if squat:
            low |= clean < CLEAN_OF_SQUAT * squat
            parts.append(f"power clean of back squat {_x(clean, squat)} (need {CLEAN_OF_SQUAT:g})")
        if bw:
            low |= clean < CLEAN_X_BW * bw
            parts.append(f"power clean x bodyweight {_x(clean, bw)} (need {CLEAN_X_BW:g})")
        checks.append(Check("power", "deficit" if low else "ok", "; ".join(parts), [FINDING, *POWER_VS_SQUAT]))
    else:
        checks.append(Check("power", "unknown", "needs power clean and back squat", POWER_VS_SQUAT,
                            [t for t, have in [("power clean max", clean), ("back squat max", squat)] if not have]))

    sv, av = p.standing_vertical_in, p.approach_vertical_in
    # Velocity: a rare deficit of very strong athletes who make force slowly. THP also wants a force-plate curve, so
    # meeting the numbers is "watch", never the primary deficit: its program is all fast plyos, which THP calls risky.
    if bw and squat:
        need = VELOCITY_SQUAT_X_BW[0] if p.height_in and p.height_in >= TALL_IN else VELOCITY_SQUAT_X_BW[1]
        if squat < need * bw:
            checks.append(Check("velocity", "ok", f"back squat x bodyweight {_x(squat, bw)}: under {need:g}, so not "
                                f"a velocity-deficit candidate", VELOCITY))
        elif p.rsi is None or av is None:
            checks.append(Check("velocity", "unknown", f"back squat x bodyweight {_x(squat, bw)} qualifies", VELOCITY,
                                [t for t, have in [("RSI (multi-jump stiffness hops)", p.rsi),
                                                   ("approach vertical", av)] if have is None]))
        else:
            hit = p.rsi < VELOCITY_RSI and av < VELOCITY_APPROACH_IN
            checks.append(Check("velocity", "watch" if hit else "ok",
                                f"back squat x bodyweight {_x(squat, bw)} (qualifies at {need:g}); RSI {p.rsi:g} "
                                f"({'' if p.rsi < VELOCITY_RSI else 'not '}under {VELOCITY_RSI:g}); approach {av:g} in "
                                f"({'' if av < VELOCITY_APPROACH_IN else 'not '}under {VELOCITY_APPROACH_IN:g})" + ("; confirm with a force-plate curve before a velocity program" if hit else ""),
                                VELOCITY, ["force plate countermovement jump"] if hit else []))
    else:
        checks.append(Check("velocity", "unknown", "needs bodyweight and back squat", VELOCITY,
                            [t for t, have in [("bodyweight", bw), ("back squat max", squat)] if not have]))

    # Relative: an elastic or eccentric weakness is the deficit only once strength and power are better than it.
    stronger = not any(c.status == "deficit" for c in checks if c.quality in ("strength", "power"))

    # Elastic, low end: tendons storing and returning energy at all (RSI; countermovement over squat jump).
    gaps, low = [], False
    if p.rsi is not None:
        strong = bool(bw and squat and squat >= RSI_MIN_STRONG[0] * bw)
        need = RSI_MIN_STRONG[1] if strong else RSI_MIN
        low |= p.rsi < need
        top = RSI_TOP.get(p.jump_style or "")
        gaps.append(f"RSI {p.rsi:g} (need {need:g}" + (" for a squat of 2x bodyweight or more" if strong else "")
                    + (f"; top {p.jump_style.replace('_', '-')} jumpers have {top:g}+" if top else "") + ")")
    if p.squat_jump_in is not None and sv is not None:
        low |= sv - p.squat_jump_in < JUMP_STEP_IN
        gaps.append(f"countermovement jump over squat jump {sv - p.squat_jump_in:+g} in"
                    + _alike(p, "standing_vertical_in", "squat_jump_in"))
    if not gaps:
        checks.append(Check("elastic", "unknown", "no RSI or squat jump", [FINDING, RSI_TEST, LOW_END],
                            ["RSI (4-jump repeat test)", "squat jump (3 s pause, no countermovement)"]))
    else:
        checks.append(Check("elastic", ("deficit" if stronger else "watch") if low else "ok", "; ".join(gaps),
                            [FINDING, RSI_TEST, JUMP_GAPS, LOW_END, RELATIVE, RSI_FOR_STRENGTH, RSI_BY_STYLE]))

    # Eccentric, high end: building force fast while stretched, in harder collisions (drop jump over countermovement).
    box = p.drop_jump_box_in
    if p.drop_jump_in is not None and box is not None and not DROP_BOX_IN[0] <= box <= DROP_BOX_IN[1]:
        checks.append(Check("eccentric", "unknown", f"drop jump was off a {box:g} in box; the threshold assumes "
                            f"{DROP_BOX_IN[0]:g}-{DROP_BOX_IN[1]:g} in", [*HIGH_END, *ECCENTRIC_SIGNS],
                            ["drop jump from an 18-24 in box", "single-leg hops for distance (watched by a coach)"]))
    elif p.drop_jump_in is not None and sv is not None:
        gap = p.drop_jump_in - sv
        status = ("deficit" if stronger else "watch") if gap < JUMP_STEP_IN else "ok"
        checks.append(Check("eccentric", status, f"drop jump over countermovement jump {gap:+g} in (need "
                            f"{JUMP_STEP_IN:g}; with the strength and power checks met, the sign for eccentric work "
                            f"and depth jumps)" + _alike(p, "drop_jump_in", "standing_vertical_in"),
                            [JUMP_GAPS, *HIGH_END, *ECCENTRIC_SIGNS, RELATIVE]))
    else:
        checks.append(Check("eccentric", "unknown", "no drop jump to compare with the standing vertical",
                            [*HIGH_END, *ECCENTRIC_SIGNS],
                            [t for t, have in [("drop jump from an 18-24 in box", p.drop_jump_in),
                                               ("standing vertical", sv)] if have is None]
                            + ["single-leg hops for distance (watched by a coach)"]))

    if sv is not None and av is not None:
        lo, hi = TECHNIQUE_GAP_IN
        status = "deficit" if av - sv < lo else "watch" if av - sv < hi else "ok"
        checks.append(Check("technique", status,
                            f"approach over standing vertical {av:g} - {sv:g} = {av - sv:+g} in "
                            f"(under {lo:g} a deficit, {lo:g}-{hi:g} working range; judge with the other numbers)"
                            + _alike(p, "approach_vertical_in", "standing_vertical_in"),
                            [FINDING, *TECHNIQUE_GAP]))
    else:
        checks.append(Check("technique", "unknown", "needs standing and approach vertical", [FINDING],
                            [t for t, have in [("standing vertical", sv), ("approach vertical", av)] if have is None]))

    # Named in the library with no threshold: what to measure, never scored.
    checks += [
        Check("concentric", "unknown", "pushing force up through the jump; no threshold in the library (THP reads "
              "it from force-plate curves and box-height jumps)", CONCENTRIC,
              ["force plate countermovement jump", "jumps from several box heights"]),
        Check("mobility", "unknown", "e.g. hip mobility limiting the takeoff; judged by a coach from video",
              [MOBILITY], ["coach review of jump video"]),
        Check("body_fat", "unknown", "top jumpers are lean (THP: visible abs, about 8-10%); no profile field yet",
              [BODY_FAT], ["body fat estimate"]),
    ]
    return Diagnosis(checks)
