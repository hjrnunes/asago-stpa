"""Stage 4 judges each action several times and keeps what a majority of the
votes agree on."""

from helpers import FakeAcquirer
from s4_helpers import cond, judgement, region, replies, run_stage

from asago_stpa.pipeline.schemas.s4 import FunctionNeedOut
from asago_stpa.pipeline.stage import Limits

FAMILY = "stage4_judge_action"
SCOPES = ("v1", "v2", "v3")
HAZARD = judgement("CA-1", (region("not_provided"),))
SAFE = judgement("CA-1", ())
# Excluded over the other rows only, so the hazard of the first vote has no vote
# against it in its own rows.
ELSEWHERE = judgement(
    "CA-1",
    (region("not_provided", (cond("X-1", "yes"),), verdict="excluded", vulns=()),),
)
BROKEN = "{}"


def voted(*scoped: str, action: str = "CA-1") -> dict[str, list[str]]:
    """The replies of the votes of one action, in vote order."""
    return {f"{FAMILY}|{action}|{s}": [r] for s, r in zip(SCOPES, scoped, strict=False)}


def both_actions(first: dict[str, list[str]]) -> dict[str, list[str]]:
    """`first` for CA-1 and three equal votes for CA-2."""
    plain = replies()[f"{FAMILY}|CA-2|"][0]
    return replies(first | voted(plain, plain, plain, action="CA-2"))


def run(extra: dict[str, list[str]], **kw):
    return run_stage(FakeAcquirer(both_actions(extra), **kw), limits=Limits())


def ucas_of(snap, action: str = "CA-1"):
    return [u for u in snap.ucas if u.action == action]


def consensus_findings(snap):
    return [f for f in snap.findings if f.rule == "uca.vote_consensus"]


def test_the_default_is_three_votes():
    assert Limits().stage4_votes == 3
    assert [Limits(stage4_votes=n).stage4_votes for n in (1, 5)] == [1, 5]


def test_one_vote_asks_once_with_the_empty_scope():
    acquirer = FakeAcquirer(replies())
    run_stage(acquirer, limits=Limits(stage4_votes=1))
    asked = [r.children[0] for r in acquirer.requests if r.family == FAMILY]
    assert asked == [f"{FAMILY}|CA-1|", f"{FAMILY}|CA-2|"]


def test_three_votes_ask_the_same_prompt_under_three_scopes():
    acquirer = FakeAcquirer(both_actions(voted(HAZARD, HAZARD, HAZARD)))
    result = run_stage(acquirer, limits=Limits())
    asked = [r for r in acquirer.requests if r.family == FAMILY]
    assert sorted(r.children[0] for r in asked) == sorted(
        f"{FAMILY}|{a}|{s}" for a in ("CA-1", "CA-2") for s in SCOPES
    )
    for action in ("CA-1", "CA-2"):
        mine = [r for r in asked if f"|{action}|" in r.children[0]]
        assert len({(r.system, r.user) for r in mine}) == 1
    assert result.requests == 8


def test_every_vote_is_a_question_and_an_answer_in_vote_order():
    snap = run(voted(HAZARD, HAZARD, HAZARD)).snapshot
    keys = [q.key.text() for q in snap.questions if q.key.action == FAMILY]
    assert keys == [f"{FAMILY}|{a}|{s}" for a in ("CA-1", "CA-2") for s in SCOPES]
    regions = [j for j in snap.region_judgements if j.action == "CA-1"]
    refs = [j.derived_from[0].ref for j in regions]
    assert refs == sorted(refs, key=lambda r: int(r.split("-")[1]))
    assert len(set(refs)) == 3


def test_three_agreeing_votes_give_the_uca_that_cites_all_three():
    snap = run(voted(HAZARD, HAZARD, HAZARD)).snapshot
    (uca,) = [u for u in ucas_of(snap) if u.type == "not_provided"]
    assert len(uca.from_judgements) == 3
    assert [r.kind for r in uca.derived_from] == ["answer"] * 3 + ["deterministic"]
    assert not consensus_findings(snap)


def test_two_of_three_hazardous_votes_keep_the_uca_and_cite_those_two():
    snap = run(voted(HAZARD, SAFE, HAZARD)).snapshot
    (uca,) = [u for u in ucas_of(snap) if u.type == "not_provided"]
    assert len(uca.from_judgements) == 2
    answers = [r.ref for r in uca.derived_from if r.kind == "answer"]
    assert len(answers) == 2
    by_id = {a.id: a.question.scope for a in snap.answers}
    assert [by_id[a] for a in answers] == ["v1", "v3"]
    assert not consensus_findings(snap)


def test_one_hazardous_vote_against_two_safe_ones_is_outvoted_with_a_finding():
    snap = run(voted(HAZARD, SAFE, SAFE)).snapshot
    assert [u for u in ucas_of(snap) if u.type == "not_provided"] == []
    (note,) = consensus_findings(snap)
    assert note.subjects == ("CA-1",) and note.severity == "info"
    assert note.message.startswith("CA-1 vote consensus: 2 cells")
    assert "fewer than 2 of the 3 votes that answered agreed (3 asked)" in note.message


def test_a_hazard_that_two_votes_leave_undecided_is_dropped_with_a_finding():
    snap = run(voted(HAZARD, ELSEWHERE, ELSEWHERE)).snapshot
    assert [u for u in ucas_of(snap) if u.type == "not_provided"] == []
    assert len(consensus_findings(snap)) == 1


def test_a_hazardous_and_an_excluded_vote_with_a_failed_one_leave_no_uca():
    snap = run(voted(HAZARD, SAFE, BROKEN)).snapshot
    assert [u for u in ucas_of(snap) if u.type == "not_provided"] == []
    (note,) = consensus_findings(snap)
    assert "fewer than 2 of the 2 votes that answered agreed (3 asked)" in note.message


def test_a_failed_vote_leaves_two_that_must_agree():
    snap = run(voted(HAZARD, BROKEN, HAZARD)).snapshot
    assert [u.type for u in ucas_of(snap) if u.type == "not_provided"] == [
        "not_provided"
    ]
    states = {q.key.scope: q.status for q in snap.questions if q.key.subject == "CA-1"}
    assert states["v2"] == "unknown" and states["v1"] == "answered"


def test_one_answer_left_of_three_stands_alone():
    snap = run(voted(BROKEN, HAZARD, BROKEN)).snapshot
    assert [u.type for u in ucas_of(snap) if u.type == "not_provided"] == [
        "not_provided"
    ]


def test_no_vote_answering_leaves_the_action_unassessed():
    snap = run(voted(BROKEN, BROKEN, BROKEN)).snapshot
    assert ucas_of(snap) == []
    (note,) = [
        f
        for f in snap.findings
        if f.rule == "uca.unassessed_cells" and f.subjects == ("CA-1",)
    ]
    assert note.message.startswith("CA-1 has no UCAs:")
    assert ucas_of(snap, "CA-2")


def test_the_bytes_do_not_depend_on_which_vote_ends_first():
    replied = voted(HAZARD, SAFE, HAZARD)
    key = f"{FAMILY}|CA-1|"
    early = run(replied, delays={key + "v1": 0.06, key + "v2": 0.03}).snapshot
    late = run(replied, delays={key + "v3": 0.06, key + "v2": 0.03}).snapshot
    assert early.model_dump_json() == late.model_dump_json()


NEED = FunctionNeedOut(
    context=(cond("X-1", "no"),),
    function_refs=("F-1",),
    verdict="needed",
    rationale="x",
)


def conflicts_of(extra):
    snap = run(extra).snapshot
    return {c.kind for c in snap.control_conflicts if c.action == "CA-1"}


def test_a_function_two_of_three_votes_need_makes_the_function_conflict():
    needing = judgement("CA-1", (region("provided"),), needs=(NEED,))
    plain = judgement("CA-1", (region("provided"),))
    found = conflicts_of(voted(needing, plain, needing))
    assert found == {"function_and_vulnerability"}


def test_a_function_only_one_vote_needs_makes_no_function_conflict():
    needing = judgement("CA-1", (region("provided"),), needs=(NEED,))
    plain = judgement("CA-1", (region("provided"),))
    assert conflicts_of(voted(needing, plain, plain)) == set()


def test_the_function_judgements_of_every_vote_are_stored():
    needing = judgement("CA-1", (region("provided"),), needs=(NEED,))
    plain = judgement("CA-1", (region("provided"),))
    snap = run(voted(needing, plain, plain)).snapshot
    assert len([f for f in snap.function_judgements if f.action == "CA-1"]) == 1


def test_a_gate_note_of_a_vote_names_the_vote():
    bad = judgement("CA-1", (region("provided", context=()),))
    snap = run(voted(bad, HAZARD, HAZARD)).snapshot
    rejected = [f for f in snap.findings if f.rule == "uca.gate_rejected"]
    assert len(rejected) == 1 and rejected[0].message.endswith("(vote 1)")


def test_a_contradiction_inside_one_vote_is_not_made_by_two_votes():
    snap = run(voted(HAZARD, SAFE, HAZARD)).snapshot
    assert not [f for f in snap.findings if f.rule == "uca.contradictory_judgements"]
