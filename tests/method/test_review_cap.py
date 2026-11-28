"""The cap on the rounds of a wording review.

An `adequate` verdict that carries a rewrite is accepted and the rewrite is
ignored. A question about the wording of one vulnerability takes at most
`MAX_REVIEW_ROUNDS` answers: after that it stays answered whatever the
vulnerability becomes, and the answer that completes the last round leaves a
finding when it rewrote the wording. The review never re-reviews a wording it
produced itself: the question that answers is not stale after its own rewrite.
"""

import json
from collections import Counter

import pytest
from contract.builders import payments_complete
from core_helpers import Case, asked, child_of, delta_of, flat_of, prepare, subject_of
from method_helpers import consequence_of
from pydantic import ValidationError
from stale_helpers import edit_delta

from asago_stpa.core import apply
from asago_stpa.delta import Edit
from asago_stpa.export.bundle import build_bundle
from asago_stpa.export.report import render_report
from asago_stpa.ledger.generate import questions_for, sync_ledger
from asago_stpa.logic.availability import ref_satisfied
from asago_stpa.logic.ledger_state import Change, mark_stale
from asago_stpa.method.common import ANSWER_REF
from asago_stpa.method.define_purpose import (
    MAX_REVIEW_ROUNDS,
    SETTLED_READ,
    WORDING_CRITERIA,
    _settled,
    review_rounds,
    vulnerability_read,
    wording_subjects,
)
from asago_stpa.method.registry import by_name
from asago_stpa.method.spec import Subject
from asago_stpa.model.base import ProvenanceRef, QuestionDeps
from asago_stpa.model.ledger import Answer, Budgets, QuestionKey
from asago_stpa.model.snapshot import Snapshot, get, with_added, with_replaced
from asago_stpa.runner import RunResult

REVIEW = "review_vulnerability_wording"
CONSTRAINTS = "derive_system_constraints"
RULE = "purpose.wording_review"
FIRST = WORDING_CRITERIA[0]
MESSAGE = (
    "the wording of V-1 was rewritten in review round 2; "
    "the cap of 2 rounds is reached and the wording stands"
)
ISSUES = ["The wording falls short."]
REWRITE = {"system": "The assistant", "condition": "The assistant pays twice."}
SPEC = by_name(REVIEW)


def key(vulnerability: str = "V-1", scope: str = FIRST) -> QuestionKey:
    return QuestionKey(action=REVIEW, subject=vulnerability, scope=scope)


def payload(adequate: bool, rewrite: dict | None = REWRITE) -> dict:
    return {
        "kind": "answer",
        "adequate": adequate,
        "issues": [] if adequate else ISSUES,
        **({} if rewrite is None else {"rewrite": rewrite}),
    }


# The validator of the reply.


@pytest.mark.parametrize("rewrite", [None, REWRITE], ids=["no-rewrite", "rewrite"])
def test_an_adequate_reply_that_names_an_issue_is_rejected(rewrite):
    with pytest.raises(ValidationError, match="an adequate wording names no issue"):
        SPEC.answer.validate({**payload(True, rewrite), "issues": ISSUES})


@pytest.mark.parametrize("rewrite", [None, REWRITE], ids=["no-rewrite", "rewrite"])
def test_a_reply_that_falls_short_without_an_issue_is_rejected(rewrite):
    reply = {**payload(False, rewrite), "issues": []}
    with pytest.raises(ValidationError, match="needs at least one issue"):
        SPEC.answer.validate(reply)


def test_an_adequate_reply_with_a_rewrite_is_accepted():
    content = SPEC.answer.validate(payload(True))
    assert content.adequate is True
    assert content.rewrite is not None


def test_a_reply_that_falls_short_with_an_issue_and_a_rewrite_is_accepted():
    content = SPEC.answer.validate(payload(False))
    assert (content.adequate, content.issues) == (False, tuple(ISSUES))
    assert content.rewrite is not None


# What the engine builds.


def with_answers(
    snap: Snapshot, counts: dict[QuestionKey, int], kind: str = "answer"
) -> Snapshot:
    """`snap` holding `count` answers of `kind` to each question of `counts`."""
    held = [asked_key for asked_key, count in counts.items() for _ in range(count)]
    return with_added(
        snap,
        *(
            Answer(
                id=f"ANS-{number}",
                question=question,
                request_id=f"req-{number}",
                content_digest=f"digest-{number}",
                payload_json=json.dumps({"kind": kind}),
                premises=QuestionDeps(),
            )
            for number, question in enumerate(held, 1)
        ),
    )


def reply(question: QuestionKey, tag: str, adequate: bool, rewrite: bool) -> dict:
    """The wire reply to `question`; each tag words the vulnerability another way."""
    wording = f"The assistant pays an invoice in way {tag}/{question.scope}."
    return flat_of(
        question,
        kind="answer",
        adequate=adequate,
        rewrite={"system": "The assistant", "condition": wording} if rewrite else None,
        issues=[] if adequate else ISSUES,
    )


def reviewed(
    snap: Snapshot,
    scopes: tuple[str, ...],
    tag: str,
    *,
    vulnerability: str = "V-1",
    adequate: bool = False,
    rewrite: bool = True,
) -> Snapshot:
    """`snap` after one request that asks the questions of `scopes` and gets a
    reply to each."""
    children = tuple(
        child_of(snap, REVIEW, vulnerability, scope, f"c{number}")
        for number, scope in enumerate(scopes, 1)
    )
    prepared = prepare(snap, children, request_id=f"req-{snap.rev}")
    case = Case(asked(snap, prepared), prepared)
    replies = {c.child: reply(c.key, tag, adequate, rewrite) for c in children}
    return apply(case.snap, delta_of(case, replies))


def touched(snap: Snapshot, tag: str) -> Snapshot:
    """`snap` after a step that rewrites the system of `V-1`."""
    return apply(snap, edit_delta(snap, "V-1", system=f"The assistant, {tag}"))


def start() -> Snapshot:
    return payments_complete().snapshot


def statuses(snap: Snapshot, vulnerability: str = "V-1") -> dict[str, str]:
    return {
        q.key.scope: q.status
        for q in snap.questions
        if q.key.action == REVIEW and q.key.subject == vulnerability
    }


def question_of(snap: Snapshot, scope: str, vulnerability: str = "V-1"):
    return next(q for q in snap.questions if q.key == key(vulnerability, scope))


def capped_findings(snap: Snapshot):
    return [f for f in snap.findings if f.rule == RULE and f.message == MESSAGE]


def of_cap(findings) -> list:
    """The findings of `findings` that report the last round."""
    return [f for f in findings if f.message.startswith("the wording of")]


def current(snap: Snapshot, vulnerability: str = "V-1") -> dict[str, str]:
    """The status that the ledger of `snap` would give each question about the
    vulnerability."""
    return {
        q.key.scope: q.status
        for q in questions_for(snap, SPEC)
        if q.key.subject == vulnerability
    }


def all_four(snap: Snapshot, tag: str, **options) -> Snapshot:
    return reviewed(snap, WORDING_CRITERIA, tag, **options)


def after_two_rounds() -> Snapshot:
    """Every question about `V-1` has had two answers, and `V-5` none."""
    second = touched(all_four(start(), "first"), "between")
    return all_four(second, "second")


# The rounds.


def test_a_round_is_an_answer_that_judges_the_wording():
    held = start()
    counts = {key("V-1", FIRST): 3, key("V-5", FIRST): 1}
    assert review_rounds(held) == Counter()
    assert review_rounds(with_answers(held, counts)) == Counter(counts)


@pytest.mark.parametrize("kind", ["unknown", "not_assessable", "not_applicable"])
def test_an_answer_that_ends_the_question_without_a_verdict_is_no_round(kind):
    held = with_answers(start(), {key(): 3}, kind)
    assert review_rounds(held) == Counter()
    (subject,) = (
        s for s in wording_subjects(held) if (s.key, s.scope) == ("V-1", FIRST)
    )
    assert subject.deps.collections == (vulnerability_read(get(held, "V-1")),)


def test_only_the_answers_to_the_wording_questions_are_rounds():
    other = QuestionKey(action=CONSTRAINTS, subject="V-1", scope="prevent")
    held = with_answers(start(), {other: 3, key(): 1})
    assert review_rounds(held) == Counter({key(): 1})


# What a question reads.


@pytest.mark.parametrize(
    ("rounds", "capped"),
    [(0, False), (1, False), (MAX_REVIEW_ROUNDS, True), (MAX_REVIEW_ROUNDS + 1, True)],
    ids=["none", "before-last", "last", "past-last"],
)
def test_a_question_stops_reading_the_wording_with_its_last_round(rounds, capped):
    held = with_answers(start(), {key(): rounds})
    live = vulnerability_read(get(held, "V-1"))
    (subject,) = (
        s for s in wording_subjects(held) if (s.key, s.scope) == ("V-1", FIRST)
    )
    expected = (("vulnerabilities", SETTLED_READ),) if capped else (live,)
    assert subject.deps.collections == expected
    assert subject.subjects == ("V-1",)


def test_the_cap_is_two_rounds():
    assert MAX_REVIEW_ROUNDS == 2


def test_a_capped_question_is_still_enumerated():
    before = [(s.key, s.scope, s.subjects) for s in wording_subjects(start())]
    held = with_answers(start(), {key(): MAX_REVIEW_ROUNDS})
    assert [(s.key, s.scope, s.subjects) for s in wording_subjects(held)] == before
    assert len(before) == 2 * len(WORDING_CRITERIA)


def test_only_the_question_with_its_rounds_is_capped():
    held = with_answers(
        start(),
        {
            key("V-1", FIRST): 2,
            key("V-1", WORDING_CRITERIA[1]): 1,
            key("V-5", FIRST): 1,
        },
    )
    found = {(s.key, s.scope): s.deps for s in wording_subjects(held)}
    settled = (("vulnerabilities", SETTLED_READ),)
    assert {at for at, deps in found.items() if deps.collections == settled} == {
        ("V-1", FIRST)
    }


def test_the_rounds_of_one_vulnerability_do_not_cap_another():
    held = with_answers(start(), {key("V-5", scope): 2 for scope in WORDING_CRITERIA})
    found = {(s.key, s.scope): s.deps.collections for s in wording_subjects(held)}
    settled = (("vulnerabilities", SETTLED_READ),)
    assert {at for at, read in found.items() if read == settled} == {
        ("V-5", scope) for scope in WORDING_CRITERIA
    }


def test_a_settled_subject_keeps_everything_but_the_read_of_the_wording():
    live = QuestionDeps(
        claims=frozenset({"X-1|domain"}),
        records=(("L-1", 2),),
        collections=(("vulnerabilities", "digest"),),
        spec_digest="spec-a",
        sources=(("doc-use-case", "source-digest"),),
    )
    subject = Subject(key="V-1", scope=FIRST, subjects=("V-1",), deps=live)
    settled = _settled(subject)
    assert settled.deps == live.model_copy(
        update={"collections": (("vulnerabilities", SETTLED_READ),)}
    )
    assert settled.model_copy(update={"deps": live}) == subject


# The question stays answered.


def test_a_question_with_one_round_goes_stale_when_the_wording_changes():
    held = all_four(start(), "first")
    assert statuses(held) == dict.fromkeys(WORDING_CRITERIA, "answered")
    assert set(statuses(touched(held, "again")).values()) == {"stale"}


def test_a_question_with_its_last_round_stays_answered_when_the_wording_changes():
    held = after_two_rounds()
    assert statuses(held) == dict.fromkeys(WORDING_CRITERIA, "answered")
    for tag in ("one", "two", "three"):
        held = touched(held, tag)
        assert statuses(held) == dict.fromkeys(WORDING_CRITERIA, "answered")
    assert get(held, "V-1").system == "The assistant, three"


@pytest.mark.parametrize("field", ["system", "condition"])
def test_a_rewrite_of_the_system_or_the_condition_leaves_a_capped_question(field):
    held = after_two_rounds()
    edit = edit_delta(held, "V-1", **{field: "A wording that no one asked about."})
    after = apply(held, edit)
    assert getattr(get(after, "V-1"), field) == "A wording that no one asked about."
    assert set(statuses(after).values()) == {"answered"}
    assert statuses(after, "V-5") == statuses(held, "V-5")


def test_the_questions_of_another_vulnerability_go_stale_as_before():
    held = reviewed(
        all_four(start(), "first"), WORDING_CRITERIA, "other", vulnerability="V-5"
    )
    after = apply(held, edit_delta(held, "V-5", system="The assistant, again"))
    assert set(statuses(after, "V-5").values()) == {"stale"}
    assert set(statuses(after, "V-1").values()) == {"answered"}


def test_the_ledger_keeps_a_capped_question_answered_and_stales_the_rest():
    first = all_four(start(), "first")
    second = touched(first, "between")
    held = reviewed(second, (FIRST,), "second")
    assert statuses(held) == {
        FIRST: "answered",
        **dict.fromkeys(WORDING_CRITERIA[1:], "stale"),
    }
    moved = with_replaced(
        held,
        get(held, "V-1").model_copy(
            update={"rev": get(held, "V-1").rev + 1, "condition": "Another."}
        ),
    )
    carried = current(moved)
    assert carried[FIRST] == "answered"
    assert {carried[scope] for scope in WORDING_CRITERIA[1:]} == {"stale"}
    assert statuses(sync_ledger(moved, Budgets())) == statuses(held)


def test_a_capped_question_stays_answered_after_a_sibling_rewrites():
    first = all_four(start(), "first")
    held = reviewed(touched(first, "between"), (FIRST,), "second")
    after = reviewed(held, (WORDING_CRITERIA[1],), "third")
    assert statuses(after) == {
        FIRST: "answered",
        WORDING_CRITERIA[1]: "answered",
        WORDING_CRITERIA[2]: "stale",
        WORDING_CRITERIA[3]: "stale",
    }


def test_a_change_of_the_method_stales_a_capped_question():
    held = after_two_rounds()
    row = question_of(held, FIRST)
    assert row.deps.spec_digest == ""
    old = row.deps.model_copy(update={"spec_digest": "spec-old"})
    marked = held.model_copy(
        update={
            "questions": tuple(
                q.model_copy(update={"deps": old}) if q.key == row.key else q
                for q in held.questions
            )
        }
    )
    again = current(marked)
    assert again[FIRST] == "stale"
    assert {again[scope] for scope in WORDING_CRITERIA[1:]} == {"answered"}
    hit = mark_stale(marked, Change(spec_digests=frozenset({"spec-old"})))
    assert statuses(hit)[FIRST] == "stale"
    assert {statuses(hit)[scope] for scope in WORDING_CRITERIA[1:]} == {"answered"}


# The review never reviews a wording it produced.


def test_a_question_is_not_stale_after_its_own_rewrite():
    after = reviewed(start(), (FIRST,), "first")
    assert (
        get(after, "V-1").condition
        == f"The assistant pays an invoice in way first/{FIRST}."
    )
    row = question_of(after, FIRST)
    assert row.status == "answered"
    assert (
        dict(row.deps.collections)["vulnerabilities"]
        == (vulnerability_read(get(after, "V-1"))[1])
    )
    assert ref_satisfied(after, ProvenanceRef(kind="answer", ref=row.answer, rev=0))


def test_four_criteria_answered_together_with_a_rewrite_none_goes_stale():
    after = all_four(start(), "first")
    assert statuses(after) == dict.fromkeys(WORDING_CRITERIA, "answered")
    assert get(after, "V-1").rev == len(WORDING_CRITERIA)
    assert get(after, "V-1").condition.endswith(f"first/{WORDING_CRITERIA[-1]}.")
    for scope in WORDING_CRITERIA:
        row = question_of(after, scope)
        assert row.deps == next(
            s.deps
            for s in wording_subjects(after)
            if (s.key, s.scope) == ("V-1", scope)
        )


def test_a_sibling_answered_in_an_earlier_request_goes_stale_on_the_rewrite():
    earlier = reviewed(
        start(), WORDING_CRITERIA[:3], "first", adequate=True, rewrite=False
    )
    assert set(statuses(earlier).values()) >= {"answered"}
    after = reviewed(earlier, WORDING_CRITERIA[3:], "second")
    assert statuses(after) == {
        **dict.fromkeys(WORDING_CRITERIA[:3], "stale"),
        WORDING_CRITERIA[3]: "answered",
    }


def test_an_edit_of_about_stales_none_of_the_questions():
    for held in (all_four(start(), "first"), after_two_rounds()):
        after = apply(held, edit_delta(held, "V-1", about=["X-1"]))
        assert get(after, "V-1").about == ("X-1",)
        assert statuses(after) == dict.fromkeys(WORDING_CRITERIA, "answered")


# A rewrite that comes with an adequate verdict.


def test_an_adequate_verdict_ignores_its_rewrite():
    subject = subject_of(start(), key())
    delta = consequence_of(SPEC, start(), payload(True), subject)
    assert delta.edits == ()
    assert [f.id for f in delta.findings] == ["n1"]


def test_an_adequate_verdict_with_a_rewrite_leaves_the_vulnerability_alone():
    before = start()
    after = reviewed(before, (FIRST,), "first", adequate=True, rewrite=True)
    assert get(after, "V-1") == get(before, "V-1")
    assert question_of(after, FIRST).status == "answered"
    assert of_cap(after.findings) == []


def test_a_verdict_that_falls_short_applies_its_rewrite():
    subject = subject_of(start(), key())
    delta = consequence_of(SPEC, start(), payload(False), subject)
    held = get(start(), "V-1")
    assert delta.edits == (
        Edit(
            id="V-1",
            rev=held.rev,
            fields=(("condition", json.dumps(REWRITE["condition"])),),
        ),
    )
    assert of_cap(delta.findings) == []


# The finding of the last round.


def finding_after(rounds: int, reply_payload: dict, vulnerability: str = "V-1"):
    held = with_answers(start(), {key(vulnerability): rounds})
    subject = subject_of(held, key(vulnerability))
    return of_cap(consequence_of(SPEC, held, reply_payload, subject).findings)


def test_the_answer_that_completes_the_last_round_leaves_a_finding():
    (finding,) = finding_after(MAX_REVIEW_ROUNDS - 1, payload(False))
    assert finding.rule == RULE
    assert (finding.kind, finding.severity, finding.status) == (
        "review",
        "info",
        "open",
    )
    assert finding.subjects == ("V-1",)
    assert finding.message == MESSAGE
    assert finding.dependencies == QuestionDeps()
    assert finding.derived_from == (ANSWER_REF,)
    assert finding.id == "n2"


@pytest.mark.parametrize("rounds", [0, 2, 3])
def test_no_finding_comes_in_another_round(rounds):
    assert finding_after(rounds, payload(False)) == []


def test_an_answer_that_ended_a_question_unknown_is_no_earlier_round():
    held = with_answers(start(), {key(): 1}, "unknown")
    subject = subject_of(held, key())
    delta = consequence_of(SPEC, held, payload(False), subject)
    assert of_cap(delta.findings) == []
    assert delta.edits != ()


def test_no_finding_comes_from_an_adequate_verdict():
    assert finding_after(MAX_REVIEW_ROUNDS - 1, payload(True)) == []
    assert finding_after(MAX_REVIEW_ROUNDS - 1, payload(True, None)) == []


def test_no_finding_comes_from_a_verdict_without_a_rewrite():
    assert finding_after(MAX_REVIEW_ROUNDS - 1, payload(False, None)) == []


def test_no_finding_comes_from_a_rewrite_that_changes_nothing():
    held = get(start(), "V-1")
    same = {"system": held.system, "condition": held.condition}
    assert finding_after(MAX_REVIEW_ROUNDS - 1, payload(False, same)) == []


@pytest.mark.parametrize("field", ["system", "condition"])
def test_a_rewrite_of_either_field_leaves_the_finding(field):
    held = get(start(), "V-1")
    changed = {"system": held.system, "condition": held.condition, field: "Changed."}
    (finding,) = finding_after(MAX_REVIEW_ROUNDS - 1, payload(False, changed))
    assert finding.message == MESSAGE


def test_the_finding_names_the_vulnerability_the_question_is_about():
    (finding,) = finding_after(MAX_REVIEW_ROUNDS - 1, payload(False), "V-5")
    assert finding.subjects == ("V-5",)
    assert finding.message == MESSAGE.replace("V-1", "V-5")


def test_the_finding_and_the_count_finding_hold_different_handles():
    held = with_answers(start(), {key(): MAX_REVIEW_ROUNDS - 1})
    delta = consequence_of(SPEC, held, payload(False), subject_of(held, key()))
    assert [f.id for f in delta.findings] == ["n1", "n2"]
    assert [f.message.split(";")[0] for f in delta.findings] == [
        "the vulnerability count is 2",
        "the wording of V-1 was rewritten in review round 2",
    ]


def test_four_criteria_leave_one_finding_for_the_vulnerability():
    after = after_two_rounds()
    (finding,) = capped_findings(after)
    assert (finding.status, finding.subjects) == ("open", ("V-1",))


def test_the_finding_stays_open_after_later_edits():
    held = after_two_rounds()
    (finding,) = capped_findings(held)
    for edited in (
        apply(held, edit_delta(held, "V-1", about=["X-1"])),
        touched(held, "later"),
        apply(held, edit_delta(held, "V-1", losses=["L-1"])),
    ):
        (kept,) = capped_findings(edited)
        assert kept == finding
        assert kept.status == "open"


def test_the_answer_of_the_last_round_binds_to_the_dependencies_of_its_question():
    held = after_two_rounds()
    assert Counter(review_rounds(held).values()) == {MAX_REVIEW_ROUNDS: 4}
    for scope in WORDING_CRITERIA:
        row = question_of(held, scope)
        latest = next(a for a in held.answers if a.id == row.answer)
        assert latest.premises == row.deps
        assert row.deps.collections == (("vulnerabilities", SETTLED_READ),)
        assert ref_satisfied(held, ProvenanceRef(kind="answer", ref=latest.id, rev=0))


def test_the_finding_stands_in_the_analysis_and_the_report():
    held = after_two_rounds()
    bundle = build_bundle(RunResult(snapshot=held), held.input, Budgets())
    assert [
        f.message
        for f in bundle.snapshot.findings
        if f.rule == RULE and "round" in f.message
    ] == [MESSAGE]
    report = render_report(bundle)
    assert "**purpose.wording_review** (review)" in report
    assert f"{MESSAGE} [subjects: V-1]" in report
    (line,) = (row for row in report.splitlines() if "review round 2" in row)
    assert line.endswith(" [subjects: V-1]")
    assert " (open, info): the wording of V-1 was rewritten" in line
    assert json.loads(bundle.model_dump_json())["snapshot"]["findings"]
