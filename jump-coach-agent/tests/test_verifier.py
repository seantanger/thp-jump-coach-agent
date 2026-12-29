"""Verifier: fresh-context checks of program changes and Coach answers. Stubs only."""

import json
from datetime import datetime

from langchain_core.messages import AIMessage, HumanMessage, SystemMessage

from src.planner.merge import diff_programs, merge_proposal
from src.verifier import VerifierResult, verifier_failures, verifier_warnings, verify_answer, verify_program
from tests.planner_fixtures import C, MON, profile, proposal
from tests.test_graph import ScriptedChatModel


def result(**kw):
    data = dict(verdict="pass", items=[], phase_rule_ok=True, summary_matches_diff=True, addresses_request=None)
    data.update(kw)
    return VerifierResult(**data)


def item(support, path="weeks[2026-11-02]"):
    return {"path": path, "support": support, "reason": f"{support} by the clip"}


def test_verifier_failures_and_warnings():
    r = result(verdict="fail", items=[item("unsupported"), item("partly", "mesocycles[0]"), item("supported")])
    assert verifier_failures(r) == ["weeks[2026-11-02]: unsupported — unsupported by the clip"]
    assert verifier_warnings(r) == ["mesocycles[0]: partly supported — partly by the clip"]
    assert verifier_failures(result(phase_rule_ok=False))[0].startswith("phase rule")
    assert verifier_failures(result(summary_matches_diff=False))[0].startswith("summary")
    assert verifier_failures(result(addresses_request=False))[0].startswith("request")
    assert verifier_failures(result()) == []


def test_verify_program_sends_only_changes_and_evidence():
    v1 = merge_proposal(None, proposal(), profile(), datetime(2026, 11, 1))
    changes = diff_programs(None, v1)
    model = ScriptedChatModel(responses=[AIMessage("```json\n" + result().model_dump_json() + "\n```")])
    r = verify_program(changes, proposal(), {C: "EVIDENCE TEXT"}, llm=model)
    assert r.verdict == "pass"
    sent = model.seen[0]
    assert len(sent) == 2 and isinstance(sent[0], SystemMessage) and isinstance(sent[1], HumanMessage)
    payload = json.loads(sent[1].content)
    assert payload["mode"] == "program" and payload["evidence"] == {C: "EVIDENCE TEXT"}
    assert [c["path"] for c in payload["changes"]][:2] == ["macrocycle", "mesocycles[0]"]
    assert payload["summary"] == "First two weeks."


def test_verify_answer_payload():
    model = ScriptedChatModel(responses=[AIMessage(result(addresses_request=True).model_dump_json())])
    answer = dict(summary="s", points=[dict(text="p", cites=[C])], takeaway=None, safety_note=None, not_covered=False)
    assert verify_answer("q?", answer, {C: "t"}, llm=model).addresses_request is True
    assert json.loads(model.seen[0][1].content)["mode"] == "answer"
