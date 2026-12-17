"""Snapshots where a replacement makes a chain of records history.

`judged` and `replaced` make `UCA-1` of the complete payments snapshot history,
with its seeds, loss scenarios and requirements: the unsafe control action rests on
`RJ-1`, a judgement of the table `CT-1`, and `CT-2` comes after it.
`with_second_chain` adds an unsafe control action that stands, `UCA-2`, and loss
scenarios and requirements over its seeds and over those of `UCA-1`.
"""

from logic.logic_helpers import N, plain_table, region, uca

from asago_stpa.logic.seeds import seed_scenarios
from asago_stpa.model.requirements import Requirement
from asago_stpa.model.scenarios import LossScenario
from asago_stpa.model.snapshot import Snapshot, get, with_added, with_replaced


def judged(snap: Snapshot) -> Snapshot:
    """`UCA-1` of the complete payments snapshot rests on `RJ-1`, a judgement of
    the table `CT-1` of its action `CA-1`."""
    held = region("hazardous", {"X-3": ["no"]}, ("V-1",), rid="RJ-1")
    rests = get(snap, "UCA-1").model_copy(
        update={"rev": 1, "from_judgements": ("RJ-1",)}
    )
    return with_replaced(with_added(snap, plain_table("CT-1"), held), rests)


def replaced(snap: Snapshot) -> Snapshot:
    """The table `CT-2` of `CA-1` comes after `CT-1`."""
    return with_added(snap, plain_table("CT-2"))


def loss_scenario(scenario_id: str, *seeds: str) -> LossScenario:
    """A refined loss scenario of `seeds` that names the vulnerability `V-1`."""
    return LossScenario(
        id=scenario_id,
        seeds=seeds,
        vulnerabilities=("V-1",),
        requires=(),
        alternatives=(),
        timing=None,
        environment_preconditions=(),
        unverified_assumptions=(),
        mode="failure",
        status="refined",
        reason=None,
    )


def requirement(requirement_id: str, *scenarios: str) -> Requirement:
    """A requirement that covers `scenarios`."""
    return Requirement(
        id=requirement_id,
        loss_scenarios=scenarios,
        statement="The assistant must ask first.",
        direction="required",
        covers="at_issue",
        basis="inference",
    )


def with_second_chain(snap: Snapshot) -> Snapshot:
    """`snap` with `UCA-2` of `CA-1`, which rests on no judgement, its seeds `SD-5`
    to `SD-8` and these loss scenarios and requirements, over the seeds `SD-1`
    to `SD-4` of `UCA-1` and `SD-5` to `SD-8`:

    - `LS-4` joins `SD-5`, `LS-5` joins `SD-1` and `SD-5`.
    - `REQ-3` covers `LS-4`, `REQ-4` covers `LS-5` and `REQ-5` covers `LS-4` and
      `LS-1`.
    """
    stands = uca("provided", id="UCA-2", from_judgements=())
    return with_added(
        snap,
        stands,
        *seed_scenarios(stands, N, (), None, 5),
        loss_scenario("LS-4", "SD-5"),
        loss_scenario("LS-5", "SD-1", "SD-5"),
        requirement("REQ-3", "LS-4"),
        requirement("REQ-4", "LS-5"),
        requirement("REQ-5", "LS-4", "LS-1"),
    )
