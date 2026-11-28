"""Tests that the engine hands a consequence the whole snapshot, history included.

A consequence counts what earlier answers made: the check of contradictory
judgements counts the corrections a question had on its table from the judgements
of its answers before. A consequence that read the live snapshot would count none,
and the check would reopen a question for ever.
"""

from core_helpers import RISK_SPEC, case_risk, flat_of, submission, use_spec
from logic.logic_helpers import answer_record, deps_v, ref

from asago_stpa.core import _stepped, compile_submission
from asago_stpa.delta import CandidateDelta
from asago_stpa.method.registry import by_name
from asago_stpa.method.spec import Subject
from asago_stpa.model.ledger import QuestionDeps, QuestionKey
from asago_stpa.model.snapshot import Snapshot, get, with_added

ASKED = QuestionKey(action="decompose_variables", subject="V-1")
SPENT = "X-9"


def _spent(snap: Snapshot) -> Snapshot:
    """`ANS-H1` is replaced by `ANS-H2`, and `X-9`, a copy of `X-1` that nothing
    names, cites `ANS-H1`."""
    answers = (
        answer_record("ANS-H1", ASKED, deps_v(1)),
        answer_record("ANS-H2", ASKED, deps_v(1)),
    )
    held = get(snap, "X-1")
    cited = held.model_copy(
        update={"id": SPENT, "derived_from": (ref("answer", "ANS-H1"),)}
    )
    return with_added(snap, *answers, cited)


def _watching(seen: list[Snapshot]):
    def watch(snap, *_):
        seen.append(snap)
        return CandidateDelta()

    return watch


def test_the_consequence_of_an_answer_reads_the_whole_snapshot(monkeypatch):
    seen: list[Snapshot] = []
    use_spec(
        monkeypatch, "define_scope", **{**RISK_SPEC, "consequence": _watching(seen)}
    )
    snap, prepared = case_risk()
    (key,) = prepared.children
    reply = flat_of(key, kind="answer", risk="R1", summary="see R1")
    compile_submission(_spent(snap), prepared, submission(prepared, c1=reply))
    (read,) = seen
    assert SPENT in {v.id for v in read.variables}


def test_the_consequence_of_a_run_reads_the_whole_snapshot():
    seen: list[Snapshot] = []
    spec = by_name("derive_ucas").model_copy(update={"consequence": _watching(seen)})
    snap, _ = case_risk()
    spent = _spent(snap)
    subject = Subject(key="CA-1", subjects=("CA-1",), deps=QuestionDeps())
    _stepped(spent, spec, subject, 0)
    (read,) = seen
    assert SPENT in {v.id for v in read.variables}
