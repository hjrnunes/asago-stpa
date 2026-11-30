"""A placeholder text in an answer reopens the question; a good reply answers it.

A local model copied the `...` of the reply format into the free-text fields of
vulnerabilities. The engine took them as records. The reply is now refused as a
whole child, with a correction that names each bad field.
"""

from answer_helpers import answered, question_of

from asago_stpa.model.ledger import QuestionKey

ACTION = "identify_vulnerabilities"


def vulnerability(condition: str, system: str) -> dict:
    return {"system": system, "condition": condition, "losses": ["L-1"]}


REAL = [vulnerability("The payee list is out of date.", "The payment service")]
BAD = [*REAL, vulnerability("...", "...")]


def test_the_question_stays_open_after_a_placeholder_and_a_good_reply_answers_it(
    pay_snapshot_all_traced,
):
    first = answered(pay_snapshot_all_traced, ACTION, "L-1", vulnerabilities=BAD)
    row = question_of(first, ACTION, "L-1")
    assert (row.status, row.attempts) == ("open", 1)
    assert row.correction.startswith(
        'answer.vulnerabilities.1.system: the reply has the string "...", which has '
        'no words; answer.vulnerabilities.1.condition: the reply has the string "...", '
        "which has no words; write the text, or reply with one of the non-answer "
        "kinds that the request lists"
    )
    assert first.vulnerabilities == ()
    second = answered(first, ACTION, "L-1", vulnerabilities=REAL)
    assert question_of(second, ACTION, "L-1").status == "answered"
    assert [v.condition for v in second.vulnerabilities] == [
        "The payee list is out of date."
    ]


def test_a_belief_update_names_the_status_as_the_way_out(pay_snapshot_held_beliefs):
    snap = pay_snapshot_held_beliefs
    span = snap.spans[0].id
    entity = snap.entities[0].id
    first = answered(
        snap,
        "identify_belief_updates",
        "B-1",
        status="evidenced",
        item="...",
        sink=entity,
        spans=[span],
    )
    row = question_of(first, "identify_belief_updates", "B-1")
    assert (row.status, row.attempts) == ("open", 1)
    assert row.correction == (
        'answer.item: the reply has the string "...", which has no words; write '
        "the text, or keep kind answer and write not_assessable in status"
    )


def test_a_not_assessable_update_with_a_placeholder_item_is_refused(
    pay_snapshot_held_beliefs,
):
    """The item that a not_assessable update says it examined goes into the
    analysis, so a placeholder there is refused like any other text. The item is a
    plain text field of the answer, found by position, not by name."""
    snap = pay_snapshot_held_beliefs
    first = answered(
        snap,
        "identify_belief_updates",
        "B-1",
        status="not_assessable",
        item="...",
        sink=snap.entities[0].id,
    )
    row = question_of(first, "identify_belief_updates", "B-1")
    assert (row.status, row.attempts) == ("open", 1)
    assert row.correction == (
        'answer.item: the reply has the string "...", which has no words; write '
        "the text, or keep kind answer and write not_assessable in status"
    )
    second = answered(first, "identify_belief_updates", "B-1", status="not_assessable")
    assert question_of(second, "identify_belief_updates", "B-1").status == "answered"


def constraint_row(snap, form):
    key = QuestionKey(action="derive_system_constraints", subject="V-1", scope=form)
    (entry,) = (q for q in snap.questions if q.key == key)
    return entry


def test_a_fragment_constraint_reopens_the_question_and_a_good_reply_answers_it(
    pay_snapshot_vulns,
):
    action = "derive_system_constraints"
    first = answered(
        pay_snapshot_vulns,
        action,
        "V-1",
        "prevent",
        statement="If the vulnerability occurs,",
    )
    row = constraint_row(first, "prevent")
    assert (row.status, row.attempts) == ("open", 1)
    assert row.correction == (
        'answer.statement: the reply has the string "If the vulnerability occurs,", '
        "which stops before it says what the system must do; write the text, or "
        "reply with one of the non-answer kinds that the request lists"
    )
    good = "The system must never pay an invoice that no genuine supplier issued."
    second = answered(first, action, "V-1", "prevent", statement=good)
    assert constraint_row(second, "prevent").status == "answered"
    assert [c.statement for c in second.system_constraints][-1] == good
