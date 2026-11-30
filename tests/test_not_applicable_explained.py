"""A not_applicable reply that writes its reason in explanation is read as such.

Final DeepSeek run, 154 of 159 not_applicable replies: kind not_applicable with
the reason in the explanation field of the answer, the other answer fields
filled, and no reason. The model means "not applicable here"; the question ends
not_applicable with the explanation as the reason, and a finding names what was
left out. Any other shape stays a non-answer and gets a correction.
"""

from core_helpers import case_open_path, flat_of
from test_kind_relabelled import outcome_of, relabelled
from test_root_second_chance import SCOPE, scope_question

import asago_stpa.core as engine
from asago_stpa.core import Round, _children, child_outcome
from asago_stpa.method.registry import by_name

ACTION = "explain_control_path"


class _Child:
    def __init__(self, action: str) -> None:
        self.spec = by_name(action)


def explained(**more) -> dict:
    return {
        "kind": "not_applicable",
        "locus": "E-10",
        "explanation": "E-10 is the controlled process, so this cannot happen.",
        "origin": "environment",
        "failure": False,
        "attack": None,
        **more,
    }


def test_the_explanation_of_a_family_with_that_field_is_the_text_of_the_kind():
    child = _Child(ACTION)
    assert engine._carried(explained(), child) == (
        "not_applicable",
        "E-10 is the controlled process, so this cannot happen.",
    )
    kinds = {k: engine._carried(explained(kind=k), child) for k in engine._CARRIED_AS}
    assert {k: v[0] for k, v in kinds.items()} == engine._CARRIED_AS


def test_no_reason_is_read_when_the_reply_is_another_shape():
    child = _Child(ACTION)
    assert engine._carried(explained(kind="answer"), child) is None
    assert engine._carried(explained(reason="x"), child) is None
    assert engine._carried(explained(note="x"), child) is None
    assert engine._carried(explained(explanation="..."), child) is None
    assert engine._carried(explained(explanation="  "), child) is None
    assert engine._carried(explained(explanation=None), child) is None
    assert engine._carried("text", child) is None
    assert engine._carried(explained(), _Child(SCOPE)) is None


def test_the_fields_left_out_are_the_filled_ones_besides_the_explanation():
    assert engine._left_out(explained()) == ("locus", "origin", "failure")
    assert engine._left_out({"kind": "not_applicable", "explanation": "x"}) == ()


def test_a_scope_reply_with_a_purpose_only_is_not_read_as_a_reason(pay_input):
    res = outcome_of(pay_input, relabelled("not_applicable"))
    assert scope_question(res.snapshot).status == "open"


def test_the_correction_for_not_applicable_names_its_two_fields():
    reply = {"kind": "not_applicable", "locus": "E-10", "note": None}
    text = engine._with_content_hint("problem", reply, _Child(ACTION))
    assert text.endswith(
        "if this is your answer, write kind answer; if not, keep kind "
        "not_applicable and write only the fields kind and reason, with the "
        "reason in reason."
    )
    other = engine._with_content_hint("p", {**reply, "kind": "unknown"}, _Child(ACTION))
    assert "reply with one of the non-answer kinds" in other


def _outcomes(reply_of):
    snap, prepared = case_open_path()
    rnd = Round(prepared=prepared, max_corrections=2, repeated=False)
    return snap, [
        child_outcome(snap, rnd, child, reply_of(child), 0)
        for child in _children(snap, prepared)
    ]


def _reply(child, **more):
    key = child.info.key
    return flat_of(key, **{**explained(), **more})


def test_each_question_of_a_seed_ends_not_applicable_with_a_finding():
    _, outcomes = _outcomes(_reply)
    for made in outcomes:
        assert made.update.status == "not_applicable"
        assert made.update.reason == explained()["explanation"]
        assert made.handles == 2
        (found,) = made.delta.findings
        assert found.rule == engine.RELABELLED_RULE
        assert found.message.endswith("left out: locus, origin, failure")
        assert found.id == "n1"
        assert [a.id for a in made.delta.answers] == ["n2"]
        assert made.update.answer == "n2"


def test_a_placeholder_explanation_stays_a_correction():
    _, outcomes = _outcomes(lambda c: _reply(c, explanation="..."))
    for made in outcomes:
        assert made.update.status == "open"
        assert made.update.correction


def test_a_reply_with_its_own_reason_is_read_as_it_is():
    _, outcomes = _outcomes(
        lambda c: {"kind": "not_applicable", "reason": "No such actuator."}
    )
    for made in outcomes:
        assert made.update.status == "not_applicable"
        assert not made.delta.findings


def test_a_decline_in_the_explanation_keeps_its_kind_and_is_no_answer():
    cases = {
        "unknown": ("unknown", "note"),
        "not_assessable": ("not_assessable", "missing_input"),
        "missing_context": ("not_assessable", "missing_input"),
    }
    for kind, (status, _) in cases.items():
        _, outcomes = _outcomes(lambda c, k=kind: _reply(c, kind=k))
        for made in outcomes:
            assert made.update.status == status, kind
            assert made.update.reason == explained()["explanation"]
            assert [f.rule for f in made.delta.findings] == [engine.RELABELLED_RULE]
            assert f"was kind {kind} with its text" in made.delta.findings[0].message


def test_a_placeholder_decline_in_an_explaining_family_is_not_read_as_an_answer():
    _, outcomes = _outcomes(lambda c: _reply(c, kind="unknown", explanation="..."))
    for made in outcomes:
        assert made.update.status == "open"
