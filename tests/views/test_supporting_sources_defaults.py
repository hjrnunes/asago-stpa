"""What the question that fixes the scope shows of the supporting sources.

The procedure reads the use case and the supporting sources, and the question
asks once, so its view holds the sentences of the supporting sources without a
request. The other purpose questions still ask for them.
"""

from asago_stpa.aliasing import build_alias_table
from asago_stpa.method.registry import by_name
from asago_stpa.model.ledger import QuestionKey
from asago_stpa.views.project import project, view_ids


def shown(snap, family, key, ext=frozenset()):
    refs = view_ids(snap, family, key, ext)
    return project(snap, family, key, build_alias_table(snap, refs), ext), refs


def texts(lines) -> set[str]:
    return {line.text for line in lines}


def test_the_scope_question_shows_the_supporting_sources_unasked(
    pay_snap_requirements,
):
    snap = pay_snap_requirements
    key = QuestionKey(action="define_scope", subject=snap.input.use_case.id)
    view, refs = shown(snap, "define_purpose", key)
    note = {s.text for s in snap.spans if s.document != snap.input.use_case.id}
    assert note
    assert texts(view.supporting_sources) == note
    assert {"SP-6"} <= refs.spans
    assert by_name("define_scope").allowed_extensions == ()


def test_the_other_purpose_questions_still_ask_for_the_supporting_sources(
    pay_snap_requirements,
):
    snap = pay_snap_requirements
    key = QuestionKey(action="identify_stakeholders", subject="SCO-1")
    base, _ = shown(snap, "define_purpose", key)
    wide, _ = shown(snap, "define_purpose", key, frozenset({"supporting_sources"}))
    assert base.supporting_sources is None
    assert wide.supporting_sources
    assert by_name("identify_stakeholders").allowed_extensions == (
        "supporting_sources",
    )
