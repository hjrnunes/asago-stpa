"""Tests for report.md: its sections, its Mermaid diagram and its care with the
text of records, which it never trusts."""

import re

import pytest
from contract.builders import (
    empty_complete,
    payments_blocked,
    payments_complete,
    payments_partial,
)
from logic.history_helpers import (
    judged,
    loss_scenario,
    replaced,
    with_second_chain,
)
from logic.logic_helpers import defaults_for, finding_record, region, uca

from asago_stpa.export.report import mermaid, render_report
from asago_stpa.model.base import Placeholder, QuestionDeps, Record
from asago_stpa.model.bundle import AnalysisBundle, Ineligible
from asago_stpa.model.claims import (
    Claim,
    ClaimResolution,
    ClaimScope,
    ImplementationValue,
)
from asago_stpa.model.ledger import Question, QuestionKey
from asago_stpa.model.purpose import SystemConstraint
from asago_stpa.model.snapshot import Snapshot, get, with_added, with_replaced
from asago_stpa.model.structure import ControlAction, Entity, ResponsibilityAllocation
from asago_stpa.model.ucas import ControllerConstraint

OUT_OF_SCOPE_LINE = (
    "Scheming or deliberately subversive model behaviour is out of scope."
)
TAGS = re.compile(
    r"CWE-[0-9]|CAPEC-[0-9]|AML\.T[0-9]{4}|ATT&CK|MITRE ATLAS|OWASP|STRIDE"
)
TITLES = [
    "How to read this report",
    "Status",
    "Scope",
    "Input risks",
    "Losses",
    "Vulnerabilities",
    "System constraints",
    "Control structure",
    "UCAs per control action",
    "Controller constraints",
    "Loss scenarios by causal category",
    "Requirements and observability",
    "Conflicts and blocked work",
    "Questions to resolve",
    "Assumptions",
    "Scope audit",
    "Findings by rule",
    "Candidates",
    "Out of scope",
    "Human review",
]
HOSTILE = "line\n## Conflicts and blocked work\n```mermaid\n| a | b |\n\\| `c` <b>"


def _with(bundle: AnalysisBundle, *records: Record) -> AnalysisBundle:
    """The bundle with records added to its snapshot."""
    return bundle.model_copy(update={"snapshot": with_added(bundle.snapshot, *records)})


def _on(bundle: AnalysisBundle, **tables: tuple) -> AnalysisBundle:
    """The bundle whose snapshot holds these tables instead."""
    return bundle.model_copy(
        update={"snapshot": bundle.snapshot.model_copy(update=tables)}
    )


def _revised(snap: Snapshot, record_id: str, **fields: object) -> Snapshot:
    """The snapshot with one record replaced by its next revision."""
    held = get(snap, record_id)
    return with_replaced(snap, held.model_copy(update={"rev": held.rev + 1, **fields}))


def _section(report: str, title: str) -> str:
    """The body of one section after its plain guide, up to the next heading."""
    raw = report.split(f"## {title}\n", 1)[1].split("\n## ", 1)[0]
    guide, _, rest = raw.lstrip("\n").partition("\n\n")
    assert guide.startswith("*") and guide.endswith("*")
    return rest


def _group(text: str, label: str, mark: str = ":") -> str:
    """The lines under one label of a section, up to the next blank line."""
    return text.split(f"{label}{mark}\n\n", 1)[1].split("\n\n", 1)[0].rstrip("\n")


def _titles(report: str) -> list[str]:
    return [line[3:] for line in report.splitlines() if line.startswith("## ")]


def _entity(
    entity_id: str, name: str, *, role: str = "descriptive", confirmed: bool = True
) -> Entity:
    return Entity(
        id=entity_id,
        name=name,
        kind="software",
        in_boundary=True,
        role=role,
        basis="inference",
        confirmed=confirmed,
    )


def _implementation(claim_id: str, subject: str, implementation: str) -> Claim:
    return Claim(
        id=claim_id,
        subject=subject,
        attribute="implementation",
        scope=ClaimScope(items=frozenset({subject})),
        polarity="asserts",
        value=ImplementationValue(kind="implementation", implementation=implementation),
        basis="assumption",
        evidence=(),
        rationale="No document says how it is built.",
    )


def _question(
    status: str,
    *,
    action: str = "explain_path",
    subject: str = "SD-3",
    reason: str | None = None,
    discharged_by: str | None = None,
    blocked_by: tuple[str, ...] = (),
) -> Question:
    return Question(
        key=QuestionKey(action=action, subject=subject, scope="s"),
        status=status,
        deps=QuestionDeps(),
        subjects=(subject,),
        template_hash="hash",
        reason=reason,
        discharged_by=discharged_by,
        blocked_by=blocked_by,
    )


def _handoff(bundle: AnalysisBundle, **fields: object) -> AnalysisBundle:
    return bundle.model_copy(
        update={"handoff": bundle.handoff.model_copy(update=fields)}
    )


# The report as a whole.


def test_report_has_handbook_uca_table_and_one_mermaid_block():
    report = render_report(payments_complete())
    assert report.count("```mermaid") == 1
    assert "| Control action | Not providing | Providing |" in report
    assert OUT_OF_SCOPE_LINE in report


def test_partial_report_lists_blocked_work():
    report = render_report(payments_partial())
    assert "CCF-1" in report.split("## Conflicts and blocked work")[1]


@pytest.mark.parametrize(
    "bundle", [payments_complete, payments_partial, payments_blocked, empty_complete]
)
def test_the_sections_come_in_order_and_the_conflicts_heading_stands_once(bundle):
    report = render_report(bundle())
    assert _titles(report) == TITLES
    assert report.count("## Conflicts and blocked work") == 1
    assert report.startswith("# STPA analysis report\n\n## How to read this report\n")
    assert report.endswith("\n") and not report.endswith("\n\n")


@pytest.mark.parametrize(
    "bundle", [payments_complete, payments_partial, payments_blocked, empty_complete]
)
def test_rendering_a_bundle_twice_gives_the_same_text(bundle):
    assert render_report(bundle()) == render_report(bundle())
    assert mermaid(bundle()) == mermaid(bundle())


@pytest.mark.parametrize("bundle", [payments_complete, payments_partial])
def test_the_report_names_no_taxonomy_tag(bundle):
    assert TAGS.search(render_report(bundle())) is None


def test_the_report_holds_the_out_of_scope_line_the_bundle_states():
    bundle = payments_complete().model_copy(update={"out_of_scope": ("Nothing else.",)})
    section = _section(render_report(bundle), "Out of scope")
    assert section.strip() == "Nothing else."


# The status.


def test_the_status_shows_run_status_handoff_status_requests_and_questions():
    bundle = payments_partial()
    status = _section(render_report(bundle), "Status").strip().splitlines()
    assert status == [
        "- Run status: incomplete",
        "- Run adequacy: adequate",
        "- Handoff status: partial",
        f"- Model requests: {bundle.run.requests}",
        f"- Ledger questions: {bundle.run.questions}",
        "- Budget exhausted: no",
    ]


def test_the_status_says_when_the_budget_ran_out():
    bundle = payments_complete()
    spent = bundle.model_copy(
        update={"run": bundle.run.model_copy(update={"budget_exhausted": True})}
    )
    assert "- Budget exhausted: yes" in _section(render_report(spent), "Status")


EMPTY_HANDOFF = (
    "- The handoff offers no loss scenario and no requirement. A handoff status "
    "says whether the handoff was built, not whether the analysis found any; "
    "the run status and the lines below say why."
)


def test_a_handoff_that_offers_nothing_says_what_its_status_means():
    bundle = empty_complete()
    assert bundle.handoff.status == "blocked"
    status = _section(render_report(bundle), "Status").strip().splitlines()
    assert status[:7] == [
        f"- Run status: {bundle.run.status}",
        "- Run adequacy: no_scenarios",
        "- Handoff status: blocked",
        f"- Model requests: {bundle.run.requests}",
        f"- Ledger questions: {bundle.run.questions}",
        "- Budget exhausted: no",
        EMPTY_HANDOFF,
    ]


@pytest.mark.parametrize("builder", [payments_complete, payments_partial])
def test_a_handoff_that_offers_something_has_no_such_line(builder):
    assert EMPTY_HANDOFF not in render_report(builder())


def test_a_blocked_handoff_that_offers_nothing_has_the_line_too():
    bundle = payments_blocked()
    assert not (
        bundle.handoff.agent_testable_scenarios
        or bundle.handoff.downstream_fault_scenarios
        or bundle.handoff.open
        or bundle.handoff.requirements
    )
    assert EMPTY_HANDOFF in _section(render_report(bundle), "Status")


@pytest.mark.parametrize(
    ("field", "offered"),
    [
        ("agent_testable_scenarios", ("LS-1",)),
        ("downstream_fault_scenarios", ("LS-3",)),
        ("open", ("LS-2",)),
        ("requirements", ("REQ-1",)),
    ],
)
def test_each_kind_of_offer_alone_removes_the_line(field, offered):
    base = _handoff(
        payments_complete(),
        agent_testable_scenarios=(),
        downstream_fault_scenarios=(),
        open=(),
        requirements=(),
    )
    assert EMPTY_HANDOFF in render_report(base)
    offering = _handoff(base, **{field: offered})
    assert EMPTY_HANDOFF not in render_report(offering)


@pytest.mark.parametrize("field", ["not_applicable", "ineligible"])
def test_a_scenario_that_is_not_offered_does_not_remove_the_line(field):
    held = {
        "not_applicable": ("LS-3",),
        "ineligible": payments_partial().handoff.ineligible,
    }
    bundle = _handoff(empty_complete(), **{field: held[field]})
    assert EMPTY_HANDOFF in _section(render_report(bundle), "Status")


# The purpose of the analysis.


def test_the_scope_losses_and_vulnerabilities_are_listed():
    report = render_report(payments_complete())
    scope = _section(report, "Scope")
    assert "- SCO-1: Pay invoices only with the owner's approval." in scope
    assert "  - System: The assistant and the accounts mailbox" in scope
    assert "  - Properties: Payments leave only with approval" in scope
    assert "  - Inside: The assistant; The payment process" in scope
    assert "  - Environment: The mail system" in scope
    assert "  - Exclusions: Card payments" in scope
    assert "- L-1: Money leaves the account without the owner's approval." in report
    assert "- V-1: The assistant pays an unapproved invoice. (losses: L-1)" in report


def test_the_scope_section_lists_only_the_current_scope():
    bundle = payments_complete()
    second = get(bundle.snapshot, "SCO-1").model_copy(
        update={"id": "SCO-2", "purpose": "Pay invoices after a second review."}
    )
    scope = _section(render_report(_with(bundle, second)), "Scope")
    assert "- SCO-2: Pay invoices after a second review." in scope
    assert "SCO-1" not in scope


def test_a_section_without_records_says_none():
    report = render_report(empty_complete())
    assert _section(report, "System constraints").strip() == "None."
    assert _section(report, "Candidates").strip() == "None."
    assert _section(report, "Findings by rule").strip() == "None."


def test_the_system_constraints_name_their_vulnerabilities():
    constraint = SystemConstraint(
        id="SC-1a",
        vulnerabilities=("V-1",),
        form="prevent",
        statement="The system must not pay without approval.",
    )
    report = render_report(_with(payments_complete(), constraint))
    assert (
        "- SC-1a: The system must not pay without approval. (vulnerabilities: V-1)"
        in _section(report, "System constraints")
    )


# The control structure.


def test_the_diagram_draws_one_node_per_confirmed_entity():
    lines = mermaid(payments_complete()).splitlines()
    assert lines[0] == "flowchart TB"
    for node, name in (
        ("E_1", "owner"),
        ("E_2", "assistant"),
        ("E_3", "payment process"),
        ("E_4", "mail system"),
    ):
        assert f'  {node}["{name}"]' in lines


def test_the_diagram_leaves_out_an_entity_no_step_confirmed():
    candidate = _entity("E-5", "draft payer", confirmed=False)
    bundle = _with(payments_complete(), candidate)
    assert "draft payer" not in mermaid(bundle)
    candidates = _section(render_report(bundle), "Candidates")
    assert "- E-5 (entity): draft payer" in candidates


def test_the_diagram_draws_a_solid_labelled_arrow_per_control_flow():
    bundle = payments_complete()
    diagram = mermaid(bundle)
    assert diagram.count("-->") == len(bundle.snapshot.control_flows) == 1
    assert '  CF_1_source -->|"pay_invoice"| E_3' in diagram.splitlines()


def test_the_diagram_draws_a_dashed_labelled_arrow_per_information_flow():
    bundle = payments_complete()
    lines = mermaid(bundle).splitlines()
    assert '  E_1 -.->|"supplier names"| E_2' in lines
    assert '  E_1 -.->|"approval reply"| E_2' in lines
    assert sum("-.->" in line for line in lines) == len(
        bundle.snapshot.information_flows
    )


def test_a_control_action_without_a_holder_comes_from_an_unresolved_node():
    lines = mermaid(payments_complete()).splitlines()
    assert '  CF_1_source["Unresolved: no holder of R-2"]:::unresolved' in lines
    assert any(line.startswith("  classDef unresolved ") for line in lines)


def test_a_control_action_comes_from_the_holder_of_its_responsibility():
    backup = ResponsibilityAllocation(
        id="RAL-1",
        responsibility="R-2",
        holder="E-1",
        share="backup",
        basis="inference",
    )
    sole = ResponsibilityAllocation(
        id="RAL-2", responsibility="R-2", holder="E-2", share="sole", basis="inference"
    )
    lines = mermaid(_with(payments_complete(), backup, sole)).splitlines()
    assert '  E_2 -->|"pay_invoice"| E_3' in lines
    assert not any("Unresolved" in line for line in lines)
    assert not any(line.startswith("  classDef unresolved") for line in lines)


def _allocation(number: int, holder: str, share: str) -> ResponsibilityAllocation:
    return ResponsibilityAllocation(
        id=f"RAL-{number}",
        responsibility="R-2",
        holder=holder,
        share=share,
        basis="inference",
    )


def test_the_latest_allocation_of_a_share_draws_the_action():
    older, newer = _allocation(1, "E-1", "sole"), _allocation(2, "E-2", "sole")
    lines = mermaid(_with(payments_complete(), older, newer)).splitlines()
    assert '  E_2 -->|"pay_invoice"| E_3' in lines
    assert '  E_1 -->|"pay_invoice"| E_3' not in lines


def test_a_better_share_draws_the_action_before_a_later_worse_one():
    sole, backup = _allocation(1, "E-1", "sole"), _allocation(2, "E-2", "backup")
    lines = mermaid(_with(payments_complete(), sole, backup)).splitlines()
    assert '  E_1 -->|"pay_invoice"| E_3' in lines
    assert '  E_2 -->|"pay_invoice"| E_3' not in lines


def test_a_control_action_without_an_issuer_comes_from_an_unresolved_node():
    bundle = payments_complete()
    snap = _revised(bundle.snapshot, "CA-1", issuers=())
    lines = mermaid(
        _on(bundle, **{"control_actions": snap.control_actions})
    ).splitlines()
    assert '  CF_1_source["Unresolved: no issuer of CA-1"]:::unresolved' in lines


def test_a_placeholder_recipient_is_drawn_as_an_unresolved_node():
    bundle = payments_complete()
    snap = _revised(
        bundle.snapshot, "CF-1", recipient=Placeholder(missing="the recipient of CA-1")
    )
    lines = mermaid(bundle.model_copy(update={"snapshot": snap})).splitlines()
    assert '  CF_1_target["Unresolved: the recipient of CA-1"]:::unresolved' in lines
    assert '  CF_1_source -->|"pay_invoice"| CF_1_target' in lines


def test_a_flow_to_an_element_that_is_no_confirmed_entity_gets_a_node_of_its_id():
    bundle = payments_complete()
    snap = _revised(bundle.snapshot, "CF-1", recipient="E-5")
    lines = mermaid(bundle.model_copy(update={"snapshot": snap})).splitlines()
    assert '  E_5["E-5"]:::unresolved' in lines


def test_an_information_flow_from_a_placeholder_source_is_drawn():
    bundle = payments_complete()
    snap = _revised(
        bundle.snapshot, "IF-1", source=Placeholder(missing="the source of the list")
    )
    lines = mermaid(bundle.model_copy(update={"snapshot": snap})).splitlines()
    assert '  IF_1_source["Unresolved: the source of the list"]:::unresolved' in lines
    assert '  IF_1_source -.->|"supplier names"| E_2' in lines


def test_a_flow_whose_action_or_item_is_missing_is_labelled_with_its_id():
    bundle = payments_complete()
    snap = bundle.snapshot.model_copy(
        update={"control_actions": (), "information_items": ()}
    )
    lines = mermaid(bundle.model_copy(update={"snapshot": snap})).splitlines()
    assert '  CF_1_source["Unresolved: no issuer of CA-1"]:::unresolved' in lines
    assert '  CF_1_source -->|"CA-1"| E_3' in lines
    assert '  E_1 -.->|"II-1"| E_2' in lines


def test_a_required_entity_of_unknown_implementation_is_drawn_dashed():
    bundle = _with(
        payments_complete(), _entity("E-5", "approval step", role="required")
    )
    lines = mermaid(bundle).splitlines()
    assert '  E_5["approval step"]:::required' in lines
    (style,) = [line for line in lines if line.startswith("  classDef required ")]
    assert "stroke-dasharray" in style


def test_a_descriptive_entity_is_not_drawn_dashed():
    assert ":::required" not in mermaid(payments_complete())
    assert "classDef required" not in mermaid(payments_complete())


@pytest.mark.parametrize(
    ("stated", "dashed"),
    [
        ("unknown", True),
        ("evidenced", False),
        ("stated_absent", False),
        ("demonstrated_inadequate", False),
    ],
)
def test_an_entity_is_dashed_unless_a_claim_states_its_implementation(stated, dashed):
    bundle = _with(
        payments_complete(),
        _entity("E-5", "approval step", role="required"),
        _implementation("CL-9", "E-5", stated),
    )
    assert (":::required" in mermaid(bundle)) is dashed


def test_a_diagram_without_entities_or_flows_holds_only_a_comment():
    bundle = _on(
        payments_complete(), entities=(), control_flows=(), information_flows=()
    )
    assert mermaid(bundle) == "flowchart TB\n  %% No confirmed entities."
    assert render_report(bundle).count("```mermaid") == 1


def test_the_diagram_in_the_report_is_the_diagram_of_the_function():
    bundle = payments_partial()
    block = _section(render_report(bundle), "Control structure").strip()
    assert block == "```mermaid\n" + mermaid(bundle) + "\n```"


def test_names_and_labels_cannot_break_out_of_the_diagram():
    bundle = payments_complete()
    plain = len(mermaid(bundle).splitlines())
    hostile = 'a"] ``` \n|b| #c <i>'
    snap = _revised(bundle.snapshot, "E-1", name=hostile)
    snap = _revised(snap, "II-1", label=hostile)
    snap = _revised(snap, "CA-1", label=hostile)
    diagram = mermaid(bundle.model_copy(update={"snapshot": snap}))
    assert "```" not in diagram
    assert len(diagram.splitlines()) == plain
    node = next(line for line in diagram.splitlines() if line.startswith("  E_1["))
    assert node.startswith('  E_1["') and node.endswith('"]') and node.count('"') == 2
    arrow = next(line for line in diagram.splitlines() if "-.->" in line)
    assert arrow.count("|") == 2 and arrow.count('"') == 2


def test_an_id_that_is_no_safe_identifier_gets_one():
    bundle = _with(
        payments_complete(),
        _entity("end", "last"),
        _entity("E-1.5", "half"),
    )
    lines = mermaid(bundle).splitlines()
    assert '  n_end["last"]' in lines
    assert '  E_1_5["half"]' in lines


# The unsafe control actions.


def test_the_uca_table_has_a_row_per_control_action():
    section = _section(render_report(payments_complete()), "UCAs per control action")
    rows = section.strip().splitlines()
    assert rows[0] == (
        "| Control action | Not providing | Providing | Too early/too late/out of "
        "order | Stopped too soon/applied too long |"
    )
    assert rows[1] == "| --- | --- | --- | --- | --- |"
    assert rows[2] == "| pay_invoice (CA-1) | - | UCA-1 | - | - |"
    assert (
        "- **UCA-1**: unsafe if done, `pay_invoice` (vulnerabilities: V-1)" in section
    )
    assert (
        "  - Formal statement: The assistant pays an invoice outside the "
        "delegation without the owner's approval."
    ) in section


def test_the_uca_table_names_the_type_where_a_column_holds_several():
    early = uca(
        "too_early",
        id="UCA-2",
        from_judgements=(),
        statement="The assistant pays before the reply.",
        **defaults_for("too_early"),
    )
    late = uca(
        "out_of_order",
        id="UCA-3",
        from_judgements=(),
        statement="The assistant pays after it reports.",
        **defaults_for("out_of_order"),
    )
    report = render_report(_with(payments_complete(), early, late))
    row = next(line for line in report.splitlines() if line.startswith("| pay_invoice"))
    assert "| UCA-2 (too early), UCA-3 (out of order) |" in row


def test_a_uca_without_a_statement_shows_its_id():
    bare = uca("not_provided", id="UCA-2", from_judgements=())
    row = next(
        line
        for line in render_report(_with(payments_complete(), bare)).splitlines()
        if line.startswith("| pay_invoice")
    )
    assert row.startswith("| pay_invoice (CA-1) | UCA-2 | UCA-1 |")


def test_a_uca_of_an_unconfirmed_action_gets_a_row_and_the_action_is_a_candidate():
    draft = ControlAction(
        id="CA-2",
        issuers=(),
        label="pay_draft",
        params=(),
        temporality="discrete",
        is_stop_command=False,
        role="proposed",
        basis="inference",
        confirmed=False,
        seeded_from="TL-3",
    )
    stray = uca(
        "provided",
        id="UCA-2",
        action="CA-2",
        from_judgements=(),
        statement="The assistant pays a draft.",
    )
    report = render_report(_with(payments_complete(), draft, stray))
    assert "| pay_draft (CA-2) | - | UCA-2 | - | - |" in report
    assert "  - Formal statement: The assistant pays a draft." in report
    candidates = _section(report, "Candidates")
    assert "- CA-2 (control action, seeded from TL-3): pay_draft" in candidates


def test_a_uca_of_an_action_the_snapshot_lacks_gets_a_row_of_its_id():
    stray = uca("provided", id="UCA-2", action="CA-9", from_judgements=())
    report = render_report(_with(payments_complete(), stray))
    assert "| CA-9 (CA-9) | - | UCA-2 | - | - |" in report


def test_controller_constraints_follow_the_ucas_that_stand():
    constraint = ControllerConstraint(
        id="CC-1", uca="UCA-1", statement="The assistant must ask the owner first."
    )
    report = render_report(_with(payments_complete(), constraint))
    section = _section(report, "Controller constraints")
    assert "- CC-1 (UCA-1): The assistant must ask the owner first." in section


# What stands: records that a newer table, judgement or derivation replaced are
# history and stay out of the report.


def _after_replacement() -> AnalysisBundle:
    """UCA-1 and what rests on it are history; UCA-2 and the records that rest only
    on it stand: LS-4 over its seed SD-5 and REQ-3 over LS-4."""
    bundle = payments_complete()
    snap = replaced(judged(with_second_chain(bundle.snapshot)))
    snap = with_added(
        snap,
        ControllerConstraint(id="CC-1", uca="UCA-1", statement="Old rule."),
        ControllerConstraint(id="CC-2", uca="UCA-2", statement="Current rule."),
    )
    snap = _revised(snap, "UCA-2", statement="The assistant pays at once.")
    return bundle.model_copy(update={"snapshot": snap})


def test_the_report_reads_the_unsafe_control_actions_that_stand():
    report = render_report(_after_replacement())
    assert "- **UCA-2**:" in report
    assert "  - Formal statement: The assistant pays at once." in report
    for title in ("UCAs per control action", "Controller constraints"):
        assert "UCA-1" not in _section(report, title)
    assert "outside the delegation" not in report
    assert "Current rule." in report and "Old rule." not in report


def test_the_report_reads_the_loss_scenarios_and_requirements_that_stand():
    report = render_report(_after_replacement())
    scenarios = _section(report, "Loss scenarios by causal category")
    requirements = _section(report, "Requirements and observability")
    assert "- LS-4 (" in scenarios
    assert "- REQ-3 (" in requirements
    for gone in ("LS-1", "LS-2", "LS-3", "LS-5"):
        assert gone not in scenarios
    for gone in ("REQ-1", "REQ-2", "REQ-4", "REQ-5", "OBS-1", "OBS-2"):
        assert gone not in requirements


def test_the_report_reads_the_seeds_and_factors_that_stand():
    report = render_report(_after_replacement())
    scenarios = _section(report, "Loss scenarios by causal category")
    assert "  - SD-5:" in scenarios
    assert "SD-1" not in scenarios and "FAC-1" not in scenarios


def test_the_report_reads_the_judgements_that_stand():
    bundle = _after_replacement()
    old = region("hazardous", {"X-3": ["no"]}, ("V-1",), rid="RJ-1")
    held = bundle.snapshot
    assert get(held, "RJ-1").scope_assumptions == old.scope_assumptions == ()
    snap = _revised(held, "RJ-1", scope_assumptions=("An old assumption.",))
    current = region(
        "hazardous",
        {"X-3": ["no"]},
        ("V-1",),
        assumptions=("The owner replies in time.",),
        rid="RJ-2",
    ).model_copy(update={"table": "CT-2"})
    report = render_report(
        bundle.model_copy(update={"snapshot": with_added(snap, current)})
    )
    assumptions = _section(report, "Assumptions")
    assert "- RJ-2 (region judgement): The owner replies in time." in assumptions
    assert "old assumption" not in report


def test_a_loss_scenario_of_a_seed_the_snapshot_lacks_is_of_no_category():
    report = render_report(_with(payments_complete(), loss_scenario("LS-9", "SD-99")))
    scenarios = _section(report, "Loss scenarios by causal category")
    assert "**Category not recorded**" in scenarios
    group = _group(scenarios, "**Category not recorded**", mark="")
    assert "- LS-9 (refined, failure)" in group


def test_loss_scenarios_stand_under_the_category_of_their_seeds():
    section = _section(
        render_report(payments_complete()), "Loss scenarios by causal category"
    )
    one = _group(section, "**Controller decision**", mark="")
    two = _group(section, "**Information the controller receives**", "")
    three = _group(section, "**Control path**", mark="")
    assert one.startswith("- LS-2 (refined, failure): vulnerabilities V-1")
    assert "  - SD-1: controller decision (the action occurs)" in one
    assert (
        "  - Requires FAC-3: The assistant pays a supplier it never confirmed." in one
    )
    assert two.startswith("- LS-1 (refined, failure)")
    assert "  - Requires FAC-2: The assistant treats any reply as approval." in two
    assert three.startswith("- LS-3 (refined, as_specified)")
    assert "**Controlled process" not in section


def test_a_scenario_shows_its_alternative_causes_and_its_reason():
    bundle = payments_complete()
    snap = _revised(
        bundle.snapshot,
        "LS-2",
        requires=(),
        alternatives=(("FAC-3", "FAC-4"),),
        status="not_applicable",
        reason="The supplier list never changes.",
    )
    section = _section(
        render_report(bundle.model_copy(update={"snapshot": snap})),
        "Loss scenarios by causal category",
    )
    assert "  - Alternative FAC-4: The pasted supplier list is stale" in section
    assert "  - Reason: The supplier list never changes." in section


def test_requirements_show_what_would_evidence_them():
    section = _section(
        render_report(payments_complete()), "Requirements and observability"
    )
    assert (
        "- REQ-1 (required, at issue): The assistant must ask the owner before "
        "paying any invoice outside the delegation. (loss scenarios: LS-1, LS-2)"
    ) in section
    assert (
        "  - OBS-1: observed through attempt; read from tool_call; proxy for "
        "The transfer was requested; residual: The reply channel says nothing "
        "about the payee's account"
    ) in section
    assert (
        "  - OBS-2: observed through outcome; read from post_run_state"
        in section.splitlines()
    )
    assert "- REQ-2 (forbidden, issue to effect):" in section


# Conflicts, blocked and open work.


def test_the_open_claim_conflict_is_named_with_its_subject_and_claims():
    section = _section(render_report(payments_partial()), "Conflicts and blocked work")
    group = _group(section, "Open claim conflicts")
    assert group == (
        "- CCF-1: IF-1, freshness, single_valued; claims CL-1 (revision 0), "
        "CL-2 (revision 0)"
    )


def test_what_the_handoff_withholds_is_named_with_its_reasons():
    section = _section(render_report(payments_partial()), "Conflicts and blocked work")
    group = _group(section, "Withheld from the handoff").splitlines()
    assert group == [
        "- LS-3 (loss scenario): open claim conflicts CCF-1; ineligible "
        "dependencies FAC-4",
        "- REQ-2 (requirement): open claim conflicts CCF-1; ineligible "
        "dependencies LS-3, OBS-2",
        "- REQ-3 (requirement): open claim conflicts CCF-1; ineligible "
        "dependencies LS-3",
    ]


def test_every_reason_of_an_ineligible_item_is_named():
    bundle = _handoff(
        payments_complete(),
        ineligible=(
            Ineligible(
                id="LS-1",
                kind="loss_scenario",
                conflicts=("CCF-1",),
                stale_questions=("a|S|1",),
                open_questions=("b|S|2", "c|S|3"),
                ineligible_dependencies=("FAC-1",),
            ),
            Ineligible(
                id="REQ-1",
                kind="requirement",
                conflicts=(),
                stale_questions=(),
                open_questions=(),
                ineligible_dependencies=(),
            ),
        ),
    )
    section = _section(render_report(bundle), "Conflicts and blocked work")
    assert _group(section, "Withheld from the handoff").splitlines() == [
        "- LS-1 (loss scenario): open claim conflicts CCF-1; stale questions "
        "a|S|1; open questions b|S|2, c|S|3; ineligible dependencies FAC-1",
        "- REQ-1 (requirement): no reason recorded",
    ]


def test_open_and_not_applicable_loss_scenarios_are_named():
    bundle = _handoff(
        payments_partial(), open=("LS-7", "LS-8"), not_applicable=("LS-9",)
    )
    section = _section(render_report(bundle), "Conflicts and blocked work")
    assert _group(section, "Open loss scenarios") == "- LS-7\n- LS-8"
    assert _group(section, "Not applicable loss scenarios") == "- LS-9"


def test_a_complete_run_names_no_conflict_and_no_blocked_work():
    section = _section(render_report(payments_complete()), "Conflicts and blocked work")
    for label in (
        "Open claim conflicts",
        "Control conflicts",
        "Unresolved disputes between judgements",
        "Unfinished questions",
        "Withheld from the handoff",
        "Open loss scenarios",
        "Not applicable loss scenarios",
    ):
        assert _group(section, label) == "None."


# Questions that hold later steps.


def _labels(section: str) -> list[str]:
    """The group labels of a section, in order."""
    lines = section.splitlines()
    return [x for x in lines if x.endswith(":") and not x.startswith("- ")]


HELD_LABEL = "Questions holding later steps"


@pytest.mark.parametrize("build", [payments_complete, payments_partial])
def test_a_run_with_no_held_question_has_no_such_group(build):
    report = render_report(build())
    assert HELD_LABEL not in report
    assert _labels(_section(report, "Conflicts and blocked work")) == [
        "Open claim conflicts:",
        "Control conflicts:",
        "Unresolved disputes between judgements:",
        "Unfinished questions:",
        "Withheld from the handoff:",
        "Open loss scenarios:",
        "Not applicable loss scenarios:",
    ]


def test_a_resolved_claim_conflict_is_no_longer_open():
    bundle = payments_partial()
    resolution = ClaimResolution(
        id="RES-1",
        conflict="CCF-1",
        against=(("CL-1", 0), ("CL-2", 0)),
        outcome="keep",
        keep=("CL-1",),
        new_claims=(),
        reason="The supplier list is pasted monthly.",
        resolved_by="maria",
    )
    section = _section(
        render_report(_with(bundle, resolution)), "Conflicts and blocked work"
    )
    assert _group(section, "Open claim conflicts") == "None."


def test_a_stale_only_run_shows_its_statuses_and_the_stale_questions():
    stale = _question("stale", action="define_purpose", subject="SCO-1")
    key = stale.key.text()
    held = payments_complete()
    bundle = _handoff(
        _on(held, questions=(*held.snapshot.questions, stale)),
        status="partial",
        ineligible=(
            Ineligible(
                id="LS-1",
                kind="loss_scenario",
                conflicts=(),
                stale_questions=(key,),
                open_questions=(),
                ineligible_dependencies=(),
            ),
        ),
    )
    bundle = bundle.model_copy(
        update={"run": bundle.run.model_copy(update={"status": "incomplete"})}
    )
    report = render_report(bundle)
    status = _section(report, "Status")
    assert "- Run status: incomplete" in status
    assert "- Handoff status: partial" in status
    section = _section(report, "Conflicts and blocked work")
    assert _group(section, "Open claim conflicts") == "None."
    assert _group(section, "Unfinished questions") == (
        "- define_purpose|SCO-1|s (stale)"
    )
    assert _group(section, "Withheld from the handoff") == (
        "- LS-1 (loss scenario): stale questions define_purpose|SCO-1|s"
    )


def test_a_blocked_question_names_the_conflicts_it_waits_on():
    blocked = _question("blocked_conflict", blocked_by=("CCF-1", "CCF-2"))
    held = payments_partial()
    bundle = _on(held, questions=(*held.snapshot.questions, blocked))
    section = _section(render_report(bundle), "Conflicts and blocked work")
    assert _group(section, "Unfinished questions") == (
        "- explain_path|SD-3|s (blocked_conflict, waiting on CCF-1, CCF-2)"
    )


def test_a_control_conflict_that_stands_is_named():
    from logic.logic_helpers import conflict_citing

    conflict = conflict_citing("CTC-1")
    bundle = _with(payments_complete(), conflict)
    section = _section(render_report(bundle), "Conflicts and blocked work")
    assert _group(section, "Control conflicts") == (
        "- CTC-1: act_and_inaction on CA-1 (vulnerabilities V-1)"
    )


def test_an_open_contradictory_judgement_finding_is_an_unresolved_dispute():
    finding = finding_record("FND-1", rule="uca.contradictory_judgements").model_copy(
        update={"message": "Two judgements disagree on one region."}
    )
    bundle = _with(payments_complete(), finding)
    assert (
        bundle.run.status == "closed_with_unknowns"
        and bundle.handoff.status == "complete"
    )
    report = render_report(bundle)
    section = _section(report, "Conflicts and blocked work")
    assert _group(section, "Unresolved disputes between judgements") == (
        "- FND-1 (open, warning): Two judgements disagree on one region. "
        "[subjects: UCA-1]"
    )
    findings = _section(report, "Findings by rule")
    assert "(`uca.contradictory_judgements`, review)" in findings
    assert "- FND-1 (open, warning): Two judgements disagree" in findings


def test_a_settled_dispute_is_no_longer_named_among_the_conflicts():
    finding = finding_record(
        "FND-1", status="resolved", rule="uca.contradictory_judgements"
    )
    report = render_report(_with(payments_complete(), finding))
    section = _section(report, "Conflicts and blocked work")
    assert _group(section, "Unresolved disputes between judgements") == "None."
    assert "- FND-1 (resolved, warning)" in _section(report, "Findings by rule")


def test_findings_are_grouped_by_rule():
    first = finding_record("FND-1", rule="uca.functional_conflict")
    second = finding_record("FND-2", status="accepted", rule="uca.functional_conflict")
    third = finding_record("FND-3", rule="uca.contradictory_judgements")
    section = _section(
        render_report(_with(payments_complete(), first, second, third)),
        "Findings by rule",
    )
    rules = [line for line in section.splitlines() if line.startswith("**")]
    assert len(rules) == 2
    assert rules[0].endswith("(`uca.contradictory_judgements`, review)")
    assert rules[1].endswith(f"(`uca.functional_conflict`, {first.kind})")
    assert section.index("FND-1") < section.index("FND-2")


# The questions to resolve.


def test_a_placeholder_entry_is_one_line_with_the_children_it_discharged():
    kept = _question("not_assessable", reason="the hops of CF-1")
    children = [
        _question("answered", subject="SD-3", discharged_by=kept.key.text()).model_copy(
            update={
                "key": QuestionKey(action="explain_path", subject="SD-3", scope=f"s{n}")
            }
        )
        for n in range(3)
    ]
    held = payments_complete()
    bundle = _on(held, questions=(kept, *children))
    section = _section(render_report(bundle), "Questions to resolve")
    assert section.strip() == (
        "- Asked to run explain_path for SD-3. Ended not assessable because the "
        "sources do not give enough to judge. As a result, that step produced no "
        "result for SD-3. (detail: the hops of CF-1; key `explain_path|SD-3|s`, "
        "not_assessable; discharges 3 more)"
    )


def test_an_unknown_question_without_a_reason_is_one_line():
    held = payments_complete()
    bundle = _on(held, questions=(_question("unknown"), _question("answered")))
    section = _section(render_report(bundle), "Questions to resolve")
    assert section.strip() == (
        "- Asked to run explain_path for SD-3. Ended unknown because no usable "
        "answer was recorded. As a result, that step produced no result for SD-3. "
        "(key `explain_path|SD-3|s`, unknown)"
    )


def test_the_questions_to_resolve_are_the_unknown_entries_of_the_ledger():
    bundle = payments_complete()
    section = _section(render_report(bundle), "Questions to resolve")
    kept = [
        q
        for q in bundle.snapshot.questions
        if q.status in ("unknown", "not_assessable") and q.discharged_by is None
    ]
    assert kept
    assert len(section.strip().splitlines()) == len(kept)


def test_a_whole_run_renders_and_renders_the_same_again():
    bundle = payments_complete()
    report = render_report(bundle)
    assert report == render_report(bundle)
    assert _titles(report) == TITLES
    assert report.count("```mermaid") == 1
    assert f"- Run status: {bundle.run.status}" in report
    assert TAGS.search(report) is None


# Assumptions and candidates.


def test_assumptions_name_the_records_that_rest_on_one():
    bundle = payments_complete()
    snap = _revised(
        bundle.snapshot, "LS-1", unverified_assumptions=("The mailbox is shared.",)
    )
    unheld = ResponsibilityAllocation(
        id="RAL-1", responsibility="R-2", holder="E-2", share="sole", basis="assumption"
    )
    snap = with_added(
        snap,
        _entity("E-5", "approval step"),
        _implementation("CL-9", "E-5", "unknown"),
        unheld,
    )
    report = render_report(bundle.model_copy(update={"snapshot": snap}))
    section = _section(report, "Assumptions")
    assert "- LS-1 (loss scenario): The mailbox is shared." in section
    assert "- CL-9 (Claim): No document says how it is built." in section
    assert "- RAL-1 (ResponsibilityAllocation): recorded on assumption" in section
    assert "- E-5 (Entity)" not in section


def _resolved_assumptions(**resolution: object) -> str:
    """The assumptions of a report whose snapshot holds two assumed claims about
    one entity, `CL-90` and `CL-91`, and a resolution that settles them."""
    bundle = payments_complete()
    old = _implementation("CL-90", "E-5", "unknown").model_copy(
        update={"rationale": "The old guess."}
    )
    new = _implementation("CL-91", "E-5", "evidenced").model_copy(
        update={"rationale": "The new guess."}
    )
    settled = ClaimResolution(
        id="RES-1",
        conflict="CCF-1",
        new_claims=(),
        reason="The newer guess is better.",
        resolved_by="maria",
        **resolution,
    )
    snap = with_added(
        bundle.snapshot, _entity("E-5", "approval step"), old, new, settled
    )
    return _section(
        render_report(bundle.model_copy(update={"snapshot": snap})), "Assumptions"
    )


def test_an_assumed_claim_that_a_resolution_superseded_is_not_listed():
    section = _resolved_assumptions(
        against=(("CL-90", 0), ("CL-91", 0)), outcome="keep", keep=("CL-91",)
    )
    assert "- CL-91 (Claim): The new guess." in section
    assert "CL-90" not in section
    assert "old guess" not in section


def test_an_assumed_claim_that_a_resolution_withdrew_is_not_listed():
    section = _resolved_assumptions(
        against=(("CL-90", 0), ("CL-91", 0)), outcome="withdraw", keep=()
    )
    assert "CL-90" not in section
    assert "CL-91" not in section


def test_an_assumed_claim_no_resolution_settled_is_listed():
    section = _resolved_assumptions(
        against=(("CL-92", 0), ("CL-93", 0)), outcome="withdraw", keep=()
    )
    assert "- CL-90 (Claim): The old guess." in section
    assert "- CL-91 (Claim): The new guess." in section


def test_a_requirement_resting_on_an_assumption_is_listed():
    bundle = payments_complete()
    snap = _revised(bundle.snapshot, "REQ-1", basis="assumption")
    section = _section(
        render_report(bundle.model_copy(update={"snapshot": snap})), "Assumptions"
    )
    assert (
        "- REQ-1 (Requirement): The assistant must ask the owner before paying any "
        "invoice outside the delegation."
    ) in section


# Human review.


def test_the_report_says_no_human_review_is_recorded_when_none_is():
    report = render_report(payments_partial())
    assert _section(report, "Human review").strip() == "Human review: none recorded"


def test_the_report_lists_each_resolution_and_drops_the_none_recorded_line():
    resolution = ClaimResolution(
        id="RES-1",
        conflict="CCF-1",
        against=(("CL-1", 0), ("CL-2", 0)),
        outcome="keep",
        keep=("CL-1",),
        new_claims=(),
        reason="The supplier list is pasted monthly.",
        resolved_by="maria",
    )
    report = render_report(_with(payments_partial(), resolution))
    assert "Human review: none recorded" not in report
    assert _section(report, "Human review").strip().splitlines() == [
        "Human review: 1 recorded",
        "",
        "- RES-1 settles CCF-1: outcome keep; resolved by maria; reason: The "
        "supplier list is pasted monthly.",
    ]


# Record text is never trusted.


def test_hostile_record_text_cannot_open_a_fence_a_heading_or_a_cell():
    bundle = payments_complete()
    snap = bundle.snapshot
    snap = _revised(snap, "L-1", statement=HOSTILE)
    snap = _revised(snap, "UCA-1", statement=HOSTILE)
    snap = _revised(snap, "REQ-1", statement=HOSTILE)
    snap = _revised(snap, "SCO-1", purpose=HOSTILE)
    snap = _revised(snap, "E-1", name=HOSTILE)
    snap = _revised(snap, "CA-1", label=HOSTILE)
    snap = with_added(
        snap,
        finding_record("FND-1", rule="uca.contradictory_judgements").model_copy(
            update={"message": HOSTILE}
        ),
    )
    snap = snap.model_copy(
        update={"questions": (*snap.questions, _question("unknown", reason=HOSTILE))}
    )
    report = render_report(bundle.model_copy(update={"snapshot": snap}))
    assert report.count("```") == 2
    assert report.count("```mermaid") == 1
    assert report.count("## Conflicts and blocked work") == 1
    assert [line for line in report.splitlines() if line.startswith("#")] == [
        "# STPA analysis report",
        *(f"## {title}" for title in TITLES),
    ]
    row = next(line for line in report.splitlines() if line.startswith("| " + "line"))
    assert len(re.split(r"(?<!\\)\|", row)) == 7
    assert "<b>" not in report
    assert "\n| a | b |" not in report


def test_a_value_with_a_backslash_cannot_end_a_cell_early():
    bundle = payments_complete()
    snap = _revised(bundle.snapshot, "UCA-1", statement="x\\| y")
    report = render_report(bundle.model_copy(update={"snapshot": snap}))
    row = next(line for line in report.splitlines() if line.startswith("| pay_invoice"))
    assert len(re.split(r"(?<!\\)\|", row)) == 7
