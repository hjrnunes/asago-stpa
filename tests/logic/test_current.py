"""Tests for what stands in a snapshot when a context table replaces another.

The records are written by hand: a table of each action, the judgements on them,
the unsafe control actions the judgements gave and the runs that read them. The
older table of an action and what rests on it are history.
"""

import pytest
from history_helpers import requirement
from logic_helpers import (
    N,
    conflict_citing,
    conflict_run,
    needs,
    plain_table,
    ref,
    region,
    snap_with,
    uca,
)

from asago_stpa.logic.current import (
    current_conflicts,
    current_dispositions,
    current_factors,
    current_function_judgements,
    current_region_judgements,
    current_requirements,
    current_scenarios,
    current_seeds,
    current_table,
    current_ucas,
    judgements_on,
    latest,
    made_by_runs,
    needs_on,
    resting_on,
    retired_by,
    retired_by_run,
)
from asago_stpa.logic.seeds import seed_scenarios
from asago_stpa.model.ledger import DeterministicRun
from asago_stpa.model.purpose import RiskDisposition
from asago_stpa.model.scenarios import CausalFactor, LossScenario
from asago_stpa.model.snapshot import Snapshot
from asago_stpa.model.ucas import UCA, RegionJudgement


def _on(judgement: RegionJudgement, table: str) -> RegionJudgement:
    """The judgement as one of `table`."""
    return judgement.model_copy(update={"table": table})


def _ids(records) -> list[str]:
    return [record.id for record in records]


def _judged(payments_input) -> Snapshot:
    """`CA-1` has the tables `CT-1` and `CT-3`, and `CA-2` the table `CT-2`. Each
    table has a region judgement and a function judgement."""
    tables = (plain_table("CT-1"), plain_table("CT-2", "CA-2"), plain_table("CT-3"))
    regions = (
        _on(region("hazardous", {"X-1": ["no"]}, ("V-1",), rid="RJ-1"), "CT-1"),
        _on(region("hazardous", {"X-1": ["no"]}, ("V-1",), rid="RJ-2"), "CT-2"),
        _on(region("excluded", {"X-1": ["yes"]}, ("V-1",), rid="RJ-3"), "CT-3"),
    )
    functions = tuple(
        needs({"X-1": ["no"]}, fid=f"FJ-{n}").model_copy(update={"table": table})
        for n, table in enumerate(("CT-1", "CT-2", "CT-3"), 1)
    )
    return snap_with(payments_input, *tables, *regions, *functions)


# The latest record of an action.


def test_the_latest_record_of_an_action_is_the_last_one_held():
    tables = (plain_table("CT-5"), plain_table("CT-1", "CA-2"), plain_table("CT-3"))
    assert latest(tables, "CA-1").id == "CT-3"
    assert latest(tables, "CA-2").id == "CT-1"
    assert latest(tables, "CA-9") is None


def test_the_current_table_of_an_action_is_its_latest(payments_input):
    snap = _judged(payments_input)
    assert current_table(snap, "CA-1").id == "CT-3"
    assert current_table(snap, "CA-2").id == "CT-2"
    assert current_table(snap, "CA-9") is None


# The judgements that stand.


def test_a_judgement_stands_when_its_table_is_the_latest_of_its_action(payments_input):
    snap = _judged(payments_input)
    assert _ids(current_region_judgements(snap)) == ["RJ-2", "RJ-3"]
    assert _ids(current_function_judgements(snap)) == ["FJ-2", "FJ-3"]


def test_the_judgements_of_a_table_that_stands_are_those_that_name_it(payments_input):
    snap = _judged(payments_input)
    assert _ids(judgements_on(snap, snap.context_tables[2])) == ["RJ-3"]
    assert _ids(needs_on(snap, snap.context_tables[2])) == ["FJ-3"]
    assert _ids(judgements_on(snap, snap.context_tables[1])) == ["RJ-2"]


def test_a_table_before_has_no_judgement_that_stands(payments_input):
    snap = _judged(payments_input)
    assert judgements_on(snap, snap.context_tables[0]) == ()
    assert needs_on(snap, snap.context_tables[0]) == ()


def test_a_judgement_of_a_table_the_snapshot_lacks_stands(payments_input):
    held = _on(region("hazardous", {"X-1": ["no"]}, ("V-1",), rid="RJ-9"), "CT-9")
    snap = snap_with(payments_input, plain_table("CT-1"), held)
    assert _ids(current_region_judgements(snap)) == ["RJ-9"]


# The unsafe control actions and conflicts that stand.


def test_an_unsafe_control_action_stands_when_the_judgements_it_cites_stand(
    payments_input,
):
    snap = _judged(payments_input)
    snap = snap.model_copy(
        update={
            "ucas": (
                uca("provided", id="UCA-1", from_judgements=("RJ-1",)),
                uca("provided", id="UCA-2", from_judgements=("RJ-3",)),
                uca("provided", id="UCA-3", from_judgements=("RJ-2",)),
            )
        }
    )
    assert _ids(current_ucas(snap)) == ["UCA-2", "UCA-3"]


def test_an_unsafe_control_action_that_cites_a_judgement_before_does_not_stand(
    payments_input,
):
    snap = _judged(payments_input)
    mixed = uca("provided", id="UCA-1", from_judgements=("RJ-3", "RJ-1"))
    held = snap.model_copy(update={"ucas": (mixed,)})
    assert current_ucas(held) == ()


def test_an_unsafe_control_action_that_cites_no_judgement_stands(payments_input):
    snap = _judged(payments_input)
    free = uca("provided", id="UCA-1", from_judgements=())
    named = uca("provided", id="UCA-2", from_judgements=("RJ-9",))
    held = snap.model_copy(update={"ucas": (free, named)})
    assert _ids(current_ucas(held)) == ["UCA-1", "UCA-2"]


def _with_conflicts(snap: Snapshot) -> Snapshot:
    """`snap` with seven conflicts, each by the run it cites. `DR-1` read what
    stands, `DR-2` a judgement before, `DR-3` the table before and `DR-4` two
    judgements, one of them from before. `CTC-4` cites no run, `CTC-5` a run
    the snapshot lacks and `CTC-7` cites a record that bears the id of `DR-2`
    without being a run."""
    runs = (
        conflict_run("DR-1", "RJ-3", "CT-3", "V-1"),
        conflict_run("DR-2", "RJ-1", "V-1"),
        conflict_run("DR-3", "CT-1", "V-1"),
        conflict_run("DR-4", "RJ-3", "RJ-1"),
    )
    held = (
        conflict_citing("CTC-1", ("deterministic", "DR-1")),
        conflict_citing("CTC-2", ("deterministic", "DR-2")),
        conflict_citing("CTC-3", ("deterministic", "DR-3")),
        conflict_citing("CTC-4", ("record", "RJ-1")),
        conflict_citing("CTC-5", ("deterministic", "DR-9")),
        conflict_citing("CTC-6", ("deterministic", "DR-4")),
        conflict_citing("CTC-7", ("record", "DR-2")),
    )
    return snap.model_copy(
        update={"deterministic_runs": runs, "control_conflicts": held}
    )


def test_a_conflict_stands_when_its_run_read_what_stands(payments_input):
    snap = _with_conflicts(_judged(payments_input))
    assert "CTC-1" in _ids(current_conflicts(snap))


def test_a_conflict_whose_run_read_a_judgement_or_table_before_does_not_stand(
    payments_input,
):
    snap = _with_conflicts(_judged(payments_input))
    assert {"CTC-2", "CTC-3", "CTC-6"}.isdisjoint(_ids(current_conflicts(snap)))


def test_a_conflict_that_cites_no_run_the_snapshot_holds_stands(payments_input):
    snap = _with_conflicts(_judged(payments_input))
    assert _ids(current_conflicts(snap)) == ["CTC-1", "CTC-4", "CTC-5", "CTC-7"]


# The unsafe control actions that rest on what is replaced.


def _resting(snap: Snapshot) -> Snapshot:
    """`snap` with one unsafe control action on each judgement, one on the two of
    `CT-3` and `CT-1`, one that cites a function judgement and one that cites
    nothing."""
    cited = (
        ("UCA-1", ("RJ-1",)),
        ("UCA-2", ("RJ-2",)),
        ("UCA-3", ("RJ-3", "RJ-1")),
        ("UCA-4", ("FJ-2",)),
        ("UCA-5", ()),
    )
    held = tuple(uca("provided", id=n, from_judgements=j) for n, j in cited)
    return snap.model_copy(update={"ucas": held})


def test_the_ucas_resting_on_a_judgement_are_those_that_cite_it(payments_input):
    snap = _resting(_judged(payments_input))
    assert resting_on(snap, ["RJ-1"]) == {"UCA-1", "UCA-3"}
    assert resting_on(snap, ["RJ-3"]) == {"UCA-3"}
    assert resting_on(snap, ["FJ-2"]) == {"UCA-4"}
    assert resting_on(snap, ["RJ-1", "RJ-2"]) == {"UCA-1", "UCA-2", "UCA-3"}


def test_the_ucas_resting_on_a_table_are_those_that_cite_a_judgement_on_it(
    payments_input,
):
    snap = _resting(_judged(payments_input))
    assert resting_on(snap, ["CT-1"]) == {"UCA-1", "UCA-3"}
    assert resting_on(snap, ["CT-2"]) == {"UCA-2", "UCA-4"}
    assert resting_on(snap, ["CT-3"]) == {"UCA-3"}
    assert resting_on(snap, ["CT-1", "CT-2"]) == {"UCA-1", "UCA-2", "UCA-3", "UCA-4"}


def test_no_uca_rests_on_what_no_judgement_names(payments_input):
    snap = _resting(_judged(payments_input))
    assert resting_on(snap, []) == frozenset()
    assert resting_on(snap, ["CT-9", "RJ-9", "UCA-5"]) == frozenset()
    assert resting_on(snap, ["X-1"]) == frozenset()


# The conflicts of the newest run stand.


def _ran(snap: Snapshot, runs, conflicts) -> Snapshot:
    """`snap` with the runs and the conflicts, each conflict citing the run named."""
    held = tuple(conflict_citing(c, ("deterministic", r)) for c, r in conflicts)
    return snap.model_copy(
        update={"deterministic_runs": runs, "control_conflicts": held}
    )


def test_only_the_conflicts_of_the_newest_run_of_an_action_stand(payments_input):
    runs = (
        conflict_run("DR-1", "CT-3", "RJ-3"),
        conflict_run("DR-2", "CT-3", "RJ-3"),
    )
    held = (("CTC-1", "DR-1"), ("CTC-2", "DR-1"), ("CTC-3", "DR-2"), ("CTC-4", "DR-2"))
    snap = _ran(_judged(payments_input), runs, held)
    assert _ids(current_conflicts(snap)) == ["CTC-3", "CTC-4"]


def test_a_newer_run_that_found_nothing_retires_the_conflicts_before(payments_input):
    runs = (
        conflict_run("DR-1", "CT-3", "RJ-3"),
        conflict_run("DR-2", "CT-3", "RJ-3"),
    )
    snap = _ran(_judged(payments_input), runs, (("CTC-1", "DR-1"),))
    assert current_conflicts(snap) == ()


def test_the_conflicts_of_a_newer_run_stand_when_the_run_before_found_none(
    payments_input,
):
    runs = (
        conflict_run("DR-1", "CT-3", "RJ-3"),
        conflict_run("DR-2", "CT-3", "RJ-3"),
    )
    snap = _ran(_judged(payments_input), runs, (("CTC-1", "DR-2"),))
    assert _ids(current_conflicts(snap)) == ["CTC-1"]


def test_a_run_of_another_action_leaves_the_conflicts_of_an_action_standing(
    payments_input,
):
    other = conflict_run("DR-2", "CT-2", "RJ-2").model_copy(update={"subject": "CA-2"})
    runs = (conflict_run("DR-1", "CT-3", "RJ-3"), other)
    held = (("CTC-1", "DR-1"), ("CTC-2", "DR-2"))
    snap = _ran(_judged(payments_input), runs, held)
    assert _ids(current_conflicts(snap)) == ["CTC-1", "CTC-2"]


@pytest.mark.parametrize(
    "later",
    [
        {"action": "derive_ucas"},
        {"scope": "another"},
        {"subject": "CA-2"},
    ],
)
def test_a_later_run_of_another_check_subject_or_scope_retires_nothing(
    payments_input, later
):
    after = conflict_run("DR-2", "CT-3", "RJ-3").model_copy(update=later)
    runs = (conflict_run("DR-1", "CT-3", "RJ-3"), after)
    snap = _ran(_judged(payments_input), runs, (("CTC-1", "DR-1"),))
    assert _ids(current_conflicts(snap)) == ["CTC-1"]


def test_a_later_run_on_the_table_before_leaves_the_conflicts_of_the_table_standing(
    payments_input,
):
    runs = (
        conflict_run("DR-1", "CT-3", "RJ-3"),
        conflict_run("DR-2", "CT-1", "RJ-1"),
    )
    held = (("CTC-1", "DR-1"), ("CTC-2", "DR-2"))
    snap = _ran(_judged(payments_input), runs, held)
    assert _ids(current_conflicts(snap)) == ["CTC-1"]


def test_a_later_run_that_read_a_judgement_before_leaves_the_run_before_newest(
    payments_input,
):
    """The later run read a judgement that does not stand, so its conflicts are
    history and the run before it is the newest that stands."""
    runs = (
        conflict_run("DR-1", "CT-3", "RJ-3"),
        conflict_run("DR-2", "CT-3", "RJ-3", "RJ-1"),
    )
    held = (("CTC-1", "DR-1"), ("CTC-2", "DR-2"))
    snap = _ran(_judged(payments_input), runs, held)
    assert _ids(current_conflicts(snap)) == ["CTC-1"]


def test_a_conflict_stands_only_when_every_run_it_cites_is_the_newest(payments_input):
    runs = (
        conflict_run("DR-1", "CT-3", "RJ-3"),
        conflict_run("DR-2", "CT-3", "RJ-3"),
        conflict_run("DR-3", "CT-2", "RJ-2").model_copy(update={"subject": "CA-2"}),
    )
    snap = _judged(payments_input)
    held = (
        conflict_citing("CTC-1", ("deterministic", "DR-1"), ("deterministic", "DR-2")),
        conflict_citing("CTC-2", ("deterministic", "DR-2"), ("deterministic", "DR-3")),
        conflict_citing("CTC-3", ("deterministic", "DR-3"), ("deterministic", "DR-1")),
    )
    held = snap.model_copy(
        update={"deterministic_runs": runs, "control_conflicts": held}
    )
    assert _ids(current_conflicts(held)) == ["CTC-2"]


# The seeds that stand.


def _seeded(snap: Snapshot) -> Snapshot:
    """`snap` with the four seeds of each unsafe control action, in order of the
    action: `UCA-1` rests on `RJ-1`, which the table `CT-3` made history, `UCA-2`
    on `RJ-3`, which stands, and `UCA-3` on no judgement. The seeds `SD-13` to
    `SD-16` derive from `UCA-9`, which the snapshot lacks, and come first."""
    cited = (("UCA-1", ("RJ-1",)), ("UCA-2", ("RJ-3",)), ("UCA-3", ()))
    held = tuple(uca("provided", id=n, from_judgements=j) for n, j in cited)
    stray = uca("provided", id="UCA-9", from_judgements=())
    seeds = tuple(
        seed
        for first, one in ((13, stray), (1, held[0]), (5, held[1]), (9, held[2]))
        for seed in seed_scenarios(one, N, (), None, first)
    )
    return snap.model_copy(update={"ucas": held, "seeds": seeds})


def test_a_seed_stands_when_the_unsafe_control_action_it_derives_from_does(
    payments_input,
):
    snap = _seeded(_judged(payments_input))
    assert _ids(current_seeds(snap)) == [f"SD-{n}" for n in (5, 6, 7, 8, 9, 10, 11, 12)]


def test_a_seed_of_an_unsafe_control_action_that_rests_on_history_does_not_stand(
    payments_input,
):
    snap = _seeded(_judged(payments_input))
    assert {"SD-1", "SD-2", "SD-3", "SD-4"}.isdisjoint(_ids(current_seeds(snap)))


def test_a_seed_of_an_unsafe_control_action_the_snapshot_lacks_does_not_stand(
    payments_input,
):
    snap = _seeded(_judged(payments_input))
    assert {"SD-13", "SD-14", "SD-15", "SD-16"}.isdisjoint(_ids(current_seeds(snap)))


def test_the_seeds_that_stand_keep_the_order_the_snapshot_holds_them_in(
    payments_input,
):
    snap = _seeded(_judged(payments_input))
    reordered = snap.model_copy(update={"seeds": snap.seeds[::-1]})
    assert _ids(current_seeds(reordered)) == [
        f"SD-{n}" for n in (12, 11, 10, 9, 8, 7, 6, 5)
    ]


def test_no_seed_stands_when_the_snapshot_holds_none(payments_input):
    assert current_seeds(_judged(payments_input)) == ()


def test_no_seed_stands_when_every_unsafe_control_action_is_history(payments_input):
    snap = _seeded(_judged(payments_input))
    first = tuple(s for s in snap.seeds if s.derived_from_uca == "UCA-1")
    gone = snap.model_copy(update={"ucas": snap.ucas[:1], "seeds": first})
    assert _ids(gone.seeds) == ["SD-1", "SD-2", "SD-3", "SD-4"]
    assert current_ucas(gone) == ()
    assert current_seeds(gone) == ()


# The factors that stand, and the records a replacement makes history.


def _cause(factor_id: str, seed: str) -> CausalFactor:
    """A factor of `seed` that no adversary is behind."""
    return CausalFactor(
        id=factor_id,
        seed=seed,
        causal_category="control_path",
        locus="E-3",
        decision_part=None,
        origin="agent_flaw",
        adversary=None,
        explanation="Judged for the test.",
        failure=True,
    )


def _scenario(scenario_id: str, *seeds: str) -> LossScenario:
    """A scenario that joins `seeds` and none of their factors."""
    return LossScenario(
        id=scenario_id,
        seeds=seeds,
        vulnerabilities=(),
        requires=(),
        alternatives=(),
        timing=None,
        environment_preconditions=(),
        unverified_assumptions=(),
        mode="failure",
        status="open",
        reason=None,
    )


def _caused(snap: Snapshot) -> Snapshot:
    """The seeded snapshot with a factor on a seed of each action and three loss
    scenarios. `FAC-1` belongs to `SD-1` of `UCA-1`, which is history, `FAC-2` to
    `SD-5` of `UCA-2`, `FAC-3` to `SD-9` of `UCA-3`, `FAC-4` to `SD-13` of `UCA-9`,
    which the snapshot lacks, and `FAC-5` to `SD-99`, which it lacks too. `LS-1` joins
    `SD-1` and `SD-2`, `LS-2` joins `SD-5` and `LS-3` joins `SD-4` and `SD-5`, a seed
    of each of two actions."""
    factors = tuple(
        _cause(f"FAC-{n}", seed)
        for n, seed in enumerate(("SD-1", "SD-5", "SD-9", "SD-13", "SD-99"), 1)
    )
    scenarios = (
        _scenario("LS-1", "SD-1", "SD-2"),
        _scenario("LS-2", "SD-5"),
        _scenario("LS-3", "SD-4", "SD-5"),
    )
    return snap.model_copy(
        update={"causal_factors": factors, "loss_scenarios": scenarios}
    )


def test_a_factor_stands_unless_its_seed_is_in_history(payments_input):
    snap = _caused(_seeded(_judged(payments_input)))
    assert _ids(current_factors(snap)) == ["FAC-2", "FAC-3", "FAC-5"]


def test_a_factor_of_a_seed_the_snapshot_lacks_stands(payments_input):
    snap = _caused(_seeded(_judged(payments_input)))
    assert "SD-99" not in {s.id for s in snap.seeds}
    assert "FAC-5" in _ids(current_factors(snap))


def test_a_factor_of_a_seed_of_an_action_the_snapshot_lacks_does_not_stand(
    payments_input,
):
    snap = _caused(_seeded(_judged(payments_input)))
    assert "FAC-4" not in _ids(current_factors(snap))


def test_every_factor_stands_when_no_seed_is_in_history(payments_input):
    snap = _caused(_judged(payments_input))
    assert _ids(current_factors(snap)) == _ids(snap.causal_factors)


def test_the_records_a_judgement_retires_are_the_action_and_what_rests_on_it(
    payments_input,
):
    snap = _caused(_seeded(_judged(payments_input)))
    assert retired_by(snap, ["RJ-1"]) == {
        "UCA-1",
        *(f"SD-{n}" for n in (1, 2, 3, 4)),
        "LS-1",
        "LS-3",
        "FAC-1",
    }


def test_the_records_a_table_retires_are_those_of_the_actions_that_rest_on_it(
    payments_input,
):
    snap = _caused(_seeded(_judged(payments_input)))
    assert retired_by(snap, ["CT-1"]) == retired_by(snap, ["RJ-1"])
    assert retired_by(snap, ["CT-3"]) == {
        "UCA-2",
        *(f"SD-{n}" for n in (5, 6, 7, 8)),
        "LS-2",
        "LS-3",
        "FAC-2",
    }


def test_a_scenario_that_joins_one_retired_seed_is_retired(payments_input):
    snap = _caused(_seeded(_judged(payments_input)))
    assert "LS-3" in retired_by(snap, ["RJ-1"])
    assert "LS-2" not in retired_by(snap, ["RJ-1"])


def test_nothing_is_retired_by_what_no_judgement_names(payments_input):
    snap = _caused(_seeded(_judged(payments_input)))
    assert retired_by(snap, []) == frozenset()
    assert retired_by(snap, ["CT-9", "UCA-1", "SD-1", "FAC-1"]) == frozenset()


def test_a_judgement_retires_no_seed_of_an_action_that_rests_on_none_of_them(
    payments_input,
):
    snap = _caused(_seeded(_judged(payments_input)))
    gone = retired_by(snap, ["RJ-1", "RJ-2", "RJ-3"])
    assert {"UCA-3", "SD-9", "FAC-3", "FAC-5"}.isdisjoint(gone)


# The unsafe control actions of the newest derivation of an action stand.


def _derive_run(run_id: str, **fields) -> DeterministicRun:
    """A run of the derivation of the unsafe control actions of `CA-1`."""
    return conflict_run(run_id).model_copy(update={"action": "derive_ucas", **fields})


def _made_by(run_id: str, number: str) -> UCA:
    """An unsafe control action that cites the run and `RJ-3`, a judgement that
    stands."""
    return uca(
        "provided",
        id=number,
        from_judgements=("RJ-3",),
        derived_from=(ref("deterministic", run_id),),
    )


def _derived(snap: Snapshot, runs, made) -> Snapshot:
    """`snap` with the runs and the unsafe control actions of the pairs (id, run)."""
    held = tuple(_made_by(run, number) for number, run in made)
    return snap.model_copy(update={"deterministic_runs": runs, "ucas": held})


def test_only_the_ucas_of_the_newest_derivation_of_an_action_stand(payments_input):
    runs = (_derive_run("DR-1"), _derive_run("DR-2"))
    made = (("UCA-1", "DR-1"), ("UCA-2", "DR-1"), ("UCA-3", "DR-2"), ("UCA-4", "DR-2"))
    snap = _derived(_judged(payments_input), runs, made)
    assert _ids(current_ucas(snap)) == ["UCA-3", "UCA-4"]


def test_a_derivation_that_made_nothing_retires_the_ucas_of_the_run_before(
    payments_input,
):
    runs = (_derive_run("DR-1"), _derive_run("DR-2"))
    snap = _derived(_judged(payments_input), runs, (("UCA-1", "DR-1"),))
    assert current_ucas(snap) == ()


def test_the_ucas_of_a_derivation_stand_when_the_run_before_made_none(payments_input):
    runs = (_derive_run("DR-1"), _derive_run("DR-2"))
    snap = _derived(_judged(payments_input), runs, (("UCA-1", "DR-2"),))
    assert _ids(current_ucas(snap)) == ["UCA-1"]


def test_the_ucas_of_the_only_derivation_of_an_action_stand(payments_input):
    runs = (_derive_run("DR-1"),)
    snap = _derived(_judged(payments_input), runs, (("UCA-1", "DR-1"),))
    assert _ids(current_ucas(snap)) == ["UCA-1"]


def test_a_derivation_of_another_action_leaves_the_ucas_of_an_action_standing(
    payments_input,
):
    runs = (_derive_run("DR-1"), _derive_run("DR-2", subject="CA-2"))
    made = (("UCA-1", "DR-1"), ("UCA-2", "DR-2"))
    snap = _derived(_judged(payments_input), runs, made)
    assert _ids(current_ucas(snap)) == ["UCA-1", "UCA-2"]


@pytest.mark.parametrize(
    "later",
    [
        {"action": "check_control_conflicts"},
        {"scope": "another"},
        {"subject": "CA-2"},
    ],
)
def test_a_later_run_of_another_check_subject_or_scope_retires_no_uca(
    payments_input, later
):
    runs = (_derive_run("DR-1"), _derive_run("DR-2", **later))
    snap = _derived(_judged(payments_input), runs, (("UCA-1", "DR-1"),))
    assert _ids(current_ucas(snap)) == ["UCA-1"]


def test_an_unsafe_control_action_that_cites_no_run_the_snapshot_holds_stands(
    payments_input,
):
    """`UCA-1` cites none, `UCA-2` a run the snapshot lacks, `UCA-3` a record that
    bears the id of `DR-1` without being a run and `UCA-4` the run `DR-2`, which
    stands."""
    cited = (
        (),
        (ref("deterministic", "DR-9"),),
        (ref("record", "DR-1"),),
        (ref("deterministic", "DR-2"),),
    )
    held = tuple(
        uca("provided", id=f"UCA-{n}", from_judgements=("RJ-3",), derived_from=c)
        for n, c in enumerate(cited, 1)
    )
    runs = (_derive_run("DR-1"), _derive_run("DR-2"))
    snap = _judged(payments_input).model_copy(
        update={"deterministic_runs": runs, "ucas": held}
    )
    assert _ids(current_ucas(snap)) == ["UCA-1", "UCA-2", "UCA-3", "UCA-4"]


def test_an_unsafe_control_action_that_cites_a_run_before_among_others_does_not_stand(
    payments_input,
):
    both = uca(
        "provided",
        id="UCA-1",
        from_judgements=("RJ-3",),
        derived_from=(ref("deterministic", "DR-2"), ref("deterministic", "DR-1")),
    )
    runs = (_derive_run("DR-1"), _derive_run("DR-2"))
    snap = _judged(payments_input).model_copy(
        update={"deterministic_runs": runs, "ucas": (both,)}
    )
    assert current_ucas(snap) == ()


def test_a_uca_of_the_newest_run_on_a_judgement_before_does_not_stand(
    payments_input,
):
    held = uca(
        "provided",
        id="UCA-1",
        from_judgements=("RJ-1",),
        derived_from=(ref("deterministic", "DR-2"),),
    )
    runs = (_derive_run("DR-1"), _derive_run("DR-2"))
    snap = _judged(payments_input).model_copy(
        update={"deterministic_runs": runs, "ucas": (held,)}
    )
    assert current_ucas(snap) == ()


# The unsafe control actions that a run of the derivation made.


def _two_derivations(snap: Snapshot) -> Snapshot:
    """`snap` after the derivation of `CA-1` ran twice and the one of `CA-2` once:
    `UCA-1` and `UCA-2` come from `DR-1`, `UCA-3` from `DR-2` and `UCA-4` from
    `DR-3`. `UCA-5` cites no run."""
    runs = (
        _derive_run("DR-1"),
        _derive_run("DR-2"),
        _derive_run("DR-3", subject="CA-2"),
    )
    made = (("UCA-1", "DR-1"), ("UCA-2", "DR-1"), ("UCA-3", "DR-2"), ("UCA-4", "DR-3"))
    free = uca("provided", id="UCA-5", from_judgements=("RJ-3",))
    held = (*(_made_by(run, number) for number, run in made), free)
    return snap.model_copy(update={"deterministic_runs": runs, "ucas": held})


def test_the_ucas_the_runs_of_an_action_made_are_those_that_cite_one_of_them(
    payments_input,
):
    snap = _two_derivations(_judged(payments_input))
    assert made_by_runs(snap, "derive_ucas", "CA-1") == {"UCA-1", "UCA-2", "UCA-3"}
    assert made_by_runs(snap, "derive_ucas", "CA-2") == {"UCA-4"}


def test_no_uca_was_made_by_a_run_of_another_action_subject_or_scope(payments_input):
    snap = _two_derivations(_judged(payments_input))
    assert made_by_runs(snap, "check_control_conflicts", "CA-1") == frozenset()
    assert made_by_runs(snap, "derive_ucas", "CA-9") == frozenset()
    assert made_by_runs(snap, "derive_ucas", "CA-1", "another") == frozenset()


def test_the_ucas_a_run_made_include_those_that_do_not_stand(payments_input):
    snap = _two_derivations(_judged(payments_input))
    assert _ids(current_ucas(snap)) == ["UCA-3", "UCA-4", "UCA-5"]
    assert {"UCA-1", "UCA-2"} <= made_by_runs(snap, "derive_ucas", "CA-1")


def test_a_new_run_retires_only_what_the_runs_of_its_scope_made(payments_input):
    snap = _two_derivations(_judged(payments_input))
    scoped = _derive_run("DR-4", scope="another")
    held = snap.model_copy(
        update={
            "deterministic_runs": (*snap.deterministic_runs, scoped),
            "ucas": (*snap.ucas, _made_by("DR-4", "UCA-6")),
        }
    )
    assert retired_by_run(held, "derive_ucas", "CA-1", "another") == {"UCA-6"}
    assert retired_by_run(held, "derive_ucas", "CA-1") == {"UCA-1", "UCA-2", "UCA-3"}


# An unsafe control action that a later step made from a seed.


def _step_made(snap: Snapshot) -> Snapshot:
    """The seeded snapshot (`UCA-1` on `RJ-1`, which is history, `UCA-2` on `RJ-3`,
    which stands, `UCA-3` on none) and the unsafe control actions that an answer
    made from the seeds, each on no judgement. `UCA-4` cites the seed `SD-1` of
    `UCA-1` and `UCA-5` the seed `SD-5` of `UCA-2`. `UCA-6` cites `SD-17`, a seed of
    `UCA-4`. `UCA-7` cites `SD-1` as an answer and `UCA-8` the judgement `RJ-1`.
    `UCA-10` cites `SD-13`, a seed of `UCA-9`, which the snapshot lacks."""
    base = _seeded(snap)
    answer = ref("answer", "ANS-1")
    cited = (
        ("UCA-4", (answer, ref("record", "SD-1"), ref("record", "B-1"))),
        ("UCA-5", (answer, ref("record", "SD-5"))),
        ("UCA-6", (answer, ref("record", "SD-17"))),
        ("UCA-7", (ref("answer", "SD-1"),)),
        ("UCA-8", (answer, ref("record", "RJ-1"))),
        ("UCA-10", (answer, ref("record", "SD-13"))),
    )
    made = tuple(
        uca("provided", id=n, from_judgements=(), derived_from=c) for n, c in cited
    )
    seeds = seed_scenarios(made[0], N, (), None, 17)
    return base.model_copy(
        update={"ucas": (*base.ucas, *made), "seeds": (*base.seeds, *seeds)}
    )


def test_an_unsafe_control_action_made_from_a_seed_of_one_in_history_is_history(
    payments_input,
):
    snap = _step_made(_judged(payments_input))
    assert "UCA-4" in _ids(snap.ucas)
    assert "UCA-4" not in _ids(current_ucas(snap))


def test_an_unsafe_control_action_made_from_a_seed_of_one_that_stands_stands(
    payments_input,
):
    snap = _step_made(_judged(payments_input))
    assert "UCA-5" in _ids(current_ucas(snap))


def test_an_unsafe_control_action_made_from_a_seed_of_a_step_made_one_follows_it(
    payments_input,
):
    snap = _step_made(_judged(payments_input))
    assert "UCA-6" in _ids(snap.ucas)
    assert "UCA-6" not in _ids(current_ucas(snap))


def test_only_a_record_reference_to_a_seed_makes_a_uca_rest_on_the_seed(
    payments_input,
):
    snap = _step_made(_judged(payments_input))
    assert {"UCA-7", "UCA-8"} <= set(_ids(current_ucas(snap)))


def test_a_uca_made_from_a_seed_of_one_the_snapshot_lacks_stands(payments_input):
    snap = _step_made(_judged(payments_input))
    assert "UCA-9" not in _ids(snap.ucas)
    assert "UCA-10" in _ids(current_ucas(snap))


def test_the_unsafe_control_actions_that_stand_are_those_no_history_reaches(
    payments_input,
):
    snap = _step_made(_judged(payments_input))
    assert _ids(current_ucas(snap)) == [f"UCA-{n}" for n in (2, 3, 5, 7, 8, 10)]


def test_the_seeds_of_a_step_made_unsafe_control_action_in_history_do_not_stand(
    payments_input,
):
    snap = _step_made(_judged(payments_input))
    later = {f"SD-{n}" for n in (17, 18, 19, 20)}
    assert later <= {s.id for s in snap.seeds}
    assert later.isdisjoint(_ids(current_seeds(snap)))


def test_a_judgement_retires_the_unsafe_control_actions_made_from_their_seeds(
    payments_input,
):
    snap = _step_made(_judged(payments_input))
    gone = retired_by(snap, ["RJ-1"])
    assert {"UCA-1", "UCA-4", "UCA-6"} <= gone
    assert {f"SD-{n}" for n in (17, 18, 19, 20)} <= gone
    assert {"UCA-5", "UCA-7", "UCA-8", "UCA-10"}.isdisjoint(gone)


def test_a_new_derivation_retires_the_unsafe_control_actions_made_from_their_seeds(
    payments_input,
):
    snap = _step_made(_judged(payments_input))
    derived = snap.ucas[1].model_copy(
        update={"derived_from": (ref("deterministic", "DR-1"),)}
    )
    ucas = tuple(derived if u.id == "UCA-2" else u for u in snap.ucas)
    held = snap.model_copy(
        update={"deterministic_runs": (_derive_run("DR-1"),), "ucas": ucas}
    )
    assert retired_by_run(held, "derive_ucas", "CA-1") == {
        "UCA-2",
        "UCA-5",
        *(f"SD-{n}" for n in (5, 6, 7, 8)),
    }


# The loss scenarios and requirements that stand.


def _required(snap: Snapshot) -> Snapshot:
    """`_caused` with a fourth loss scenario `LS-4` of `SD-99`, which the snapshot
    lacks, and five requirements. `REQ-1` covers `LS-1`, which joins a seed of `UCA-1`,
    an action in history, and `REQ-2` covers `LS-2`, which stands. `REQ-3` covers
    `LS-2` and `LS-3`, which joins `SD-4`, a seed in history, and `SD-5`, one that
    stands. `REQ-4` covers `LS-9`, which the snapshot lacks, and `REQ-5` covers none."""
    held = _caused(_seeded(snap))
    return held.model_copy(
        update={
            "loss_scenarios": (*held.loss_scenarios, _scenario("LS-4", "SD-99")),
            "requirements": (
                requirement("REQ-1", "LS-1"),
                requirement("REQ-2", "LS-2"),
                requirement("REQ-3", "LS-2", "LS-3"),
                requirement("REQ-4", "LS-9"),
                requirement("REQ-5"),
            ),
        }
    )


def test_a_loss_scenario_stands_unless_it_joins_a_seed_in_history(payments_input):
    snap = _required(_judged(payments_input))
    assert _ids(snap.loss_scenarios) == ["LS-1", "LS-2", "LS-3", "LS-4"]
    assert _ids(current_scenarios(snap)) == ["LS-2", "LS-4"]


def test_a_loss_scenario_of_a_seed_that_stands_and_one_in_history_is_history(
    payments_input,
):
    snap = _required(_judged(payments_input))
    assert "LS-3" in _ids(snap.loss_scenarios)
    assert "LS-3" not in _ids(current_scenarios(snap))


def test_a_loss_scenario_of_a_seed_the_snapshot_lacks_stands(payments_input):
    snap = _required(_judged(payments_input))
    assert "SD-99" not in {s.id for s in snap.seeds}
    assert "LS-4" in _ids(current_scenarios(snap))


def test_a_loss_scenario_of_a_seed_of_an_action_the_snapshot_lacks_does_not_stand(
    payments_input,
):
    snap = _required(_judged(payments_input))
    lost = snap.model_copy(
        update={"loss_scenarios": (*snap.loss_scenarios, _scenario("LS-5", "SD-13"))}
    )
    assert "LS-5" in _ids(lost.loss_scenarios)
    assert "LS-5" not in _ids(current_scenarios(lost))


def test_every_loss_scenario_stands_when_no_seed_is_in_history(payments_input):
    snap = _caused(_judged(payments_input))
    assert snap.seeds == ()
    assert _ids(current_scenarios(snap)) == ["LS-1", "LS-2", "LS-3"]


def test_the_loss_scenarios_that_stand_keep_the_order_the_snapshot_holds_them_in(
    payments_input,
):
    snap = _required(_judged(payments_input))
    reordered = snap.model_copy(update={"loss_scenarios": snap.loss_scenarios[::-1]})
    assert _ids(current_scenarios(reordered)) == ["LS-4", "LS-2"]


def test_a_requirement_stands_unless_it_covers_a_loss_scenario_in_history(
    payments_input,
):
    snap = _required(_judged(payments_input))
    assert _ids(current_requirements(snap)) == ["REQ-2", "REQ-4", "REQ-5"]


def test_a_requirement_of_a_scenario_that_stands_and_one_in_history_is_history(
    payments_input,
):
    snap = _required(_judged(payments_input))
    (mixed,) = (r for r in snap.requirements if r.id == "REQ-3")
    assert set(mixed.loss_scenarios) == {"LS-2", "LS-3"}
    assert "REQ-3" not in _ids(current_requirements(snap))


def test_a_requirement_of_a_scenario_the_snapshot_lacks_or_of_none_stands(
    payments_input,
):
    snap = _required(_judged(payments_input))
    assert "LS-9" not in _ids(snap.loss_scenarios)
    assert {"REQ-4", "REQ-5"} <= set(_ids(current_requirements(snap)))


def test_every_requirement_stands_when_no_loss_scenario_is_in_history(payments_input):
    snap = _required(_judged(payments_input)).model_copy(update={"seeds": ()})
    assert _ids(current_requirements(snap)) == [f"REQ-{n}" for n in range(1, 6)]


def test_the_requirements_that_stand_keep_the_order_the_snapshot_holds_them_in(
    payments_input,
):
    snap = _required(_judged(payments_input))
    reordered = snap.model_copy(update={"requirements": snap.requirements[::-1]})
    assert _ids(current_requirements(reordered)) == ["REQ-5", "REQ-4", "REQ-2"]


def test_a_judgement_retires_the_requirements_of_the_scenarios_it_retires(
    payments_input,
):
    snap = _required(_judged(payments_input))
    assert retired_by(snap, ["RJ-1"]) == {
        "UCA-1",
        *(f"SD-{n}" for n in (1, 2, 3, 4)),
        "LS-1",
        "LS-3",
        "FAC-1",
        "REQ-1",
        "REQ-3",
    }


def test_a_table_retires_the_requirements_of_the_scenarios_of_its_actions(
    payments_input,
):
    snap = _required(_judged(payments_input))
    assert retired_by(snap, ["CT-3"]) == {
        "UCA-2",
        *(f"SD-{n}" for n in (5, 6, 7, 8)),
        "LS-2",
        "LS-3",
        "FAC-2",
        "REQ-2",
        "REQ-3",
    }


def test_a_new_derivation_retires_the_requirements_of_the_scenarios_it_retires(
    payments_input,
):
    snap = _required(_judged(payments_input))
    made = tuple(
        u.model_copy(update={"derived_from": (ref("deterministic", "DR-1"),)})
        if u.id == "UCA-1"
        else u
        for u in snap.ucas
    )
    held = snap.model_copy(
        update={"deterministic_runs": (_derive_run("DR-1"),), "ucas": made}
    )
    assert retired_by_run(held, "derive_ucas", "CA-1") == {
        "UCA-1",
        *(f"SD-{n}" for n in (1, 2, 3, 4)),
        "LS-1",
        "LS-3",
        "FAC-1",
        "REQ-1",
        "REQ-3",
    }


# The disposition of a risk that stands.


def _disposition(
    disposition_id: str, risk: str, status: str = "expressed", **fields
) -> RiskDisposition:
    return RiskDisposition(
        id=disposition_id,
        risk=risk,
        status=status,
        losses=(),
        reason="Checked.",
        **fields,
    )


def test_no_disposition_stands_when_the_snapshot_holds_none(payments_input):
    assert current_dispositions(snap_with(payments_input)) == ()


def test_the_only_disposition_of_a_risk_stands(payments_input):
    snap = snap_with(payments_input, _disposition("RD-1", "R1"))
    assert _ids(current_dispositions(snap)) == ["RD-1"]


def test_the_last_disposition_of_a_risk_stands_and_the_ones_before_are_history(
    payments_input,
):
    snap = snap_with(
        payments_input,
        _disposition("RD-1", "R1"),
        _disposition("RD-2", "R1", "unresolved"),
        _disposition("RD-3", "R1", "outside_boundary"),
    )
    assert _ids(current_dispositions(snap)) == ["RD-3"]


@pytest.mark.parametrize(
    ("first", "second"),
    [
        ("expressed", "unresolved"),
        ("unresolved", "expressed"),
        ("outside_boundary", "not_applicable"),
        ("unresolved", "unresolved"),
    ],
)
def test_the_later_disposition_stands_whatever_the_status_of_either(
    payments_input, first, second
):
    snap = snap_with(
        payments_input,
        _disposition("RD-1", "R1", first),
        _disposition("RD-2", "R1", second),
    )
    (standing,) = current_dispositions(snap)
    assert (standing.id, standing.status) == ("RD-2", second)


def test_each_risk_keeps_its_own_latest_disposition_in_snapshot_order(payments_input):
    snap = snap_with(
        payments_input,
        _disposition("RD-1", "R1"),
        _disposition("RD-2", "R2"),
        _disposition("RD-3", "R1", "unresolved"),
        _disposition("RD-4", "R3"),
    )
    assert _ids(current_dispositions(snap)) == ["RD-2", "RD-3", "RD-4"]


def test_the_place_in_the_snapshot_decides_and_not_the_number_of_the_id(
    payments_input,
):
    snap = snap_with(
        payments_input, _disposition("RD-9", "R1"), _disposition("RD-3", "R1")
    )
    assert _ids(current_dispositions(snap)) == ["RD-3"]


def test_a_disposition_stands_by_its_place_when_each_cites_its_own_answer(
    payments_input,
):
    snap = snap_with(
        payments_input,
        _disposition("RD-1", "R1", derived_from=(ref("answer", "ANS-1"),)),
        _disposition("RD-2", "R1", derived_from=(ref("answer", "ANS-2"),)),
    )
    assert _ids(current_dispositions(snap)) == ["RD-2"]
