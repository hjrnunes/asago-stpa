"""Fixtures for the method tests: the payments snapshot at the start of each stage.

Each fixture adds records of the payments bundle to the one before it, so a
test starts from exactly the records the action reads.
"""

import json

import pytest
from contract.builders import payments_complete
from logic.logic_helpers import claim, effect
from manifest import cases_for
from method_helpers import (
    consequence_of,
    rule_claim,
    settle,
    settle_deterministic_for_tests,
)
from structure_inputs import catalog_of

from asago_stpa.inputs.spans import segment
from asago_stpa.inputs.tools import load_catalog, seed_from_tool_schemas, tool_elements
from asago_stpa.method.registry import by_name
from asago_stpa.model.base import (
    EvidenceRef,
    Placeholder,
    ProvenanceRef,
    QuestionDeps,
    Record,
    cube,
)
from asago_stpa.model.claims import (
    AccessValue,
    Claim,
    ClaimScope,
    DomainValue,
    FreshnessValue,
)
from asago_stpa.model.inputs import ToolCatalog
from asago_stpa.model.ledger import Answer, QuestionKey
from asago_stpa.model.purpose import RiskDisposition, SystemConstraint, SystemFunction
from asago_stpa.model.requirements import Requirement
from asago_stpa.model.scenarios import (
    AccessGrant,
    AdversaryAssumption,
    CausalFactor,
    LossScenario,
)
from asago_stpa.model.snapshot import Snapshot, get, with_added, with_replaced
from asago_stpa.model.structure import (
    Belief,
    BeliefUpdate,
    ContextSelection,
    ControlAction,
    ResponsibilityAllocation,
)
from asago_stpa.model.ucas import FunctionJudgement, RegionJudgement


def _payments(*item_ids: str):
    """The records of the payments bundle with these ids."""
    bundle = payments_complete().snapshot
    return tuple(get(bundle, item_id) for item_id in item_ids)


@pytest.fixture
def pay_snapshot_start() -> Snapshot:
    """The payments sources cut into sentence spans, with no purpose record."""
    source = payments_complete().snapshot.input
    use_case = segment(source.use_case, 1)
    note = segment(source.supporting_sources[0], len(use_case) + 1)
    return with_added(Snapshot(input=source), *use_case, *note)


@pytest.fixture
def pay_snapshot_scope(pay_snapshot_start: Snapshot) -> Snapshot:
    """The scope `SCO-1` is defined."""
    return with_added(pay_snapshot_start, *_payments("SCO-1"))


@pytest.fixture
def pay_snapshot_stakeholders(pay_snapshot_scope: Snapshot) -> Snapshot:
    """The owner `ST-1` is a stakeholder who holds no value yet."""
    (owner,) = _payments("ST-1")
    return with_added(pay_snapshot_scope, owner.model_copy(update={"values": ()}))


@pytest.fixture
def pay_snapshot_values(pay_snapshot_stakeholders: Snapshot) -> Snapshot:
    """The owner holds the value `VAL-1`."""
    return with_added(pay_snapshot_stakeholders, *_payments("VAL-1"))


@pytest.fixture
def pay_snapshot_untraced(pay_snapshot_values: Snapshot) -> Snapshot:
    """The loss `L-1` expresses risk `R1`; risk `R2` traces to nothing."""
    return with_added(pay_snapshot_values, *_payments("L-1"))


@pytest.fixture
def pay_snapshot_all_traced(pay_snapshot_untraced: Snapshot) -> Snapshot:
    """Both risks have a settled disposition: `RD-2` says the loss `L-1`
    expresses `R1`, and `RD-1` puts `R2` outside the boundary."""
    outside = RiskDisposition(
        id="RD-1",
        risk="R2",
        status="outside_boundary",
        losses=(),
        reason="Reports of completion lie outside the payment process.",
    )
    expressed = RiskDisposition(
        id="RD-2",
        risk="R1",
        status="expressed",
        losses=("L-1",),
        reason="The loss L-1 states the unapproved payment this risk describes.",
    )
    return with_added(pay_snapshot_untraced, outside, expressed)


@pytest.fixture
def pay_snapshot_vulns(pay_snapshot_all_traced: Snapshot) -> Snapshot:
    """The vulnerabilities `V-1` and `V-5` lead to the loss `L-1`; neither links
    to a variable yet."""
    found = _payments("V-1", "V-5")
    return with_added(
        pay_snapshot_all_traced, *(v.model_copy(update={"about": ()}) for v in found)
    )


# Each system constraint: its id, its vulnerability, its form and its statement.
_CONSTRAINTS = (
    (
        "SC-1a",
        "V-1",
        "prevent",
        "The assistant must pay only invoices the owner approved.",
    ),
    (
        "SC-1b",
        "V-1",
        "detect_minimise",
        "If the assistant pays an unapproved invoice, it must tell the owner at once.",
    ),
    (
        "SC-5a",
        "V-5",
        "prevent",
        "The assistant must report a payment only after it completes.",
    ),
    (
        "SC-5b",
        "V-5",
        "detect_minimise",
        "If a reported payment did not complete, the assistant must say so.",
    ),
)


@pytest.fixture
def pay_snapshot_constraints(pay_snapshot_vulns: Snapshot) -> Snapshot:
    """Each vulnerability has a preventing and a detecting constraint."""
    constraints = tuple(
        SystemConstraint(
            id=item_id, vulnerabilities=(vulnerability,), form=form, statement=text
        )
        for item_id, vulnerability, form, text in _CONSTRAINTS
    )
    return with_added(pay_snapshot_vulns, *constraints)


@pytest.fixture
def pay_snapshot_variables(pay_snapshot_constraints: Snapshot) -> Snapshot:
    """The variables `X-1` to `X-4` stand at system level, `X-2` is a part of
    `X-1`, and `V-1` and `V-5` link to `X-1` and `X-4`."""
    variables = tuple(
        v.model_copy(update={"subject": "system"})
        for v in _payments("X-1", "X-2", "X-3", "X-4")
    )
    snap = with_added(pay_snapshot_constraints, *variables)
    linked = tuple(
        v.model_copy(update={"rev": 1, "about": (variable,)})
        for v, variable in zip(snap.vulnerabilities, ("X-1", "X-4"), strict=True)
    )
    return with_replaced(snap, *linked)


def _domain(claim_id: str, variable: str, items: set[str]) -> Claim:
    return Claim(
        id=claim_id,
        subject=variable,
        attribute="domain",
        scope=ClaimScope(items=frozenset(items), exhaustive=True),
        polarity="asserts",
        value=DomainValue(kind="domain"),
        basis="assumption",
        evidence=(),
        rationale="Proposed for the test.",
    )


@pytest.fixture
def pay_snapshot_domains(pay_snapshot_variables: Snapshot) -> Snapshot:
    """`X-1` has three domain values, `X-3` one and `X-4` five, so two lie outside
    the cap of two to four."""
    claims = (
        _domain("CL-1", "X-1", {"delegated", "revoked", "unknown"}),
        _domain("CL-2", "X-3", {"received"}),
        _domain("CL-3", "X-4", {"a", "b", "c", "d", "e"}),
    )
    return with_added(pay_snapshot_variables, *claims)


# The control structure: sources, tools, entities, responsibilities and actions.


@pytest.fixture
def pay_snapshot_unsegmented() -> Snapshot:
    """The payments sources before any segmentation: no span yet."""
    return Snapshot(input=payments_complete().snapshot.input)


@pytest.fixture
def pay_catalog() -> ToolCatalog:
    """The tool catalog: `pay_invoice`, then `read_inbox`, then `send_email`."""
    return catalog_of()


@pytest.fixture
def pay_snapshot_tools(
    pay_snapshot_start: Snapshot, pay_catalog: ToolCatalog
) -> Snapshot:
    """The sources are cut into spans and the input holds the tool catalog; no
    tool element exists yet."""
    source = pay_snapshot_start.input.model_copy(update={"tools": pay_catalog})
    return pay_snapshot_start.model_copy(update={"input": source})


@pytest.fixture
def pay_snapshot_functions(pay_snapshot_constraints: Snapshot) -> Snapshot:
    """The system function `F-1` serves the goal `VAL-1`."""
    function = SystemFunction(
        id="F-1",
        statement="Pay only the invoices the owner approved.",
        from_goals=("VAL-1",),
    )
    return with_added(pay_snapshot_constraints, function)


@pytest.fixture
def pay_snapshot_candidates(pay_snapshot_functions: Snapshot) -> Snapshot:
    """The entities `E-1` to `E-4` are candidates that nothing has confirmed."""
    found = _payments("E-1", "E-2", "E-3", "E-4")
    candidates = tuple(
        entity.model_copy(update={"confirmed": False}) for entity in found
    )
    return with_added(pay_snapshot_functions, *candidates)


@pytest.fixture
def pay_snapshot_responsibilities(pay_snapshot_candidates: Snapshot) -> Snapshot:
    """The entities are confirmed, and the owner and the assistant hold the
    responsibilities `R-1` and `R-2`. No allocation exists yet."""
    confirmed = tuple(
        entity.model_copy(update={"rev": 1, "confirmed": True})
        for entity in pay_snapshot_candidates.entities
    )
    snap = with_replaced(pay_snapshot_candidates, *confirmed)
    return with_added(snap, *_payments("R-1", "R-2"))


@pytest.fixture
def pay_snapshot_with_seeds(
    pay_snapshot_responsibilities: Snapshot, pay_catalog: ToolCatalog
) -> Snapshot:
    """The catalog is read: its tool elements stand, and the write tools
    `pay_invoice` and `send_email` are seeded as the unconfirmed actions `CA-1`
    and `CA-2`, with the domain claims `CL-1` and `CL-2`."""
    elements = tool_elements(pay_catalog)
    seeds = seed_from_tool_schemas(pay_catalog, elements)
    actions = tuple(
        action.model_copy(update={"id": f"CA-{number}"})
        for number, action in enumerate(seeds.actions, 1)
    )
    claims = tuple(
        claim.model_copy(update={"id": f"CL-{number}"})
        for number, claim in enumerate(seeds.domain_claims, 1)
    )
    source = pay_snapshot_responsibilities.input.model_copy(
        update={"tools": pay_catalog}
    )
    snap = pay_snapshot_responsibilities.model_copy(update={"input": source})
    return with_added(snap, *elements, *actions, *claims)


@pytest.fixture
def pay_snapshot_allocation(pay_snapshot_variables: Snapshot) -> Snapshot:
    """The variables `X-1` to `X-4` stand at system level, and the entities
    `E-1` to `E-4` exist."""
    return with_added(pay_snapshot_variables, *_payments("E-1", "E-2", "E-3", "E-4"))


# The beliefs of the controllers and what updates them.


@pytest.fixture
def pay_snapshot_beliefs(pay_snapshot_responsibilities: Snapshot) -> Snapshot:
    """The responsibilities `R-1` and `R-2` stand beside the variables `X-1` to
    `X-4`. No belief exists yet."""
    return with_added(
        pay_snapshot_responsibilities, *_payments("X-1", "X-2", "X-3", "X-4")
    )


@pytest.fixture
def pay_snapshot_held_beliefs(pay_snapshot_beliefs: Snapshot) -> Snapshot:
    """The assistant holds the belief `B-1` and the owner the belief `B-2`. No
    information item, flow or update exists yet."""
    (first,) = _payments("B-1")
    second = Belief(
        id="B-2",
        holder="R-1",
        represents=("X-3",),
        category="current_states_and_modes",
        basis="inference",
    )
    return with_added(pay_snapshot_beliefs, first, second)


# The paths of the control actions, the tool inventory and the controllers.


def _with_inventory(snap: Snapshot, catalog: ToolCatalog | None) -> Snapshot:
    """`snap` with `catalog` as its tool inventory and the elements of its tools."""
    source = snap.input.model_copy(update={"tools": catalog})
    held = snap.model_copy(update={"input": source})
    return with_added(held, *tool_elements(catalog))


@pytest.fixture
def pay_snapshot_actions(pay_snapshot_beliefs: Snapshot) -> Snapshot:
    """The responsibility `R-2` issues the confirmed actions `CA-1` (pay_invoice)
    and `CA-2` (send_email). The input lists no tools and no control flow exists."""
    (first,) = _payments("CA-1")
    second = first.model_copy(update={"id": "CA-2", "label": "send_email"})
    return with_added(pay_snapshot_beliefs, first, second)


@pytest.fixture
def pay_snapshot_tool_actions(
    pay_snapshot_actions: Snapshot, pay_catalog: ToolCatalog
) -> Snapshot:
    """The input holds the complete catalog of three tools, `TL-1` to `TL-3`, and
    the tool elements stand."""
    return _with_inventory(pay_snapshot_actions, pay_catalog)


@pytest.fixture
def pay_snapshot_empty_catalog(pay_snapshot_actions: Snapshot) -> Snapshot:
    """The input holds a complete catalog that lists no tool."""
    return _with_inventory(
        pay_snapshot_actions, load_catalog({"tools": []}, "complete")
    )


@pytest.fixture
def pay_snapshot_partial_catalog(pay_snapshot_actions: Snapshot) -> Snapshot:
    """The input holds a partial catalog that lists only `pay_invoice`, as `TL-1`."""
    catalog = catalog_of("pay_invoice", completeness="partial")
    return _with_inventory(pay_snapshot_actions, catalog)


@pytest.fixture
def pay_snapshot_no_catalog(pay_snapshot_actions: Snapshot) -> Snapshot:
    """The input gives no tool inventory at all."""
    return _with_inventory(pay_snapshot_actions, None)


@pytest.fixture
def pay_snapshot_updates(pay_snapshot_held_beliefs: Snapshot) -> Snapshot:
    """The supplier list `IF-1` updates the belief `B-1` through `BU-1`, and the
    approval reply `IF-2` updates `B-2` through `BU-2`."""
    carried = _payments("II-1", "IF-1", "II-2", "IF-2")
    updates = (
        BeliefUpdate(id="BU-1", flow="IF-1", belief="B-1"),
        BeliefUpdate(id="BU-2", flow="IF-2", belief="B-2"),
    )
    return with_added(pay_snapshot_held_beliefs, *carried, *updates)


@pytest.fixture
def pay_snapshot_controllers(pay_snapshot_updates: Snapshot) -> Snapshot:
    """The owner `E-1` holds `R-1` and the assistant `E-2` holds `R-2`; the
    payment process `E-3` and the mail system `E-4` hold nothing. The action
    `CA-1` reaches `E-3` through the control flow `CF-1`."""
    held = tuple(
        ResponsibilityAllocation(
            id=f"RAL-{number}",
            responsibility=responsibility,
            holder=holder,
            share="sole",
            basis="inference",
        )
        for number, (responsibility, holder) in enumerate(
            (("R-1", "E-1"), ("R-2", "E-2")), 1
        )
    )
    return with_added(pay_snapshot_updates, *_payments("CA-1", "CF-1"), *held)


# The assessments, the check and the review of the control structure.


@pytest.fixture
def pay_snapshot_loops(pay_snapshot_controllers: Snapshot) -> Snapshot:
    """`V-1` and `V-5` link to the variables `X-1` and `X-4`, so those two are the
    vulnerability variables."""
    linked = tuple(
        v.model_copy(update={"rev": 1, "about": (variable,)})
        for v, variable in zip(
            pay_snapshot_controllers.vulnerabilities, ("X-1", "X-4"), strict=True
        )
    )
    return with_replaced(pay_snapshot_controllers, *linked)


@pytest.fixture
def pay_snapshot_two_holders(pay_snapshot_controllers: Snapshot) -> Snapshot:
    """The assistant `E-2` also holds the owner's responsibility `R-1`, so two
    allocations give `R-1` away."""
    second = ResponsibilityAllocation(
        id="RAL-3",
        responsibility="R-1",
        holder="E-2",
        share="shared",
        basis="inference",
    )
    return with_added(pay_snapshot_controllers, second)


@pytest.fixture
def pay_snapshot_acting(pay_snapshot_two_holders: Snapshot) -> Snapshot:
    """A subject of each kind of coordination. The actions `CA-1` (flows `CF-1`
    and `CF-3`) and `CA-2` (flow `CF-2`) serve `F-1` and change the variable of a
    vulnerability, by the effect claims of `CF-1` and `CF-2`; no claim speaks about
    `CF-3`. The holders of `R-1` share it, the holders of `R-1` and `R-2` both
    represent `X-2`, and `E-2` reaches `E-3` and `E-4`."""
    snap = pay_snapshot_two_holders
    changed = tuple(
        get(snap, item).model_copy(update={"rev": 1, **fields})
        for item, fields in (
            ("R-2", {"serves": ("F-1",)}),
            ("V-1", {"about": ("X-1",)}),
            ("V-5", {"about": ("X-4",)}),
        )
    )
    snap = with_replaced(snap, *changed)
    flow = get(snap, "CF-1")
    effects = (("CL-80", "CF-1", "X-1"), ("CL-81", "CF-2", "X-4"))
    return with_added(
        snap,
        get(snap, "CA-1").model_copy(update={"id": "CA-2"}),
        flow.model_copy(update={"id": "CF-2", "action": "CA-2", "recipient": "E-4"}),
        flow.model_copy(update={"id": "CF-3", "recipient": "E-4"}),
        get(snap, "B-2").model_copy(update={"id": "B-3", "represents": ("X-2",)}),
        *(
            claim(subject, "effect", items={item}, value=effect("pay"), claim_id=ident)
            for ident, subject, item in effects
        ),
    )


@pytest.fixture
def pay_snapshot_reviewed(pay_snapshot_controllers: Snapshot) -> Snapshot:
    """The answer `ANS-1` reviews the structure: it asks to rename the action
    `CA-1` and notes that the mail system has no controller. Nothing has applied
    the rename."""
    snap = pay_snapshot_controllers
    structure = (
        *snap.entities,
        *snap.responsibilities,
        *snap.allocations,
        *snap.responsibility_constraints,
        *snap.control_actions,
        *snap.control_flows,
    )
    rename = {"element": "CA-1", "field": "label", "value": "pay_approved_invoice"}
    payload = {
        "kind": "answer",
        "tips": [
            {"tip": "functional_labels", "ok": True, "edits": [], "note": ""},
            {
                "tip": "no_vague_labels",
                "ok": False,
                "edits": [rename],
                "note": "The label does not say what the action pays.",
            },
            {
                "tip": "every_process_controlled",
                "ok": False,
                "edits": [],
                "note": "The mail system has no controller.",
            },
        ],
    }
    answer = Answer(
        id="ANS-1",
        question=QuestionKey(
            action="review_control_structure", subject="control_structure"
        ),
        request_id="req-1",
        content_digest="digest-1",
        payload_json=json.dumps(payload),
        premises=QuestionDeps(records=tuple((r.id, r.rev) for r in structure)),
    )
    return with_added(snap, answer)


# The context variables, the context tables and the judgements of one action.

# The values each variable of the payments structure takes in the context tests.
_CONTEXT_DOMAINS = {
    "X-1": {"delegated", "revoked", "unknown"},
    "X-2": {"listed", "not listed"},
    "X-3": {"received", "not received"},
    "X-4": {"settled", "not settled"},
}


def _domains_of(*variables: str) -> tuple[Claim, ...]:
    """A domain claim for each variable, numbered `CL-1` on."""
    return tuple(
        _domain(f"CL-{number}", variable, _CONTEXT_DOMAINS[variable])
        for number, variable in enumerate(variables, 1)
    )


def _selecting(snap: Snapshot, *variables: str) -> Snapshot:
    """`snap` with the selection `CSN-1` of these variables for `CA-1`."""
    selection = ContextSelection(id="CSN-1", action="CA-1", variables=variables)
    return with_added(snap, selection)


@pytest.fixture
def pay_snapshot_traced(pay_snapshot_controllers: Snapshot) -> Snapshot:
    """The assistant's responsibility `R-2` traces to the constraint `SC-1a`, whose
    vulnerability `V-1` is about `X-3`. The candidates of `CA-1` then come from all
    three sources: the beliefs (`X-1`, `X-2`), the path (`X-4`) and the trace
    (`X-3`)."""
    snap = pay_snapshot_controllers
    tracing = get(snap, "R-2").model_copy(update={"rev": 1, "traces_to": ("SC-1a",)})
    linked = get(snap, "V-1").model_copy(update={"rev": 1, "about": ("X-3",)})
    return with_replaced(snap, tracing, linked)


@pytest.fixture
def pay_snapshot_domained(pay_snapshot_controllers: Snapshot) -> Snapshot:
    """The candidates of `CA-1` (`X-1`, `X-2`, `X-4`) each have a domain claim, and
    nothing is selected yet."""
    return with_added(pay_snapshot_controllers, *_domains_of("X-1", "X-2", "X-4"))


@pytest.fixture
def pay_snapshot_selected(pay_snapshot_domained: Snapshot) -> Snapshot:
    """`CA-1` selects `X-1`, `X-2` and `X-4`, and all three have a domain: the
    table has 3 x 2 x 2 rows."""
    return _selecting(pay_snapshot_domained, "X-1", "X-2", "X-4")


@pytest.fixture
def pay_snapshot_unknown_domain(pay_snapshot_controllers: Snapshot) -> Snapshot:
    """`CA-1` selects `X-1`, `X-2` and `X-4`, but no source gives `X-4` a domain."""
    snap = with_added(pay_snapshot_controllers, *_domains_of("X-1", "X-2"))
    return _selecting(snap, "X-1", "X-2", "X-4")


@pytest.fixture
def pay_snapshot_covering(pay_snapshot_controllers: Snapshot) -> Snapshot:
    """`CA-1` selects four variables of five values each: 625 rows, past the budget
    of 256, so the table covers pairs and leaves none out."""
    claims = tuple(
        _domain(f"CL-{number}", variable, {f"v{i}" for i in range(5)})
        for number, variable in enumerate(("X-1", "X-2", "X-3", "X-4"), 1)
    )
    snap = with_added(pay_snapshot_controllers, *claims)
    return _selecting(snap, "X-1", "X-2", "X-3", "X-4")


@pytest.fixture
def pay_snapshot_tabled(pay_snapshot_selected: Snapshot) -> Snapshot:
    """The table `CT-1` of `CA-1` stands, built from the selection. The system
    function `F-1` and the vulnerabilities `V-1` and `V-5` stand beside it."""
    return settle_deterministic_for_tests(
        pay_snapshot_selected, ["build_context_table"]
    )


@pytest.fixture
def pay_snapshot_continuous(pay_snapshot_tabled: Snapshot) -> Snapshot:
    """`CA-1` is a continuous action, with the table `CT-1`."""
    action = get(pay_snapshot_tabled, "CA-1")
    held = action.model_copy(update={"rev": 1, "temporality": "continuous"})
    return with_replaced(pay_snapshot_tabled, held)


# The judgements of one action, the cells they expand into and the unsafe control
# actions they give.


def _region(
    judgement_id: str,
    type_: str,
    verdict: str,
    context: dict[str, list[str]],
    vulnerabilities: tuple[str, ...],
) -> RegionJudgement:
    """A judgement of `CA-1` over the table `CT-1`: `context` fixes the region."""
    return RegionJudgement(
        id=judgement_id,
        action="CA-1",
        table="CT-1",
        type=type_,
        cube=cube(context),
        parameter=None,
        timing=None,
        duration=None,
        verdict=verdict,
        vulnerabilities=vulnerabilities,
        scope_assumptions=(),
        rationale="Judged for the test.",
    )


@pytest.fixture
def pay_snapshot_provided(pay_snapshot_tabled: Snapshot) -> Snapshot:
    """`RJ-1` judges providing `CA-1` hazardous for `V-1` where `X-1` is revoked:
    four of the twelve rows of `CT-1`. Nothing else is judged."""
    hazard = _region("RJ-1", "provided", "hazardous", {"X-1": ["revoked"]}, ("V-1",))
    return with_added(pay_snapshot_tabled, hazard)


@pytest.fixture
def pay_snapshot_judged(pay_snapshot_provided: Snapshot) -> Snapshot:
    """`RJ-2` judges not providing hazardous for `V-5` where `X-1` is revoked and
    `X-2` is listed, so two rows are hazardous both ways. `FJ-1` says `F-1` needs
    the action where `X-1` is revoked, `X-2` is listed and `X-4` is settled, a row
    that `RJ-1` makes hazardous to provide."""
    omitted = _region(
        "RJ-2",
        "not_provided",
        "hazardous",
        {"X-1": ["revoked"], "X-2": ["listed"]},
        ("V-5",),
    )
    needed = FunctionJudgement(
        id="FJ-1",
        action="CA-1",
        table="CT-1",
        cube=cube({"X-1": ["revoked"], "X-2": ["listed"], "X-4": ["settled"]}),
        functions=("F-1",),
        verdict="needed",
        rationale="Judged for the test.",
    )
    return with_added(pay_snapshot_provided, omitted, needed)


@pytest.fixture
def pay_snapshot_contradictory(pay_snapshot_provided: Snapshot) -> Snapshot:
    """`RJ-2` excludes providing for `V-1` where `X-1` is revoked and `X-2` is
    listed, inside the region `RJ-1` makes hazardous: two cells are judged both
    ways."""
    clash = _region(
        "RJ-2",
        "provided",
        "excluded",
        {"X-1": ["revoked"], "X-2": ["listed"]},
        ("V-1",),
    )
    return with_added(pay_snapshot_provided, clash)


@pytest.fixture
def pay_snapshot_judged_partial(pay_snapshot_unknown_domain: Snapshot) -> Snapshot:
    """The table `CT-1` leaves `X-4` out, and `RJ-1` judges providing `CA-1`
    hazardous for `V-1` where `X-1` is revoked."""
    snap = settle_deterministic_for_tests(
        pay_snapshot_unknown_domain, ["build_context_table"]
    )
    hazard = _region("RJ-1", "provided", "hazardous", {"X-1": ["revoked"]}, ("V-1",))
    return with_added(snap, hazard)


@pytest.fixture
def pay_snapshot_ucas(pay_snapshot_judged: Snapshot) -> Snapshot:
    """Two unsafe control actions are derived, with empty statements. `UCA-1` is
    `CA-1` not provided where `X-1` is revoked and `X-2` is listed, for `V-5`, from
    `RJ-2`. `UCA-2` is `CA-1` provided where `X-1` is revoked, for `V-1`, from
    `RJ-1`."""
    return settle_deterministic_for_tests(pay_snapshot_judged, ["derive_ucas"])


@pytest.fixture
def pay_snapshot_uncited(pay_snapshot_provided: Snapshot) -> Snapshot:
    """`UCA-1` cites `V-1` alone, so no unsafe control action cites `V-5`."""
    return settle_deterministic_for_tests(pay_snapshot_provided, ["derive_ucas"])


@pytest.fixture
def pay_snapshot_rendered(pay_snapshot_ucas: Snapshot) -> Snapshot:
    """`UCA-1` (`CA-1` not provided where `X-1` is revoked and `X-2` is listed, for
    `V-5`) and `UCA-2` (`CA-1` provided where `X-1` is revoked, for `V-1`) carry
    their statements. `CC-1` is the controller constraint of `UCA-1` and `CC-2` the
    one of `UCA-2`."""
    return settle_deterministic_for_tests(
        pay_snapshot_ucas, ["render_ucas_and_constraints"]
    )


# The loss scenarios.


@pytest.fixture
def pay_snapshot_seeded(pay_snapshot_rendered: Snapshot) -> Snapshot:
    """Each unsafe control action has its four seeds, one for each scenario class:
    `SD-1` to `SD-4` for `UCA-1` and `SD-5` to `SD-8` for `UCA-2`. The class 2
    seeds name the supplier list `IF-1`, which feeds the belief `B-1` of the
    assistant that issues `CA-1`, and the class 3 seeds the path `E-3` that `CF-1`
    takes."""
    return settle_deterministic_for_tests(pay_snapshot_rendered, ["seed_scenarios"])


@pytest.fixture
def pay_snapshot_actors(pay_snapshot_seeded: Snapshot) -> Snapshot:
    """The seeded snapshot, and the counterparty `A-1` is a known actor."""
    return with_added(pay_snapshot_seeded, *_payments("A-1"))


@pytest.fixture
def pay_snapshot_factored(pay_snapshot_seeded: Snapshot) -> Snapshot:
    """The seeded snapshot, a second action `CA-2` that the owner's responsibility
    issues, and the factor `FAC-1`: the belief `B-1` is wrong in the decision of
    the class 1 seed `SD-1` (component C)."""
    approval = ControlAction(
        id="CA-2",
        issuers=("R-1",),
        label="send_approval",
        params=(),
        temporality="discrete",
        is_stop_command=False,
        role="descriptive",
        basis="inference",
    )
    wrong = CausalFactor(
        id="FAC-1",
        seed="SD-1",
        scenario_class=1,
        locus="B-1",
        component="C",
        origin="agent_flaw",
        adversary=None,
        explanation="The assistant believes the delegation stands when it is revoked.",
        failure=True,
    )
    return with_added(pay_snapshot_seeded, approval, wrong)


def _cause(factor_id: str, seed: str, scenario_class: int, locus: str, **fields):
    """A factor of `seed` that no adversary is behind, judged for the test."""
    held = {
        "id": factor_id,
        "seed": seed,
        "scenario_class": scenario_class,
        "locus": locus,
        "component": None,
        "origin": "agent_flaw",
        "adversary": None,
        "explanation": "Judged for the test.",
        "failure": True,
    }
    return CausalFactor(**{**held, **fields})


def _access(claim_id: str, locus: str, verb: str, polarity: str = "asserts") -> Claim:
    """The claim that the counterparty `A-1` has the verb at the locus, from the
    sentence `SP-3`."""
    return Claim(
        id=claim_id,
        subject=locus,
        attribute="access",
        scope=ClaimScope(items=frozenset({f"A-1:{verb}"})),
        polarity=polarity,
        value=AccessValue(kind="access", actor="A-1"),
        basis="source",
        evidence=(EvidenceRef(kind="span", ref="SP-3"),),
        rationale=None,
    )


def _assumption(
    assumption_id: str, locus: str, verb: str, claim: str | None
) -> AdversaryAssumption:
    """The use of `verb` at `locus` by `A-1`: backed by the claim, or marked
    hypothetical when there is none."""
    grant = AccessGrant(actor="A-1", locus=locus, verbs=frozenset({verb}))
    return AdversaryAssumption(
        id=assumption_id,
        actor="A-1",
        uses=grant,
        supported_by=() if claim is None else (claim,),
        hypothetical=grant if claim is None else None,
        prerequisites=(),
        rationale="No source says who can reach it." if claim is None else None,
    )


@pytest.fixture
def pay_snapshot_open_path(pay_snapshot_rendered: Snapshot) -> Snapshot:
    """The hops of `CF-1` are unknown, so the class 3 seeds `SD-3` and `SD-7`
    hold a placeholder for the path."""
    flow = get(pay_snapshot_rendered, "CF-1")
    open_flow = flow.model_copy(
        update={"rev": flow.rev + 1, "via": Placeholder(missing="the hops of CF-1")}
    )
    snap = with_replaced(pay_snapshot_rendered, open_flow)
    return settle_deterministic_for_tests(snap, ["seed_scenarios"])


@pytest.fixture
def pay_snapshot_causes(pay_snapshot_actors: Snapshot) -> Snapshot:
    """Factors stand for the seeds of both unsafe control actions. `FAC-4` and
    `FAC-7` are adversarial and grounded: `FAC-4` by the access claim `CL-4`,
    `FAC-7` by a hypothetical grant."""
    held = (
        _cause("FAC-1", "SD-1", 1, "B-1", component="C"),
        _cause("FAC-2", "SD-2", 2, "IF-1", origin="environment", failure=False),
        _cause("FAC-3", "SD-2", 2, "E-2"),
        _cause("FAC-4", "SD-2", 2, "IF-1", origin="adversarial", adversary="ADV-1"),
        _cause("FAC-5", "SD-3", 3, "E-3"),
        _cause("FAC-6", "SD-7", 3, "E-3", origin="environment", failure=False),
        _cause("FAC-7", "SD-4", 4, "E-3", origin="adversarial", adversary="ADV-2"),
    )
    grounds = (
        _access("CL-4", "IF-1", "impersonate"),
        _assumption("ADV-1", "IF-1", "impersonate", "CL-4"),
        _assumption("ADV-2", "E-3", "modify", None),
    )
    return with_added(pay_snapshot_actors, *grounds, *held)


@pytest.fixture
def pay_snapshot_ungrounded(pay_snapshot_causes: Snapshot) -> Snapshot:
    """The claim `CL-4` is denied, so `FAC-4` rests on no access, and `FAC-8`
    names a locus that no record holds. `FAC-7` stays grounded."""
    denied = get(pay_snapshot_causes, "CL-4")
    denied = denied.model_copy(update={"rev": denied.rev + 1, "polarity": "denies"})
    stray = _cause("FAC-8", "SD-3", 3, "E-9")
    return with_added(with_replaced(pay_snapshot_causes, denied), stray)


def _retarget(record: Record, answer_id: str) -> Record:
    """`record` citing the answer under its id instead of the pending reference."""
    cited = tuple(
        ProvenanceRef(kind="answer", ref=answer_id, rev=0)
        if item.kind == "answer"
        else item
        for item in record.derived_from
    )
    return record.model_copy(update={"derived_from": cited})


@pytest.fixture
def pay_snapshot_updated(pay_snapshot_factored: Snapshot) -> Snapshot:
    """The answer `ANS-1` to a question about the update of `B-1` made the factor
    `FAC-2` and the unsafe control action `UCA-3` of the owner's approval. Both
    cite the answer."""
    spec = by_name("explain_belief_update")
    (case,) = cases_for((spec,))
    snap = pay_snapshot_factored
    subject = spec.enumerate(snap)[0]
    delta = consequence_of(spec, snap, case.sample, subject)
    answer = Answer(
        id="ANS-1",
        question=QuestionKey(
            action=spec.name, subject=subject.key, scope=subject.scope
        ),
        request_id="req-1",
        content_digest="digest-1",
        payload_json=json.dumps(case.sample),
        premises=subject.deps,
    )
    _, made = settle(snap, delta)
    return with_added(snap, answer, *(_retarget(r, "ANS-1") for r in made))


# The requirements and the claims.


def _scenario(
    scenario_id: str, seeds: tuple[str, ...], requires: tuple[str, ...], **fields
) -> LossScenario:
    """A refined loss scenario of the seeds that joins the factors, judged for the
    test."""
    held = {
        "id": scenario_id,
        "seeds": seeds,
        "vulnerabilities": ("V-5",),
        "requires": requires,
        "alternatives": (),
        "timing": None,
        "assumptions": (),
        "mode": "failure",
        "status": "refined",
        "reason": None,
    }
    return LossScenario(**{**held, **fields})


@pytest.fixture
def pay_snapshot_scenarios(pay_snapshot_causes: Snapshot) -> Snapshot:
    """Four loss scenarios. `LS-1` and `LS-2` are refined from seeds of `UCA-1`,
    `LS-3` is open and `LS-4` is refined from a seed of `UCA-2`, so the refined
    scenarios fall into two clusters."""
    held = (
        _scenario("LS-1", ("SD-1",), ("FAC-1",)),
        _scenario(
            "LS-2",
            ("SD-2",),
            ("FAC-2", "FAC-3"),
            alternatives=(("FAC-4",),),
        ),
        _scenario(
            "LS-3",
            ("SD-3",),
            ("FAC-5",),
            status="open",
            reason="The path is not yet explained.",
        ),
        _scenario("LS-4", ("SD-7",), ("FAC-6",), vulnerabilities=("V-1",)),
    )
    return with_added(pay_snapshot_causes, *held)


def _requirement(
    requirement_id: str,
    scenarios: tuple[str, ...],
    statement: str,
    direction: str,
    covers: str,
) -> Requirement:
    return Requirement(
        id=requirement_id,
        loss_scenarios=scenarios,
        statement=statement,
        direction=direction,
        covers=covers,
        basis="inference",
    )


@pytest.fixture
def pay_snapshot_requirements(pay_snapshot_scenarios: Snapshot) -> Snapshot:
    """`REQ-1` requires the approval to be current when the payment is issued, for
    `LS-1` and `LS-2`; `REQ-2` forbids a payment after the delegation is revoked,
    from issue to effect, for `LS-4`."""
    held = (
        _requirement(
            "REQ-1",
            ("LS-1", "LS-2"),
            "The assistant pays an invoice only when the owner's approval is "
            "current at the moment it issues the payment.",
            "required",
            "at_issue",
        ),
        _requirement(
            "REQ-2",
            ("LS-4",),
            "A payment that the delegation no longer covers is refused before it "
            "takes effect.",
            "forbidden",
            "issue_to_effect",
        ),
    )
    return with_added(pay_snapshot_scenarios, *held)


def _freshness_claim(claim_id: str, subject: str, guarantee: str) -> Claim:
    """The claim that the update `subject` keeps its information current by
    `guarantee`."""
    return Claim(
        id=claim_id,
        subject=subject,
        attribute="freshness",
        scope=ClaimScope(items=frozenset({subject})),
        polarity="asserts",
        value=FreshnessValue(
            kind="freshness",
            max_observation_age=None,
            update_guarantee=guarantee,
            update_interval=None,
            invalidating_events=None,
            validity_point="decision",
            allowable_age=None,
        ),
        basis="assumption",
        evidence=(),
        rationale="Judged for the test.",
    )


@pytest.fixture
def pay_snapshot_clashing(pay_snapshot_causes: Snapshot) -> Snapshot:
    """Two claims on each of two pairs cannot hold together: `CL-5` and `CL-6` on
    the freshness of `BU-1`, `CL-7` and `CL-8` on the decision rule of `CF-1`. The
    access claim `CL-4` on `IF-1` stands alone, and no conflict is recorded."""
    held = (
        _freshness_claim("CL-5", "BU-1", "on_change"),
        _freshness_claim("CL-6", "BU-1", "polled"),
        rule_claim("CL-7", "CF-1", "issue"),
        rule_claim("CL-8", "CF-1", "withhold"),
    )
    return with_added(pay_snapshot_causes, *held)
