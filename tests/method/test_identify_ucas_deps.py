"""Tests for what the findings of the unsafe-control-action actions read.

A finding that a check raises reads what the subject of the check read, and the
tables whose new records could settle it, so it goes stale when the check must
run again. A finding that a model answer raised reads what its question read. The
end-to-end tests make each finding through the engine (`compile_submission`,
`run_deterministic` and `apply`), never by hand.
"""

import json
import re
from collections import Counter

from core_helpers import case_of, child_of, delta_of, flat_of
from ledger import ledger_helpers as h
from method_helpers import consequence_of

from asago_stpa.aliasing import ViewRefs, build_alias_table
from asago_stpa.core import apply, run_deterministic
from asago_stpa.delta import CandidateDelta, Edit, NewRecord
from asago_stpa.method.common import collection, deps, domain_claim, related_ucas
from asago_stpa.method.registry import by_name
from asago_stpa.model.base import QuestionDeps, Record, cube
from asago_stpa.model.findings import Finding
from asago_stpa.model.snapshot import TABLES, Snapshot, get, with_added, with_replaced
from asago_stpa.model.ucas import FunctionJudgement, RegionJudgement

TABLE = "build_context_table"
CONTRADICTORY = "check_contradictory_judgements"
CONFLICTS = "check_control_conflicts"
UNASSESSED = "check_unassessed_cells"
EXPLAIN = "explain_uncited_vulnerabilities"

DOMAIN_UNKNOWN = "uca.domain_unknown"
COVERING = "uca.table_covering"
DISPUTED = "uca.contradictory_judgements"
CONTROL = "uca.control_conflict"
FUNCTIONAL = "uca.functional_conflict"
UNASSESSED_CELLS = "uca.unassessed_cells"
UNCITED = "uca.vulnerability_uncited"
UNRELATED = "inputs.risk_incomplete"

HANDLE = re.compile(r"^n[0-9]+$")
JUDGED = ("CA-1", "CT-1", "RJ-1", "RJ-2", "FJ-1")
SPOKEN_FOR = ("vulnerabilities", "region_judgements")


# What each check read, written out from the tables.


def _reads(
    snap: Snapshot,
    records: tuple[str, ...],
    tables: tuple[str, ...] = (),
    claims: tuple[str, ...] = (),
) -> QuestionDeps:
    """The records at their revisions, the tables as they stand, the claim pairs
    and every source document."""
    named = tuple(collection(name, getattr(snap, name)) for name in tables)
    held = deps(snap, (get(snap, item) for item in records), named)
    return held.model_copy(update={"claims": frozenset(claims)})


def _findings(name: str, snap: Snapshot, payload: dict | None = None):
    """What the first subject of the action `name` finds on `snap`."""
    return consequence_of(by_name(name), snap, payload).findings


def _bumped(snap: Snapshot, item_id: str, **changes) -> Snapshot:
    """`snap` with the record `item_id` replaced by its next revision."""
    current = get(snap, item_id)
    held = current.model_copy(update={"rev": current.rev + 1, **changes})
    return with_replaced(snap, held)


def _uncited() -> dict:
    return {"kind": "answer", "disposition": "gap", "ucas": [], "reason": "Unsaid."}


def _domains(*variables: str) -> tuple[str, ...]:
    return tuple(f"{variable}|domain" for variable in variables)


# The notes on a table read the selection, its variables and their domains.

SELECTED = ("CA-1", "CSN-1", "X-1", "X-2", "X-4")


def test_a_variable_left_out_reads_what_the_table_was_built_from(
    pay_snapshot_unknown_domain,
):
    snap = pay_snapshot_unknown_domain
    (found,) = _findings(TABLE, snap)
    assert found.rule == DOMAIN_UNKNOWN
    assert found.dependencies == _reads(
        snap, SELECTED, ("claim_resolutions",), _domains("X-1", "X-2", "X-4")
    )


def test_a_note_on_the_table_reads_the_revisions_the_table_was_built_from(
    pay_snapshot_unknown_domain,
):
    snap = _bumped(_bumped(pay_snapshot_unknown_domain, "CSN-1"), "X-4")
    (found,) = _findings(TABLE, snap)
    assert found.dependencies.records == (
        ("CA-1", 0),
        ("CSN-1", 1),
        ("X-1", 0),
        ("X-2", 0),
        ("X-4", 1),
    )


def test_a_note_names_no_collection_that_no_change_can_name(
    pay_snapshot_unknown_domain,
):
    (found,) = _findings(TABLE, pay_snapshot_unknown_domain)
    assert [name for name, _ in found.dependencies.collections] == ["claim_resolutions"]


def test_a_covering_table_reads_what_it_was_built_from(pay_snapshot_covering):
    snap = pay_snapshot_covering
    (found,) = _findings(TABLE, snap)
    assert found.rule == COVERING
    assert found.dependencies == _reads(
        snap,
        ("CA-1", "CSN-1", "X-1", "X-2", "X-3", "X-4"),
        ("claim_resolutions",),
        _domains("X-1", "X-2", "X-3", "X-4"),
    )


def test_a_variable_the_selection_does_not_hold_is_no_domain_a_note_reads(
    pay_snapshot_unknown_domain,
):
    (found,) = _findings(TABLE, pay_snapshot_unknown_domain)
    assert "X-3|domain" not in found.dependencies.claims


# The judgements that contradict each other.


def test_a_contradiction_reads_the_judgements_of_its_table(
    pay_snapshot_contradictory,
):
    snap = pay_snapshot_contradictory
    (found,) = _findings(CONTRADICTORY, snap)
    assert found.rule == DISPUTED
    assert found.dependencies == _reads(snap, ("CA-1", "CT-1", "RJ-1", "RJ-2"))


def test_a_contradiction_reads_the_revision_of_each_judgement(
    pay_snapshot_contradictory,
):
    snap = _bumped(pay_snapshot_contradictory, "RJ-2")
    (found,) = _findings(CONTRADICTORY, snap)
    assert found.dependencies.records == (
        ("CA-1", 0),
        ("CT-1", 0),
        ("RJ-1", 0),
        ("RJ-2", 1),
    )


def _beside(snap: Snapshot) -> Snapshot:
    """`snap` with a second action `CA-2`, its table `CT-2` and a hazardous
    judgement `RJ-9` of it."""
    action = get(snap, "CA-1").model_copy(update={"id": "CA-2", "label": "send"})
    table = get(snap, "CT-1").model_copy(update={"id": "CT-2", "action": "CA-2"})
    other = _judgement(
        "RJ-9",
        "provided",
        "hazardous",
        {"X-1": ["revoked"]},
        action="CA-2",
        table="CT-2",
    )
    return with_added(snap, action, table, other)


def test_a_contradiction_reads_no_judgement_of_another_table(
    pay_snapshot_contradictory,
):
    snap = _beside(pay_snapshot_contradictory)
    (found,) = _findings(CONTRADICTORY, snap)
    assert "RJ-9" not in {item for item, _ in found.dependencies.records}


# The conflicts of the cells.


def test_every_conflict_reads_the_judgements_and_the_regions_added_later(
    pay_snapshot_judged,
):
    snap = pay_snapshot_judged
    found = _findings(CONFLICTS, snap)
    assert [f.rule for f in found] == [CONTROL, CONTROL, FUNCTIONAL]
    for finding in found[:2]:
        assert finding.dependencies == _reads(snap, JUDGED, SPOKEN_FOR)


def test_a_conflict_with_a_function_also_reads_the_function_judgements_added_later(
    pay_snapshot_judged,
):
    snap = pay_snapshot_judged
    functional = _findings(CONFLICTS, snap)[2]
    assert functional.dependencies == _reads(
        snap, JUDGED, (*SPOKEN_FOR, "function_judgements")
    )


def test_a_conflict_reads_the_revision_of_each_judgement(pay_snapshot_judged):
    snap = _bumped(pay_snapshot_judged, "FJ-1")
    for finding in _findings(CONFLICTS, snap):
        assert ("FJ-1", 1) in finding.dependencies.records


# The cells no region decides.


def test_each_unassessed_type_reads_the_judgements_and_the_regions_added_later(
    pay_snapshot_provided,
):
    snap = pay_snapshot_provided
    found = _findings(UNASSESSED, snap)
    assert len(found) == 5
    assert {f.rule for f in found} == {UNASSESSED_CELLS}
    for finding in found:
        assert finding.dependencies == _reads(
            snap, ("CA-1", "CT-1", "RJ-1"), SPOKEN_FOR
        )


def test_a_table_no_region_judges_reads_the_table_alone(pay_snapshot_tabled):
    snap = pay_snapshot_tabled
    for finding in _findings(UNASSESSED, snap):
        assert finding.dependencies == _reads(snap, ("CA-1", "CT-1"), SPOKEN_FOR)


# The vulnerabilities no unsafe control action cites.


def test_a_gap_reads_what_its_question_read(pay_snapshot_uncited):
    snap = pay_snapshot_uncited
    (found,) = _findings(EXPLAIN, snap, _uncited())
    assert found.rule == UNCITED
    reached = related_ucas(snap, get(snap, "V-5"))
    expected = deps(
        snap,
        (get(snap, "V-5"),),
        (
            collection("ucas", reached),
            collection("control_actions", snap.control_actions),
        ),
    )
    assert found.dependencies == expected
    (asked,) = by_name(EXPLAIN).enumerate(snap)
    assert found.dependencies == asked.deps


def test_a_gap_reads_the_revision_its_question_read(pay_snapshot_uncited):
    snap = _bumped(pay_snapshot_uncited, "V-5")
    (found,) = _findings(EXPLAIN, snap, _uncited())
    assert found.dependencies.records == (("V-5", 1),)


# End to end: a finding goes stale with what it read.


def _ran(snap: Snapshot, name: str) -> Snapshot:
    """`snap` after the engine ran the deterministic action `name`."""
    return apply(snap, run_deterministic(snap, h.item(snap, name)))


def _disputed(snap: Snapshot) -> Snapshot:
    """`snap` after the engine ran the check of the contradictions, which sends
    the question of the judging action back."""
    return _ran(h.open_rows(snap, "judge_providing"), CONTRADICTORY)


def _answered(snap: Snapshot, name: str, reply: dict) -> Snapshot:
    """`snap` after the engine compiled and applied `reply` to the one question
    of the action `name`."""
    opened = h.open_rows(snap, name)
    (subject,) = by_name(name).enumerate(opened)
    child = child_of(opened, name, subject.key, subject.scope)
    case = case_of(opened, (child,), aliases=build_alias_table(opened, ViewRefs()))
    wire = flat_of(child.key, **reply)
    return apply(case.snap, delta_of(case, {child.child: wire}))


def _with_unrelated(snap: Snapshot) -> Snapshot:
    """`snap` with an open finding that reads a table no delta here touches."""
    other = Finding(
        id="FND-9",
        rule=UNRELATED,
        kind="coverage_gap",
        severity="warning",
        subjects=(),
        dependencies=QuestionDeps(collections=(("risk_dispositions", "x"),)),
        status="open",
        message="A risk is incomplete.",
    )
    return with_added(snap, other)


def _adding(snap: Snapshot, *records: Record) -> CandidateDelta:
    """The delta that adds `records`, whose ids are their handles."""
    return CandidateDelta(
        base_rev=snap.rev,
        new=tuple(NewRecord(handle=r.id, record=r) for r in records),
    )


def _editing(snap: Snapshot, item_id: str, **fields) -> CandidateDelta:
    """The delta that sets `fields` of a record at the revision it holds."""
    edit = Edit(
        id=item_id,
        rev=get(snap, item_id).rev,
        fields=tuple((name, json.dumps(value)) for name, value in fields.items()),
    )
    return CandidateDelta(base_rev=snap.rev, edits=(edit,))


def _claiming(snap: Snapshot, variable: str) -> CandidateDelta:
    """The delta that adds a domain claim about `variable`."""
    claim = domain_claim("n1", variable, {"yes", "no"}, (), ())
    return CandidateDelta(base_rev=snap.rev, claims=(claim,))


def _copy_of(snap: Snapshot, item_id: str, **changes) -> Record:
    """The record `item_id` as a new record under a handle."""
    return get(snap, item_id).model_copy(update={"id": "n1", "rev": 0, **changes})


def _judgement(
    judgement_id: str,
    type_: str,
    verdict: str,
    context: dict[str, list[str]],
    vulnerabilities: tuple[str, ...] = ("V-1",),
    **fields,
) -> RegionJudgement:
    """A region judgement of `CA-1` over `CT-1`."""
    held = {
        "id": judgement_id,
        "action": "CA-1",
        "table": "CT-1",
        "type": type_,
        "cube": cube(context),
        "parameter": None,
        "timing": None,
        "duration": None,
        "verdict": verdict,
        "vulnerabilities": vulnerabilities,
        "scope_assumptions": (),
        "rationale": "Judged for the test.",
    }
    return RegionJudgement(**{**held, **fields})


def _need(function_id: str) -> FunctionJudgement:
    return FunctionJudgement(
        id=function_id,
        action="CA-1",
        table="CT-1",
        cube=cube({"X-1": ["delegated"]}),
        functions=("F-1",),
        verdict="not_needed",
        rationale="Judged for the test.",
    )


def _standing(snap: Snapshot) -> Counter[tuple[str, str]]:
    """How many findings of each rule hold each status."""
    return Counter((f.rule, f.status) for f in snap.findings)


def _reads_only_the_snapshot(snap: Snapshot, finding: Finding) -> None:
    """The finding reads no handle and each record at the revision `snap` holds,
    and every collection it reads is a table that a change can name."""
    reads = finding.dependencies
    assert reads != QuestionDeps()
    for record_id, rev in reads.records:
        assert not HANDLE.match(record_id)
        assert get(snap, record_id).rev == rev
    assert all(name in dict(TABLES) for name, _ in reads.collections)


def test_the_findings_of_each_run_read_the_snapshot_they_are_stored_in(
    pay_snapshot_unknown_domain,
    pay_snapshot_covering,
    pay_snapshot_contradictory,
    pay_snapshot_judged,
    pay_snapshot_provided,
    pay_snapshot_uncited,
):
    ran = (
        _ran(pay_snapshot_unknown_domain, TABLE),
        _ran(pay_snapshot_covering, TABLE),
        _disputed(pay_snapshot_contradictory),
        _ran(pay_snapshot_judged, CONFLICTS),
        _ran(pay_snapshot_provided, UNASSESSED),
        _answered(pay_snapshot_uncited, EXPLAIN, _uncited()),
    )
    rules = {f.rule for snap in ran for f in snap.findings}
    assert rules == {
        DOMAIN_UNKNOWN,
        COVERING,
        DISPUTED,
        CONTROL,
        FUNCTIONAL,
        UNASSESSED_CELLS,
        UNCITED,
    }
    for snap in ran:
        for finding in snap.findings:
            _reads_only_the_snapshot(snap, finding)


# The notes on a table.


def test_a_domain_given_later_stales_the_note_on_the_table(
    pay_snapshot_unknown_domain,
):
    snap = _with_unrelated(_ran(pay_snapshot_unknown_domain, TABLE))
    assert _standing(snap) == {(DOMAIN_UNKNOWN, "open"): 1, (UNRELATED, "open"): 1}
    after = apply(snap, _claiming(snap, "X-4"))
    assert _standing(after) == {(DOMAIN_UNKNOWN, "stale"): 1, (UNRELATED, "open"): 1}


def test_a_domain_of_a_variable_the_table_lacks_leaves_the_note_open(
    pay_snapshot_unknown_domain,
):
    snap = _ran(pay_snapshot_unknown_domain, TABLE)
    after = apply(snap, _claiming(snap, "X-3"))
    assert _standing(after) == {(DOMAIN_UNKNOWN, "open"): 1}


def test_a_new_selection_of_the_action_stales_the_note_on_the_table(
    pay_snapshot_unknown_domain,
):
    snap = _ran(pay_snapshot_unknown_domain, TABLE)
    after = apply(snap, _editing(snap, "CSN-1", variables=["X-1", "X-2"]))
    assert _standing(after) == {(DOMAIN_UNKNOWN, "stale"): 1}


def test_editing_a_domain_stales_the_covering_note(pay_snapshot_covering):
    snap = _with_unrelated(_ran(pay_snapshot_covering, TABLE))
    assert _standing(snap) == {(COVERING, "open"): 1, (UNRELATED, "open"): 1}
    after = apply(snap, _editing(snap, "CL-1", rationale="Revised."))
    assert _standing(after) == {(COVERING, "stale"): 1, (UNRELATED, "open"): 1}


def test_a_record_no_table_read_leaves_the_notes_open(pay_snapshot_covering):
    snap = _ran(pay_snapshot_covering, TABLE)
    after = apply(snap, _adding(snap, _copy_of(snap, "E-1")))
    assert _standing(after) == {(COVERING, "open"): 1}


# The contradiction.


def test_editing_a_disputed_judgement_stales_the_contradiction(
    pay_snapshot_contradictory,
):
    snap = _with_unrelated(_disputed(pay_snapshot_contradictory))
    assert _standing(snap) == {(DISPUTED, "open"): 1, (UNRELATED, "open"): 1}
    after = apply(snap, _editing(snap, "RJ-2", verdict="hazardous"))
    assert _standing(after) == {(DISPUTED, "stale"): 1, (UNRELATED, "open"): 1}


def test_a_judgement_of_another_table_leaves_the_contradiction_open(
    pay_snapshot_contradictory,
):
    snap = _disputed(_beside(pay_snapshot_contradictory))
    after = apply(snap, _editing(snap, "RJ-9", verdict="excluded"))
    assert _standing(after) == {(DISPUTED, "open"): 1}


# The conflicts.


def test_a_region_judged_later_stales_every_conflict(pay_snapshot_judged):
    snap = _with_unrelated(_ran(pay_snapshot_judged, CONFLICTS))
    assert _standing(snap) == {
        (CONTROL, "open"): 2,
        (FUNCTIONAL, "open"): 1,
        (UNRELATED, "open"): 1,
    }
    unresolved = _judgement("n1", "provided", "unresolved", {"X-1": ["revoked"]})
    after = apply(snap, _adding(snap, unresolved))
    assert _standing(after) == {
        (CONTROL, "stale"): 2,
        (FUNCTIONAL, "stale"): 1,
        (UNRELATED, "open"): 1,
    }


def test_a_function_judged_later_stales_the_conflict_with_the_function_alone(
    pay_snapshot_judged,
):
    snap = _ran(pay_snapshot_judged, CONFLICTS)
    after = apply(snap, _adding(snap, _need("n1")))
    assert _standing(after) == {(CONTROL, "open"): 2, (FUNCTIONAL, "stale"): 1}


def test_editing_a_judgement_of_the_table_stales_every_conflict(pay_snapshot_judged):
    snap = _ran(pay_snapshot_judged, CONFLICTS)
    after = apply(snap, _editing(snap, "FJ-1", verdict="not_needed"))
    assert _standing(after) == {(CONTROL, "stale"): 2, (FUNCTIONAL, "stale"): 1}


def test_a_record_no_conflict_read_leaves_every_conflict_open(pay_snapshot_judged):
    snap = _ran(pay_snapshot_judged, CONFLICTS)
    after = apply(snap, _adding(snap, _copy_of(snap, "E-1")))
    assert _standing(after) == {(CONTROL, "open"): 2, (FUNCTIONAL, "open"): 1}


# The cells no region decides.


def test_a_region_judged_later_stales_the_unassessed_cells(pay_snapshot_provided):
    snap = _with_unrelated(_ran(pay_snapshot_provided, UNASSESSED))
    assert _standing(snap) == {(UNASSESSED_CELLS, "open"): 5, (UNRELATED, "open"): 1}
    excluded = _judgement("n1", "not_provided", "excluded", {})
    after = apply(snap, _adding(snap, excluded))
    assert _standing(after) == {(UNASSESSED_CELLS, "stale"): 5, (UNRELATED, "open"): 1}


def test_a_vulnerability_added_later_stales_the_unassessed_cells(
    pay_snapshot_provided,
):
    snap = _ran(pay_snapshot_provided, UNASSESSED)
    after = apply(snap, _adding(snap, _copy_of(snap, "V-5")))
    assert _standing(after) == {(UNASSESSED_CELLS, "stale"): 5}


def test_editing_the_judgement_stales_the_unassessed_cells(pay_snapshot_provided):
    snap = _ran(pay_snapshot_provided, UNASSESSED)
    after = apply(snap, _editing(snap, "RJ-1", rationale="Revised."))
    assert _standing(after) == {(UNASSESSED_CELLS, "stale"): 5}


def test_a_record_no_check_of_the_cells_read_leaves_them_open(pay_snapshot_provided):
    snap = _ran(pay_snapshot_provided, UNASSESSED)
    after = apply(snap, _adding(snap, _copy_of(snap, "E-1")))
    assert _standing(after) == {(UNASSESSED_CELLS, "open"): 5}


# The vulnerabilities no unsafe control action cites.

GAP = _uncited()


def test_a_gap_goes_stale_with_its_question(pay_snapshot_uncited):
    snap = _with_unrelated(_answered(pay_snapshot_uncited, EXPLAIN, GAP))
    assert _standing(snap) == {(UNCITED, "open"): 1, (UNRELATED, "open"): 1}
    (question,) = snap.questions
    assert question.status == "answered"
    citing = _copy_of(snap, "UCA-1", vulnerabilities=("V-5",), derived_from=())
    after = apply(snap, _adding(snap, citing))
    assert _standing(after) == {(UNCITED, "stale"): 1, (UNRELATED, "open"): 1}
    assert {q.status for q in after.questions} == {"stale"}


def test_editing_the_vulnerability_stales_the_gap(pay_snapshot_uncited):
    snap = _answered(pay_snapshot_uncited, EXPLAIN, GAP)
    after = apply(snap, _editing(snap, "V-5", about=["X-1"]))
    assert _standing(after) == {(UNCITED, "stale"): 1}


def test_a_record_the_question_did_not_read_leaves_the_gap_open(pay_snapshot_uncited):
    snap = _answered(pay_snapshot_uncited, EXPLAIN, GAP)
    after = apply(snap, _adding(snap, _copy_of(snap, "E-1")))
    assert _standing(after) == {(UNCITED, "open"): 1}
    assert {q.status for q in after.questions} == {"answered"}
