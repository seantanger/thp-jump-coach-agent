"""The chat agent's one way to change a plan: run the Planner graph to its pause and hand back the draft.

Nothing is saved here. The athlete decides in the UI, and `run.resume` makes code save it.
"""

from __future__ import annotations

from langchain_core.tools import tool

from src.planner.run import Action

PLAN_TOOL = "propose_plan_change"


@tool(PLAN_TOOL, response_format="content_and_artifact")
def propose_plan_change(action: Action, request: str):
    """Draft a plan change for the athlete to approve; at most once per question.

    Use it when the athlete asks for a plan, the next weeks of their plan, or a change to it. Not for questions about
    training.

    Args:
        action: "new" for a new plan (minutes); "next_weeks" to write the next weeks of the saved plan (its next phase,
            up to 4 weeks; also minutes); "reschedule" when they can't train as planned (a closed gym, travel, fewer
            days, a day moved): sessions are only moved, dropped or combined, as written (under a minute); "change" when
            the sessions themselves must change (pain, a swap, an exercise added; a few minutes). A request that needs
            both is a "change".
        request: the athlete's request in their own words, with any dates, days, pain and goals they gave.
    """
    from src.planner import run
    from src.planner.render import render_proposal
    result = run.start(action, request=request)
    text = render_proposal(result, full=result.status == "failed")  # the model gets the failures to explain
    if result.status != "awaiting_approval":
        return f"No plan drafted. {text}", None
    return ("Drafted, waiting for the athlete's decision (approve, reject or ask for changes) below this answer. Tell "
            f"them it is ready and summarise it briefly; do not approve it yourself.\n\n{text}"), {
                "draft_id": result.thread_id}
