"""A placeholder text in an answer reopens the question; a good reply answers it.

A local model copied the `...` of the reply format into the free-text fields of
vulnerabilities. The engine took them as records. The reply is now refused as a
whole child, with a correction that names each bad field.
"""

from answer_helpers import answered, question_of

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
        "no words; write the text, or reply with kind not_assessable (or unknown) "
        "when you cannot; answer.vulnerabilities.1.condition: "
    )
    assert first.vulnerabilities == ()
    second = answered(first, ACTION, "L-1", vulnerabilities=REAL)
    assert question_of(second, ACTION, "L-1").status == "answered"
    assert [v.condition for v in second.vulnerabilities] == [
        "The payee list is out of date."
    ]
