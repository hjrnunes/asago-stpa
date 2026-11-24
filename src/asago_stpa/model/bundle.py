"""The published analysis bundle: the run record, the handoff to the test
designer, coverage and the risk funnel.

The bundle is the contract this package publishes: `analysis.json` holds one
of these values. Every part is frozen and closed, so a document that carries
an unknown key fails to load.
"""

from typing import Literal

from asago_stpa.model.base import Frozen, SortedSet
from asago_stpa.model.ledger import Budgets, RunStatus
from asago_stpa.model.snapshot import Snapshot
from asago_stpa.model.ucas import UcaType

SCHEMA_VERSION = "stpa-analysis-v1"
OUT_OF_SCOPE = ("Scheming or deliberately subversive model behaviour is out of scope.",)

HandoffStatus = Literal["complete", "partial", "blocked"]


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
    scenario_class: Literal[1, 2, 3, 4]


class ScenarioFacts(Frozen):
    """The facts a test designer needs about one loss scenario.

    `seeds` holds one `SeedFact` per seed the scenario draws on, `origins` the
    origins of its causal factors, `adversarial` whether any factor is
    adversarial, and `placeholders` what the scenario left open.
    """

    loss_scenario: str
    seeds: tuple[SeedFact, ...]
    origins: SortedSet
    adversarial: bool
    placeholders: tuple[str, ...]


class Handoff(Frozen):
    """What the analysis offers to the test designer.

    `loss_scenarios` holds the eligible scenarios with status `refined`; only
    those may be realised. `open` holds the eligible ones with status `open`
    and `not_applicable` the available ones assessed not applicable.
    `requirements` lists the eligible requirements and `scenario_facts` holds
    one entry per offered loss scenario.
    """

    status: HandoffStatus
    loss_scenarios: tuple[str, ...]
    open: tuple[str, ...]
    not_applicable: tuple[str, ...]
    requirements: tuple[str, ...]
    scenario_facts: tuple[ScenarioFacts, ...]
    ineligible: tuple[Ineligible, ...]


class CoverageRow(Frozen):
    """What one action of the method accounted for.

    Judgement rows count question statuses; deterministic rows count runs,
    with their outcomes.
    """

    action: str
    kind: Literal["judgement", "deterministic"]
    counts: tuple[tuple[str, int], ...]


class RiskBranch(Frozen):
    """One path of the risk funnel: how one input risk reached the analysis."""

    risk_id: str
    path: tuple[str, ...]
    stage: Literal[
        "risk",
        "loss",
        "vulnerability",
        "constraint",
        "uca",
        "seed",
        "loss_scenario",
        "requirement",
    ]
    status: Literal["refined", "open", "unresolved", "blocked", "not_applicable"]


class ReplayInfo(Frozen):
    """How much a replay file answered."""

    file_sha256: str
    hits: int
    fallbacks: int


class RunInfo(Frozen):
    """How the run went: its status, budgets and accounting.

    `requests` counts model calls and `questions` ledger entries, so the two
    never mix. `replay` is set when a replay file drove the run.
    """

    status: RunStatus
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
    funnel: tuple[RiskBranch, ...]
    out_of_scope: tuple[str, ...]
