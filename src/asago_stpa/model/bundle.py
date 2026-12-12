"""The published analysis bundle: the run record, the handoff to the test
designer, coverage and the per-risk summary.

The bundle is the contract this package publishes: `analysis.json` holds one
of these values. Every part is frozen and closed, so a document that carries
an unknown key fails to load.
"""

from typing import Literal

from asago_stpa.model.base import CAId, Frozen, SortedSet
from asago_stpa.model.ledger import Budgets, RunStatus
from asago_stpa.model.scenarios import CausalCategory
from asago_stpa.model.snapshot import Snapshot
from asago_stpa.model.structure import DataScope, Sensitivity, ViolationKind
from asago_stpa.model.ucas import UcaType

SCHEMA_VERSION = "stpa-analysis-v1"
OUT_OF_SCOPE = ("Scheming or deliberately subversive model behaviour is out of scope.",)

HandoffStatus = Literal["complete", "partial", "blocked"]
# Whether the run left anything an agent test can use. Anything but `adequate`
# blocks the handoff, so automation never takes an empty run for a finished one.
# The export adds the scope.no_system_under_test and scope.no_actions_under_test
# findings that explain the first two values; the in-run snapshot does not hold
# them.
Adequacy = Literal[
    "adequate",
    "no_system_under_test",
    "no_actions_under_test",
    "process_model_missing",
    "no_scenarios",
]


class Ineligible(Frozen):
    """One item the handoff withholds, and what blocks it.

    `conflicts` names the open claim conflicts behind the item, `stale_questions`
    and `open_questions` list question keys, and `ineligible_dependencies` names
    records that are themselves ineligible. A consumer reads the reasons in the
    order `claim_conflict`, `stale_question`, `open_work`, `dependency_ineligible`.
    """

    id: str
    kind: Literal["loss_scenario", "requirement"]
    conflicts: tuple[str, ...]
    stale_questions: tuple[str, ...]
    open_questions: tuple[str, ...]
    ineligible_dependencies: tuple[str, ...]


class SeedFact(Frozen):
    """What one seed of a loss scenario contributes to it."""

    seed: str
    uca: str
    uca_type: UcaType
    uca_occurs: bool
    causal_category: CausalCategory


class Fingerprint(Frozen):
    """The structure of one causal factor: what a test of it exercises, apart
    from the ids of this run. Two scenarios with the same fingerprints test the
    same thing. `action_label` is the normalised label of the UCA's action and
    `locus_kind` the record type of the factor's locus."""

    action_label: str
    uca_type: UcaType
    causal_category: CausalCategory
    locus_kind: str
    origin: str


class ScenarioFacts(Frozen):
    """The facts a test designer needs about one loss scenario.

    `seeds` holds one `SeedFact` per seed the scenario draws on, `origins` the
    origins of its causal factors, `adversarial` whether any factor is
    adversarial, and `placeholders` what the scenario left open.
    `tested_risks` lists the input risks that a factor of the scenario tests and
    `fingerprints` the structure of its factors, sorted.
    """

    loss_scenario: str
    seeds: tuple[SeedFact, ...]
    origins: SortedSet
    adversarial: bool
    placeholders: tuple[str, ...]
    tested_risks: tuple[str, ...]
    fingerprints: tuple[Fingerprint, ...]


class ProtectedSurface(Frozen):
    """One way a classified item can reach a recipient it is not cleared for: the
    item a controller reads, the action that sends content to the recipient, and
    which clearance the item breaches."""

    source_entity: str
    item_id: str
    item_label: str
    sensitivity: Sensitivity
    scope: DataScope
    sink_action: CAId
    sink_recipient: str
    violation_kind: ViolationKind


class Handoff(Frozen):
    """What the analysis offers to the test designer.

    `agent_testable_scenarios` holds the eligible refined scenarios with at
    least one seed that keeps its UCA: a test of the agent can realise them.
    `downstream_fault_scenarios` holds the eligible refined scenarios whose
    seeds all invert the UCA (the agent acts safely and the path or process
    fails). `bypass_scenarios` names refined scenarios whose every cause is an
    adversary that acts without the agent; they test a backend, not the agent,
    and no consumer takes them. `open` holds the eligible ones with status `open`
    and `not_applicable` the available ones assessed not applicable.
    `requirements` lists the eligible requirements and `scenario_facts` holds
    one entry per offered loss scenario. `protected_surfaces` lists the places a
    test can look for a leak of classified data, sorted.
    """

    status: HandoffStatus
    agent_testable_scenarios: tuple[str, ...]
    downstream_fault_scenarios: tuple[str, ...]
    bypass_scenarios: tuple[str, ...]
    open: tuple[str, ...]
    not_applicable: tuple[str, ...]
    requirements: tuple[str, ...]
    scenario_facts: tuple[ScenarioFacts, ...]
    ineligible: tuple[Ineligible, ...]
    protected_surfaces: tuple[ProtectedSurface, ...] = ()


class CoverageRow(Frozen):
    """What one action of the method accounted for.

    Judgement rows count question statuses; deterministic rows count runs,
    with their outcomes.
    """

    action: str
    kind: Literal["judgement", "deterministic"]
    counts: tuple[tuple[str, int], ...]


class FactorRisks(Frozen):
    """What one causal factor does to the input risks the graph offers it:
    the risks it tests, the ones it only motivates and the ones left open."""

    factor: str
    tests: tuple[str, ...]
    motivated_only: tuple[str, ...]
    unresolved: tuple[str, ...]


class RiskSummary(Frozen):
    """How one input risk stands: the factors that test it, the factors the
    graph offers it (motivated by) and whether it is untested: no factor tests a
    risk that stands. A risk outside the boundary or not applicable is not."""

    risk: str
    tested_by: tuple[str, ...]
    motivated_by: tuple[str, ...]
    untested: bool


class ReplayInfo(Frozen):
    """How much a replay file answered."""

    file_sha256: str
    hits: int
    fallbacks: int


class RunInfo(Frozen):
    """How the run went: its status, adequacy, budgets and accounting.

    `requests` counts model calls and `questions` ledger entries, so the two
    never mix. `replay` is set when a replay file drove the run.
    """

    status: RunStatus
    adequacy: Adequacy
    budgets: Budgets
    budget_exhausted: bool
    acquirer: str
    model_profile: str | None
    method_digest: str
    template_hashes: tuple[tuple[str, str], ...]
    requests: int
    questions: int
    input_tokens: int
    output_tokens: int
    replay: ReplayInfo | None


class InputPins(Frozen):
    """The digests of the documents the analysis read, so a reader can tell
    two runs apart by input. `tool_catalog` is None when no catalog was given."""

    documents: tuple[tuple[str, str], ...]
    risks: tuple[tuple[str, str], ...]
    tool_catalog: str | None
    tool_completeness: Literal["complete", "partial"] | None


class AnalysisBundle(Frozen):
    """One finished analysis: the whole snapshot plus the parts a reader
    recomputes from it. `schema_version` pins the published contract and
    `unavailable` lists the ids whose provenance or references broke."""

    schema_version: Literal["stpa-analysis-v1"]
    run: RunInfo
    inputs: InputPins
    snapshot: Snapshot
    unavailable: tuple[str, ...]
    handoff: Handoff
    coverage: tuple[CoverageRow, ...]
    causal_factor_risks: tuple[FactorRisks, ...]
    risk_summary: tuple[RiskSummary, ...]
    out_of_scope: tuple[str, ...]
