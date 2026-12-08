"""Stage 2 checks of enforced verdicts and compound actions, in exact words."""

from s2_helpers import action

from asago_stpa.pipeline.schemas.s2 import ConstraintAssessmentOut
from asago_stpa.pipeline.validators import s2_checks as checks


def assessed(**over) -> ConstraintAssessmentOut:
    fields = {
        "constraint_ref": "SC-1",
        "action_refs": ("CA1",),
        "status": "enforced",
        "evidence_kind": "implemented_mechanism",
        "reason": "the gate blocks the payment before release",
        "spans": ("SP-1",),
        **over,
    }
    return ConstraintAssessmentOut.model_validate(fields)


def test_an_enforced_verdict_names_what_it_lacks_in_exact_words():
    bare = assessed(action_refs=(), spans=(), reason="too short")
    assert checks.enforced_gaps(bare) == (
        "action_refs",
        "spans",
        "a reason of at least four words",
    )
    assert checks.enforcement_problems([bare, assessed()]) == (
        "constraint_assessments for SC-1: an enforced verdict needs action_refs, "
        "spans and a reason of at least four words (missing: action_refs, spans, "
        "a reason of at least four words). Cite them, or answer no_action or "
        "not_assessable.",
    )


def test_a_policy_rule_alone_is_not_enforcement_in_exact_words():
    rule = assessed(evidence_kind="policy_rule_only")
    assert checks.kind_problems([rule, assessed(), assessed(status="no_action")]) == (
        "constraint_assessments for SC-1: an enforced verdict requires "
        "evidence_kind='implemented_mechanism'; a policy rule alone is not "
        "enforcement. Answer no_action or not_assessable.",
    )


def test_a_verdict_stands_when_a_cited_actions_issuer_serves_the_constraint():
    served = {"CA9": frozenset({"SC-1"}), "CA1": frozenset()}
    assert checks.substantiated(assessed(), served, {"CA1": "CA9"})
    assert not checks.substantiated(assessed(), served, {})
    assert not checks.substantiated(assessed(action_refs=("CA7",)), served, {})
    assert not checks.substantiated(
        assessed(evidence_kind="policy_rule_only"), served, {"CA1": "CA9"}
    )
    assert not checks.substantiated(assessed(spans=()), served, {"CA1": "CA9"})


def test_the_constraints_an_action_serves_come_from_its_issuers():
    assert checks.served_by(
        [("R1", ["SC-1"]), ("R2", ["SC-2"])],
        [("CA1", ["R1", "R2", "R9"]), ("CA2", [])],
    ) == {"CA1": frozenset({"SC-1", "SC-2"}), "CA2": frozenset()}


def test_a_label_is_compound_past_two_commas_or_with_opposite_decisions():
    assert checks.compound_reason("a, b, c") is None
    assert checks.compound_reason("a, b, c, d") == "it lists several operations"
    assert checks.compound_reason("approve or reject the payment") == (
        "it joins opposite decisions"
    )
    assert checks.compound_reason("send the mail") is None


def test_a_compound_action_gets_its_reason_in_exact_words():
    tool = action("CA3", "R1", "E1", "send_mail", "a, b, c, d", "R1")
    plain = action("CA2", "R1", "E1", None, "send the mail", "R1")
    odd = action("CA1", "R1", "E1", None, "a, b, c, d", "R1")
    assert checks.compound_actions([tool, plain, odd]) == (
        ("CA1", "a, b, c, d", "it lists several operations"),
    )
    assert checks.compound_action_problems([tool, plain, odd]) == (
        "Control action CA1 (a, b, c, d) is compound: it lists several "
        "operations. Keep a non-tool action atomic, one decision or one "
        "operation, and write one action for each.",
    )


def test_a_trigger_clause_in_a_non_tool_label_is_compound():
    labels = (
        "hand off case when the gate forces it",
        "Hand off case IF unsupported",
        "refund order unless it shipped",
    )
    odd = [
        action(f"CA{i}", "R1", "E1", None, label, "R1")
        for i, label in enumerate(labels)
    ]
    found = checks.compound_actions(odd)
    assert [why for _, _, why in found] == [
        "it carries a trigger or condition clause (state it as a step 3 context)"
    ] * 3


def test_tool_labels_and_words_that_contain_a_trigger_word_are_not_flagged():
    tool = action("CA1", "R1", "E1", "TL1", "send when ready", "R1")
    words = [
        action("CA2", "R1", "E1", None, label, "R1")
        for label in ("verify identity", "whenever", "notify wife", "answer customer")
    ]
    assert checks.compound_actions([tool, *words]) == ()
