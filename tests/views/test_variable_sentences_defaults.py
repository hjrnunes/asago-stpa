"""What the variable questions show and read.

The procedures tell the model to cite the sentences that mention a state and to
read the sentences that mention a variable. The view holds the sentences of the
use case and those the listed variables cite, so the actions offer no extension,
and the question goes stale when the sentences a variable cites change.
"""

from asago_stpa.aliasing import build_alias_table
from asago_stpa.method.common import listed_variables, variables_read
from asago_stpa.method.registry import by_name
from asago_stpa.model.base import EvidenceRef
from asago_stpa.model.ledger import QuestionKey
from asago_stpa.model.snapshot import get, with_replaced
from asago_stpa.views.project import project, view_ids

VARIABLES = QuestionKey(action="identify_vulnerability_variables", subject="V-1")


def shown(snap, family, key, ext=frozenset()):
    refs = view_ids(snap, family, key, ext)
    return project(snap, family, key, build_alias_table(snap, refs), ext), refs


def texts(lines) -> set[str]:
    return {line.text for line in lines}


def revised(snap, ident, **update):
    """`snap` with the record `ident` changed by `update`, one revision on."""
    record = get(snap, ident)
    return with_replaced(
        snap, record.model_copy(update={"rev": record.rev + 1, **update})
    )


def test_the_variable_question_shows_the_use_case_and_the_sentences_variables_cite(
    pay_snap_requirements,
):
    snap = pay_snap_requirements
    view, _ = shown(
        snap,
        "identify_variables",
        QuestionKey(action="identify_vulnerability_variables", subject="V-1"),
    )
    use_case = {s.text for s in snap.spans if s.document == snap.input.use_case.id}
    cited = {s.text for s in snap.spans if s.id == "SP-6"}
    assert texts(view.spans) == use_case | cited
    assert cited


def test_the_decomposition_shows_the_use_case_and_the_sentences_its_variable_cites(
    pay_snap_requirements,
):
    snap = pay_snap_requirements
    edited = revised(snap, "X-1", evidence=(EvidenceRef(kind="span", ref="SP-6"),))
    view, _ = shown(
        edited,
        "identify_variables",
        QuestionKey(action="decompose_variables", subject="X-1"),
    )
    use_case = {s.text for s in snap.spans if s.document == snap.input.use_case.id}
    cited = {s.text for s in snap.spans if s.id == "SP-6"}
    assert texts(view.spans) == use_case | cited
    assert cited


def test_the_variable_question_reads_the_sentences_its_variables_cite(
    pay_snap_requirements,
):
    snap = pay_snap_requirements
    edited = revised(snap, "X-5", evidence=(EvidenceRef(kind="span", ref="SP-6"),))
    assert variables_read(edited) != variables_read(snap)


def test_the_variable_question_ignores_the_provenance_of_its_variables(
    pay_snap_requirements,
):
    snap = pay_snap_requirements
    variable = get(snap, "X-1")
    again = variable.model_copy(update={"rev": variable.rev + 1, "derived_from": ()})
    assert variables_read(with_replaced(snap, again)) == variables_read(snap)
    assert listed_variables(snap)


def test_the_variable_actions_offer_no_extension():
    for action in ("identify_vulnerability_variables", "decompose_variables"):
        assert by_name(action).allowed_extensions == ()


def test_the_variable_question_shows_every_variable_a_reply_may_reuse(
    pay_snap_requirements,
):
    snap = pay_snap_requirements
    _, refs = shown(snap, "identify_variables", VARIABLES)
    assert {v.id for v in listed_variables(snap)} <= refs.elements
    assert {
        s.id for s in snap.spans if s.document == snap.input.use_case.id
    } <= refs.spans
