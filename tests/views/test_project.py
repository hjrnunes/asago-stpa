"""The fixed minimal views: one per request family, projected from the snapshot.

A view holds aliases, never canonical input ids. An extension adds exactly one
field group. The fixtures `pay_snap_structure` and `pay_snap_requirements` hold two
controllers whose actions share variables, a bound tool and the chain from a
control action to its requirements.
"""

import json
import re

import pytest
from pydantic import BaseModel
from views.view_helpers import reaching

from asago_stpa.aliasing import AliasTable, build_alias_table
from asago_stpa.contract import namespace_pools
from asago_stpa.method.common import documents
from asago_stpa.method.families import FAMILIES
from asago_stpa.method.registry import ACTION_SPECS, by_name
from asago_stpa.model.base import Placeholder, reference_fields, references
from asago_stpa.model.claims import BindingValue, ClaimResolution
from asago_stpa.model.ledger import QuestionKey
from asago_stpa.model.scenarios import ScenarioSeed
from asago_stpa.model.snapshot import Snapshot, get, with_added, with_replaced
from asago_stpa.views.project import EXTENSIONS, VIEWS, project, view_ids

# The extensions each family offers, written out once more as the table to hold.
OFFERED = {
    "define_purpose": {"supporting_sources"},
    "identify_vulnerabilities": {"risk_cards"},
    "identify_variables": set(),
    "read_sources": set(),
    "assign_responsibilities": {"spans"},
    "identify_beliefs_and_updates": {"spans", "tool_schema"},
    "profile_controllers": {"spans"},
    "assess_loop_conditions": {"spans"},
    "assess_coordination": {"other_controllers", "spans"},
    "review_control_structure": set(),
    "judge_control_actions": {"loss_statements", "tool_schema", "spans"},
    "assess_context_knowledge": {"spans"},
    "explain_uncited_vulnerabilities": set(),
    "explain_controller_causes": {"spans"},
    "explain_information_causes": {"spans"},
    "explain_path_and_process_causes": {"spans", "tool_schema"},
    "assemble_scenarios": {"spans"},
    "derive_requirements": {"spans", "tool_schema"},
}

# One question per family, on `pay_snap_requirements`, and the field groups the
# view of that question must fill. A group that stays empty would make a test of
# it pass without reading anything.
PROBES = {
    "define_purpose": (
        ("identify_stakeholder_values", "ST-1"),
        ("subject", "scope", "stakeholders", "values", "spans", "risk_cards"),
    ),
    "identify_vulnerabilities": (
        ("identify_vulnerabilities", "L-1"),
        ("subject", "scope", "losses", "vulnerabilities"),
    ),
    "identify_variables": (
        ("identify_vulnerability_variables", "V-1"),
        ("subject", "vulnerability", "constraints", "variables"),
    ),
    "read_sources": (
        ("classify_source_spans", "SP-2"),
        ("span", "document_kind", "scope"),
    ),
    "assign_responsibilities": (
        ("assign_responsibilities", "SC-1"),
        (
            "subject",
            "constraints",
            "functions",
            "entities",
            "responsibilities",
            "tool_seeds",
        ),
    ),
    "identify_beliefs_and_updates": (
        ("identify_beliefs", "R-2"),
        (
            "subject",
            "responsibilities",
            "holder",
            "actions",
            "beliefs",
            "variables",
            "tools",
        ),
    ),
    "profile_controllers": (
        ("profile_controllers", "E-2"),
        ("controller", "responsibilities", "actions", "beliefs", "flows"),
    ),
    "assess_loop_conditions": (
        ("assess_loop_conditions", "X-1"),
        ("subject", "vulnerabilities", "variables", "actions", "flows"),
    ),
    "assess_coordination": (
        ("assess_coordination", "E-2"),
        ("subjects", "records"),
    ),
    "review_control_structure": (
        ("review_control_structure", "control_structure"),
        ("structure",),
    ),
    "judge_control_actions": (
        ("judge_providing", "CA-1"),
        (
            "action",
            "responsibilities",
            "constraints",
            "tool",
            "candidate_variables",
            "selected_variables",
            "vulnerabilities",
            "functions",
            "issuer_actions",
            "other_controller_actions",
        ),
    ),
    "assess_context_knowledge": (
        ("assess_context_knowledge", "UCA-1+X-1"),
        ("uca", "variable", "beliefs", "updates", "flows", "claims"),
    ),
    "explain_uncited_vulnerabilities": (
        ("explain_uncited_vulnerabilities", "V-5"),
        ("vulnerability", "ucas", "actions"),
    ),
    "explain_controller_causes": (
        ("explain_controller_decision", "SD-1"),
        ("seed", "uca", "action", "beliefs", "decision_rules", "inputs"),
    ),
    "explain_information_causes": (
        ("explain_misleading_information", "SD-2"),
        ("seed", "uca", "flows", "ends", "claims"),
    ),
    "explain_path_and_process_causes": (
        ("explain_control_path", "SD-3"),
        ("uca", "seeds", "path", "process", "effects"),
    ),
    "assemble_scenarios": (
        ("assemble_scenarios", "UCA-1"),
        ("uca", "vulnerabilities", "seeds", "factors"),
    ),
    "derive_requirements": (
        ("derive_requirements_for_ucas", "UCA-1"),
        (
            "ucas",
            "scenarios",
            "factors",
            "constraints",
            "effects",
            "bindings",
            "freshness",
            "tool_outputs",
            "feedback",
        ),
    ),
}

JUDGEMENT = [spec.name for spec in ACTION_SPECS if spec.kind == "judgement"]
OFFER_PAIRS = [(family, ext) for family, exts in EXTENSIONS for ext in exts]
ID_SHAPE = re.compile(r"\b(SP|TL|TA)-[0-9]+\b")


def probe(family: str) -> QuestionKey:
    action, subject = PROBES[family][0]
    return QuestionKey(action=action, subject=subject)


def namespace_of(view: BaseModel) -> dict[str, str]:
    return {f.path: f.namespace for f in reference_fields(type(view))}


def leaves(value):
    """Every string a dumped view holds."""
    if isinstance(value, dict):
        for item in value.values():
            yield from leaves(item)
    elif isinstance(value, list):
        for item in value:
            yield from leaves(item)
    elif isinstance(value, str):
        yield value


def input_ids(snap: Snapshot) -> set[str]:
    """The canonical ids of the inputs: risks, spans, tools, arguments, documents."""
    return (
        {card.risk_id for card in snap.input.risks}
        | {span.id for span in snap.spans}
        | {element.id for element in snap.tool_elements}
        | {document.id for document in documents(snap)}
    )


def table_for(snap: Snapshot, family: str, key: QuestionKey, ext=frozenset()):
    return build_alias_table(snap, view_ids(snap, family, key, ext))


def refs_resolved(view: BaseModel, table: AliasTable) -> dict[str, set[str]]:
    """The ids that the aliases of `view` stand for, by namespace."""
    where = namespace_of(view)
    found: dict[str, set[str]] = {}
    for path, alias in references(view):
        found.setdefault(where[path], set()).add(table.resolve(alias, where[path]))
    return found


# The main behaviours.


def test_judge_view_holds_coordination_neighbourhood(pay_snap_structure, pay_aliases):
    v = project(
        pay_snap_structure,
        "judge_control_actions",
        QuestionKey(action="judge_providing", subject="CA-1"),
        pay_aliases,
    )
    assert v.other_controller_actions and v.candidate_variables
    assert v.tool_schema is None


def test_extension_adds_only_its_field(pay_snap_structure, pay_aliases):
    key = QuestionKey(action="judge_providing", subject="CA-1")
    base = project(pay_snap_structure, "judge_control_actions", key, pay_aliases)
    wide = project(
        pay_snap_structure,
        "judge_control_actions",
        key,
        pay_aliases,
        frozenset({"tool_schema"}),
    )
    assert wide.tool_schema is not None
    assert wide.model_copy(update={"tool_schema": None}) == base


def test_every_family_has_a_view_and_extensions():
    assert [f for f, _ in VIEWS] == [f.name for f in FAMILIES]
    assert dict(EXTENSIONS)["judge_control_actions"] == (
        "loss_statements",
        "tool_schema",
        "spans",
    )


def test_observability_view_holds_the_requirement(pay_snap_requirements, pay_aliases):
    v = project(
        pay_snap_requirements,
        "derive_requirements",
        QuestionKey(action="assess_requirement_observability", subject="REQ-2"),
        pay_aliases,
    )
    assert v.requirement.statement and v.requirement.covers == "issue_to_effect"


def test_view_ids_cover_every_namespace(pay_snap_tools):
    refs = view_ids(
        pay_snap_tools,
        "identify_beliefs_and_updates",
        QuestionKey(action="trace_control_paths", subject="CA-1"),
        frozenset({"spans", "tool_schema"}),
    )
    assert refs.spans and refs.tools and refs.tool_args and refs.elements
    table = build_alias_table(pay_snap_tools, refs)
    for e in table.entries:
        assert table.resolve(e.alias, e.namespace) == e.target


def test_the_view_on_the_tools_snapshot_holds_no_input_id(pay_snap_tools):
    risks = {card.risk_id for card in pay_snap_tools.input.risks}
    assert risks, "a snapshot without an input risk proves nothing about risk ids"
    key = QuestionKey(action="trace_control_paths", subject="CA-1")
    exts = frozenset({"spans", "tool_schema"})
    table = table_for(pay_snap_tools, "identify_beliefs_and_updates", key, exts)
    view = project(pay_snap_tools, "identify_beliefs_and_updates", key, table, exts)
    assert view.spans and view.tool_schema
    assert {s.span for s in view.spans} <= set(table.enum("span"))
    dumped = view.model_dump_json()
    for risk in risks:
        assert risk not in dumped
    assert not set(leaves(json.loads(dumped))) & input_ids(pay_snap_tools)
    assert not ID_SHAPE.search(dumped)


def test_view_ids_of_a_snapshot_without_spans_have_the_other_namespaces(pay_snap_tools):
    assert pay_snap_tools.spans, "the variant below must drop something"
    spanless = pay_snap_tools.model_copy(update={"spans": ()})
    refs = view_ids(
        spanless,
        "identify_beliefs_and_updates",
        QuestionKey(action="trace_control_paths", subject="CA-1"),
        frozenset({"spans", "tool_schema"}),
    )
    assert refs.elements and refs.tools and refs.tool_args
    assert not refs.spans


# The tables.


def test_every_family_view_is_a_frozen_model_named_after_its_family():
    for family, view in VIEWS:
        camel = "".join(word.title() for word in family.split("_"))
        assert view.__name__ == f"{camel}View"
        assert issubclass(view, BaseModel)
        assert view.model_config["frozen"] is True


def test_the_extensions_follow_the_families_in_order():
    assert [family for family, _ in EXTENSIONS] == [f.name for f in FAMILIES]


@pytest.mark.parametrize("family", list(OFFERED))
def test_each_family_offers_the_listed_extensions(family):
    assert set(dict(EXTENSIONS)[family]) == OFFERED[family]
    assert len(dict(EXTENSIONS)[family]) == len(OFFERED[family])


@pytest.mark.parametrize("family", list(OFFERED))
def test_the_optional_fields_of_a_view_are_its_extensions(family):
    view = dict(VIEWS)[family]
    optional = {
        name for name, info in view.model_fields.items() if info.default is None
    }
    assert optional == OFFERED[family]


def test_every_family_has_a_probe_and_a_listed_row():
    assert list(PROBES) == [f.name for f in FAMILIES] == list(OFFERED)


# Projection.


@pytest.mark.parametrize("family", list(PROBES))
def test_a_probe_fills_the_primary_fields_of_its_view(
    family, pay_snap_requirements, pay_aliases
):
    snap = reaching(pay_snap_requirements)
    view = project(snap, family, probe(family), pay_aliases)
    assert isinstance(view, dict(VIEWS)[family])
    for name in PROBES[family][1]:
        assert getattr(view, name), f"{family}.{name} is empty"


@pytest.mark.parametrize("family", list(PROBES))
def test_a_view_validates_and_round_trips(family, pay_snap_requirements, pay_aliases):
    view = project(pay_snap_requirements, family, probe(family), pay_aliases)
    again = type(view).model_validate_json(view.model_dump_json())
    assert again == view


@pytest.mark.parametrize("family", list(PROBES))
def test_projection_is_deterministic(family, pay_snap_requirements, pay_aliases):
    first = project(pay_snap_requirements, family, probe(family), pay_aliases)
    second = project(pay_snap_requirements, family, probe(family), pay_aliases)
    assert first.model_dump_json() == second.model_dump_json()


@pytest.mark.parametrize(("family", "ext"), OFFER_PAIRS)
def test_an_extension_adds_exactly_its_field_group(
    family, ext, pay_snap_requirements, pay_aliases
):
    snap, key = pay_snap_requirements, probe(family)
    base = project(snap, family, key, pay_aliases)
    wide = project(snap, family, key, pay_aliases, frozenset({ext}))
    assert getattr(base, ext) is None
    assert getattr(wide, ext)
    assert wide.model_copy(update={ext: None}) == base


@pytest.mark.parametrize("family", [f for f, exts in EXTENSIONS if exts])
def test_all_extensions_together_add_only_their_groups(
    family, pay_snap_requirements, pay_aliases
):
    snap, key = pay_snap_requirements, probe(family)
    exts = frozenset(dict(EXTENSIONS)[family])
    base = project(snap, family, key, pay_aliases)
    wide = project(snap, family, key, pay_aliases, exts)
    assert wide.model_copy(update={e: None for e in exts}) == base


def test_an_extension_the_family_does_not_offer_is_refused(
    pay_snap_requirements, pay_aliases
):
    with pytest.raises(ValueError) as error:
        project(
            pay_snap_requirements,
            "define_purpose",
            probe("define_purpose"),
            pay_aliases,
            frozenset({"tool_schema"}),
        )
    assert str(error.value) == "define_purpose offers no extension tool_schema"


def test_a_family_that_does_not_exist_is_refused(pay_snap_requirements, pay_aliases):
    key = QuestionKey(action="define_scope", subject="doc-use-case")
    with pytest.raises(ValueError) as error:
        project(pay_snap_requirements, "fam-alpha", key, pay_aliases)
    assert str(error.value) == "fam-alpha is not a request family"
    with pytest.raises(ValueError):
        view_ids(pay_snap_requirements, "fam-alpha", key)


@pytest.mark.parametrize("name", JUDGEMENT)
def test_every_judgement_action_projects_the_view_of_its_family(
    name, pay_snap_requirements
):
    spec = next(s for s in ACTION_SPECS if s.name == name)
    snap = pay_snap_requirements
    subjects = spec.enumerate(snap)
    assert subjects, f"{name} has no subject on the fixture"
    offered = frozenset(dict(EXTENSIONS)[spec.family])
    for subject in subjects:
        key = QuestionKey(action=name, subject=subject.key, scope=subject.scope)
        for ext in (frozenset(), offered):
            refs = view_ids(snap, spec.family, key, ext)
            table = build_alias_table(snap, refs)
            view = project(snap, spec.family, key, table, ext)
            assert isinstance(view, dict(VIEWS)[spec.family])
            resolved = refs_resolved(view, table)
            assert resolved.get("element", set()) == set(refs.elements)
            assert resolved.get("risk", set()) == set(refs.risks)
            assert resolved.get("span", set()) == set(refs.spans)
            assert resolved.get("tool_arg", set()) == set(refs.tool_args)
            assert resolved.get("tool", set()) <= set(refs.tools)


def test_every_judgement_action_has_a_subject_on_the_fixture(pay_snap_requirements):
    empty = [
        s.name
        for s in ACTION_SPECS
        if s.kind == "judgement" and not s.enumerate(pay_snap_requirements)
    ]
    assert empty == []


@pytest.mark.parametrize("family", list(PROBES))
def test_a_subject_the_snapshot_lacks_gives_a_view_that_validates(
    family, pay_snap_requirements, pay_aliases
):
    action, _ = PROBES[family][0]
    key = QuestionKey(action=action, subject="ZZ-99+ZZ-98")
    view = project(pay_snap_requirements, family, key, pay_aliases)
    assert isinstance(view, dict(VIEWS)[family])
    refs = view_ids(pay_snap_requirements, family, key)
    assert refs.elements <= namespace_pools(pay_snap_requirements)["element"]


# Aliases.


@pytest.mark.parametrize("family", list(PROBES))
def test_no_view_holds_a_canonical_input_id(family, pay_snap_requirements, pay_aliases):
    snap = pay_snap_requirements
    exts = frozenset(dict(EXTENSIONS)[family])
    view = project(snap, family, probe(family), pay_aliases, exts)
    dumped = json.loads(view.model_dump_json())
    assert not set(leaves(dumped)) & input_ids(snap)
    assert not ID_SHAPE.search(view.model_dump_json())


@pytest.mark.parametrize("name", JUDGEMENT)
def test_no_judgement_view_holds_a_canonical_input_id(name, pay_snap_requirements):
    spec = next(s for s in ACTION_SPECS if s.name == name)
    snap = pay_snap_requirements
    offered = frozenset(dict(EXTENSIONS)[spec.family])
    for subject in spec.enumerate(snap):
        key = QuestionKey(action=name, subject=subject.key, scope=subject.scope)
        table = table_for(snap, spec.family, key, offered)
        view = project(snap, spec.family, key, table, offered)
        assert not set(leaves(json.loads(view.model_dump_json()))) & input_ids(snap)
        assert not ID_SHAPE.search(view.model_dump_json())


def test_the_purpose_view_names_risks_and_spans_by_alias(
    pay_snap_requirements, pay_aliases
):
    key = QuestionKey(action="relate_risks_to_losses", subject="R1")
    base = project(pay_snap_requirements, "define_purpose", key, pay_aliases)
    wide = project(
        pay_snap_requirements,
        "define_purpose",
        key,
        pay_aliases,
        frozenset({"supporting_sources"}),
    )
    names = {card.risk: card.name for card in base.risk_cards}
    assert names == {"R1": "Misleading completion", "R2": "Unapproved payment"}
    assert pay_aliases.resolve("R2", "risk") == "credo-risk-026"
    assert [s.span for s in base.spans] == ["S1", "S2", "S3", "S4", "S5"]
    assert [s.span for s in wide.supporting_sources] == ["S6"]
    assert base.subject is None


def test_a_loss_names_its_risk_by_alias(pay_snap_requirements, pay_aliases):
    view = project(
        pay_snap_requirements,
        "identify_vulnerabilities",
        probe("identify_vulnerabilities"),
        pay_aliases,
    )
    (loss,) = view.losses
    assert loss.ref == "L-1"
    assert loss.risks == ("R2",)
    assert "R1" not in loss.links


def test_a_dangling_risk_of_a_loss_is_left_out(pay_snap_aliased, pay_aliases):
    """`L-1` of the aliased snapshot names a risk that no card holds."""
    view = project(
        pay_snap_aliased,
        "identify_vulnerabilities",
        probe("identify_vulnerabilities"),
        pay_aliases,
    )
    assert view.losses[0].risks == ()


def test_the_judge_view_names_the_tool_and_its_argument_by_alias(
    pay_snap_structure, pay_aliases
):
    key = QuestionKey(action="judge_providing", subject="CA-1")
    wide = project(
        pay_snap_structure,
        "judge_control_actions",
        key,
        pay_aliases,
        frozenset({"tool_schema"}),
    )
    assert wide.tool.tool == "T3"
    assert wide.action.tool == "T3"
    assert wide.action.params[0].name == "payee"
    assert wide.action.params[0].arg == "T3.a1"
    (schema,) = wide.tool_schema
    assert schema.tool == "T3"
    assert [a.arg for a in schema.args] == ["T3.a1", "T3.a2", "T3.a3", "T3.a4"]
    assert [a.name for a in schema.args] == ["payee", "amount", "currency", "urgent"]
    assert schema.output_schema is not None


def test_an_id_the_table_lacks_is_an_error(pay_snap_requirements):
    key = probe("define_purpose")
    with pytest.raises(ValueError) as error:
        project(pay_snap_requirements, "define_purpose", key, AliasTable(entries=()))
    assert str(error.value) == "span SP-1 has no alias in this request"


def test_elements_need_no_entry_in_the_table(pay_snap_requirements, pay_aliases):
    key = probe("review_control_structure")
    spans = AliasTable(
        entries=tuple(e for e in pay_aliases.entries if e.namespace == "span")
    )
    view = project(pay_snap_requirements, "review_control_structure", key, spans)
    assert any(item.ref == "CA-1" for item in view.structure)


# view_ids.


@pytest.mark.parametrize("family", list(PROBES))
def test_view_ids_hold_only_ids_the_snapshot_holds(family, pay_snap_requirements):
    snap = pay_snap_requirements
    exts = frozenset(dict(EXTENSIONS)[family])
    refs = view_ids(snap, family, probe(family), exts)
    pools = namespace_pools(snap)
    assert set(refs.elements) <= pools["element"]
    assert set(refs.risks) <= pools["risk"]
    assert set(refs.spans) <= pools["span"]
    assert set(refs.tools) <= pools["tool"]
    assert set(refs.tool_args) <= pools["tool_arg"]


@pytest.mark.parametrize("family", list(PROBES))
def test_the_aliased_view_resolves_to_the_view_ids(family, pay_snap_requirements):
    snap = pay_snap_requirements
    exts = frozenset(dict(EXTENSIONS)[family])
    key = probe(family)
    refs = view_ids(snap, family, key, exts)
    table = build_alias_table(snap, refs)
    view = project(snap, family, key, table, exts)
    resolved = refs_resolved(view, table)
    assert resolved.get("element", set()) == set(refs.elements)
    assert resolved.get("risk", set()) == set(refs.risks)
    assert resolved.get("span", set()) == set(refs.spans)
    assert resolved.get("tool_arg", set()) == set(refs.tool_args)
    assert resolved.get("tool", set()) <= set(refs.tools)


def test_view_ids_follow_the_extensions(pay_snap_requirements):
    snap = pay_snap_requirements
    key = probe("identify_beliefs_and_updates")
    base = view_ids(snap, "identify_beliefs_and_updates", key)
    wide = view_ids(
        snap, "identify_beliefs_and_updates", key, frozenset({"spans", "tool_schema"})
    )
    assert not base.spans and not base.tool_args
    assert wide.spans and wide.tool_args
    assert set(base.elements) == set(wide.elements)


def _about_the_system_level_variable(snap: Snapshot) -> Snapshot:
    """`snap` where the vulnerability that `R-2` answers to is also about `X-5`,
    the variable no entity holds."""
    first, *rest = snap.vulnerabilities
    return snap.model_copy(
        update={
            "vulnerabilities": (
                first.model_copy(update={"about": (*first.about, "X-5")}),
                *rest,
            )
        }
    )


def test_view_ids_never_name_the_system_level_subject(pay_snap_requirements):
    refs = view_ids(
        _about_the_system_level_variable(pay_snap_requirements),
        "identify_beliefs_and_updates",
        probe("identify_beliefs_and_updates"),
    )
    assert "X-5" in refs.elements
    assert "system" not in refs.elements


def test_a_shown_argument_brings_its_tool(pay_snap_requirements):
    """`CA-1` has the parameter `TA-3`; its tool `TL-3` must stand in the table."""
    snap = pay_snap_requirements
    key = probe("judge_control_actions")
    refs = view_ids(snap, "judge_control_actions", key)
    assert "TA-3" in refs.tool_args
    assert "TL-3" in refs.tools
    build_alias_table(snap, refs)


def test_an_argument_without_a_binding_claim_still_brings_its_tool(
    pay_snap_requirements,
):
    """With the binding claim withdrawn the action shows the argument alone."""
    snap = withdrawn(pay_snap_requirements, "CL-5")
    refs = view_ids(snap, "judge_control_actions", probe("judge_control_actions"))
    assert "TA-3" in refs.tool_args
    assert "TL-3" in refs.tools


# What each view holds.


def withdrawn(snap: Snapshot, claim_id: str) -> Snapshot:
    """`snap` where a resolution has withdrawn the claim."""
    resolution = ClaimResolution(
        id="RES-1",
        conflict="CCF-1",
        against=((claim_id, get(snap, claim_id).rev),),
        outcome="withdraw",
        keep=(),
        new_claims=(),
        reason="Withdrawn for the test.",
        resolved_by="reviewer",
    )
    return with_added(snap, resolution)


def test_the_judge_view_lists_the_neighbourhood_of_the_action(
    pay_snap_structure, pay_aliases
):
    key = QuestionKey(action="judge_providing", subject="CA-1")
    v = project(pay_snap_structure, "judge_control_actions", key, pay_aliases)
    assert (v.action.ref, v.action.label, v.action.issuers) == (
        "CA-1",
        "pay_invoice",
        ("R-2",),
    )
    assert v.action.controller == "E-2"
    assert v.responsibilities[0].ref == "R-2"
    assert [c.ref for c in v.constraints] == ["RC-1"]
    assert v.tool.name == "pay_invoice"
    assert [c.ref for c in v.candidate_variables] == ["X-1", "X-2", "X-4"]
    domains = {c.ref: c.domain for c in v.candidate_variables}
    assert domains["X-1"] == ("delegated", "revoked", "unknown")
    assert [c.ref for c in v.selected_variables] == ["X-1", "X-2", "X-4"]
    assert [x.ref for x in v.vulnerabilities] == ["V-1", "V-5"]
    assert [f.ref for f in v.functions] == ["F-1"]
    assert [a.ref for a in v.issuer_actions] == ["CA-3"]
    assert [a.ref for a in v.other_controller_actions] == ["CA-2"]
    assert v.other_controller_actions[0].controller == "E-1"
    assert v.function is None
    assert v.loss_statements is None


def test_the_judge_view_omits_what_the_judgement_does_not_need(
    pay_snap_structure, pay_aliases
):
    key = QuestionKey(action="judge_providing", subject="CA-1")
    v = project(pay_snap_structure, "judge_control_actions", key, pay_aliases)
    omitted = {"risk_cards", "stakeholders", "entities", "scope"}
    assert not omitted & set(type(v).model_fields)
    assert v.responsibilities[0].links == ("SC-1", "F-1")
    assert "E-3" not in v.model_dump(mode="json")["responsibilities"][0]["links"]


def test_the_judge_view_of_a_function_question_holds_the_function(
    pay_snap_structure, pay_aliases
):
    key = QuestionKey(action="judge_function_need", subject="CA-1+F-1")
    v = project(pay_snap_structure, "judge_control_actions", key, pay_aliases)
    assert v.function.ref == "F-1"
    assert v.function.text == "Pay the invoices the owner approved."


def test_the_judge_extensions_add_loss_wording_and_the_bound_schema(
    pay_snap_structure, pay_aliases
):
    key = QuestionKey(action="judge_providing", subject="CA-1")
    v = project(
        pay_snap_structure,
        "judge_control_actions",
        key,
        pay_aliases,
        frozenset({"loss_statements", "tool_schema"}),
    )
    assert [i.ref for i in v.loss_statements] == ["L-1"]
    assert (
        v.loss_statements[0].text
        == "Money leaves the account without the owner's approval."
    )
    assert [s.name for s in v.tool_schema] == ["pay_invoice"]
    assert json.loads(v.tool_schema[0].input_schema)["type"] == "object"
    assert json.loads(v.tool_schema[0].annotations) == {"destructiveHint": True}


def test_a_seeded_action_names_its_tool(pay_snap_structure, pay_aliases):
    view = project(
        pay_snap_structure,
        "judge_control_actions",
        QuestionKey(action="judge_providing", subject="CA-2"),
        pay_aliases,
    )
    assert view.action.tool == "T2"
    assert view.tool.name == "send_email"
    assert [a.ref for a in view.other_controller_actions] == ["CA-1"]


def test_a_withdrawn_binding_leaves_the_seed(pay_snap_structure, pay_aliases):
    """With no active binding claim an action keeps the tool it was seeded from;
    `CA-1` was seeded from none, so it has no tool."""
    snap = withdrawn(pay_snap_structure, "CL-5")
    key = QuestionKey(action="judge_providing", subject="CA-1")
    view = project(snap, "judge_control_actions", key, pay_aliases)
    assert view.tool is None
    assert view.action.tool is None


def test_a_binding_to_no_tool_beats_the_seed(pay_snap_requirements, pay_aliases):
    snap = pay_snap_requirements
    claim, action = get(snap, "CL-5"), get(snap, "CA-1")
    none = claim.model_copy(
        update={
            "rev": claim.rev + 1,
            "value": BindingValue(kind="binding", tool_operation="none_bound"),
        }
    )
    seeded = action.model_copy(update={"rev": action.rev + 1, "seeded_from": "TL-1"})
    snap = with_replaced(snap, none, seeded)
    key = QuestionKey(action="assess_requirement_observability", subject="REQ-2")
    view = project(snap, "derive_requirements", key, pay_aliases)
    assert [b.bound for b in view.bindings] == ["none_bound"]
    assert view.tool_outputs == ()
    judged = project(
        snap,
        "judge_control_actions",
        QuestionKey(action="judge_providing", subject="CA-1"),
        pay_aliases,
    )
    assert judged.tool is None


def test_the_binding_line_names_the_tool_by_alias(pay_snap_requirements, pay_aliases):
    key = QuestionKey(action="assess_requirement_observability", subject="REQ-2")
    view = project(pay_snap_requirements, "derive_requirements", key, pay_aliases)
    assert [(b.subject, b.bound) for b in view.bindings] == [("CA-1", "T3")]
    assert view.bindings[0].attribute == "binding"
    assert view.bindings[0].polarity == "asserts"
    assert view.bindings[0].status == "known"


def test_a_claim_line_holds_its_value_and_scope(pay_snap_requirements, pay_aliases):
    key = QuestionKey(action="assess_requirement_observability", subject="REQ-2")
    view = project(pay_snap_requirements, "derive_requirements", key, pay_aliases)
    (effect,) = view.effects
    assert (effect.ref, effect.subject) == ("CL-6", "CF-1")
    assert effect.items == ("X-4",)
    assert json.loads(effect.value) == {
        "result": "The payment process transfers the invoice amount."
    }


def test_a_withdrawn_claim_is_not_shown(pay_snap_requirements, pay_aliases):
    snap = withdrawn(pay_snap_requirements, "CL-6")
    key = QuestionKey(action="assess_requirement_observability", subject="REQ-2")
    view = project(snap, "derive_requirements", key, pay_aliases)
    assert view.effects == ()


def test_the_observability_view_names_the_requirement_and_the_feedback(
    pay_snap_requirements, pay_aliases
):
    key = QuestionKey(action="assess_requirement_observability", subject="REQ-2")
    v = project(pay_snap_requirements, "derive_requirements", key, pay_aliases)
    assert v.requirement.ref == "REQ-2"
    assert v.requirement.direction == "forbidden"
    assert v.requirement.loss_scenarios == ("LS-3",)
    assert [s.ref for s in v.scenarios] == ["LS-3"]
    assert [u.ref for u in v.ucas] == ["UCA-1"]
    assert [f.ref for f in v.feedback] == ["IF-1", "IF-2"]
    assert [c.subject for c in v.freshness] == ["BU-1", "BU-2"]
    (output,) = v.tool_outputs
    assert (output.tool, output.name, output.fields) == (
        "T3",
        "pay_invoice",
        ("receipt",),
    )
    assert output.declared


def test_the_requirement_view_of_a_uca_holds_its_cluster(
    pay_snap_requirements, pay_aliases
):
    key = QuestionKey(action="derive_requirements_for_ucas", subject="UCA-1")
    v = project(pay_snap_requirements, "derive_requirements", key, pay_aliases)
    assert v.requirement is None
    assert [u.ref for u in v.ucas] == ["UCA-1"]
    assert [s.ref for s in v.scenarios] == ["LS-1", "LS-2", "LS-3"]
    assert [f.ref for f in v.factors] == ["FAC-1", "FAC-2", "FAC-3", "FAC-4"]
    assert [c.ref for c in v.constraints] == ["CC-1"]
    assert [c.ref for c in v.effects] == ["CL-6"]


def test_a_tool_without_an_output_schema_has_no_declared_output(
    pay_snap_requirements, pay_aliases
):
    snap = pay_snap_requirements
    other = get(snap, "CL-5").model_copy(
        update={"rev": 1, "value": BindingValue(kind="binding", tool_operation="TL-1")}
    )
    snap = with_replaced(snap, other)
    key = QuestionKey(action="assess_requirement_observability", subject="REQ-2")
    view = project(snap, "derive_requirements", key, pay_aliases)
    (output,) = view.tool_outputs
    assert (output.name, output.fields, output.declared) == ("read_inbox", (), False)


def test_the_belief_view_holds_the_responsibility_of_any_record_it_is_asked_about(
    pay_snap_requirements, pay_aliases
):
    for subject in ("R-2", "B-1", "CA-1", "BU-1"):
        key = QuestionKey(action="trace_control_paths", subject=subject)
        view = project(
            pay_snap_requirements, "identify_beliefs_and_updates", key, pay_aliases
        )
        assert view.responsibilities[0].ref == "R-2", subject
        assert view.holder.ref == "E-2"
        assert [a.ref for a in view.actions] == ["CA-1", "CA-3"]
        assert view.beliefs is None
        assert [f.ref for f in view.flows] == ["IF-1", "IF-2"]
        assert [t.name for t in view.tools] == [
            "read_inbox",
            "send_email",
            "pay_invoice",
        ]


def test_only_the_belief_updates_list_the_entities_a_flow_may_come_from(
    pay_snap_requirements, pay_aliases
):
    def view_of(action: str):
        key = QuestionKey(action=action, subject="R-2")
        return project(
            pay_snap_requirements, "identify_beliefs_and_updates", key, pay_aliases
        )

    assert view_of("identify_beliefs").entities == ()
    entities = view_of("identify_belief_updates").entities
    assert [e.ref for e in entities] == [e.id for e in pay_snap_requirements.entities]


def test_a_belief_question_about_no_responsibility_lists_no_variable(
    pay_snap_requirements, pay_aliases
):
    key = QuestionKey(action="identify_beliefs", subject="R-404")
    view = project(
        pay_snap_requirements, "identify_beliefs_and_updates", key, pay_aliases
    )
    assert view.responsibilities == () and view.variables == ()


def test_the_belief_extensions_add_the_cited_sentences_and_every_schema(
    pay_snap_requirements, pay_aliases
):
    key = probe("identify_beliefs_and_updates")
    wide = project(
        pay_snap_requirements,
        "identify_beliefs_and_updates",
        key,
        pay_aliases,
        frozenset({"spans", "tool_schema"}),
    )
    texts = {s.text for s in wide.spans}
    assert (
        "The assistant pays invoices of known suppliers under 500 without asking."
        in texts
    )
    assert [s.name for s in wide.tool_schema] == [
        "read_inbox",
        "send_email",
        "pay_invoice",
    ]


def test_a_variable_at_system_level_shows_its_domainless_line(
    pay_snap_requirements, pay_aliases
):
    key = probe("identify_beliefs_and_updates")
    snap = _about_the_system_level_variable(pay_snap_requirements)
    view = project(snap, "identify_beliefs_and_updates", key, pay_aliases)
    lines = {v.ref: v for v in view.variables}
    assert lines["X-5"].subject == "system"
    assert lines["X-5"].domain == ()
    assert lines["X-1"].subject == "E-2"


def test_the_variable_view_finds_the_vulnerability_from_a_variable_or_a_constraint(
    pay_snap_requirements, pay_aliases
):
    for subject in ("V-1", "X-1", "SC-1"):
        key = QuestionKey(action="decompose_variables", subject=subject)
        view = project(pay_snap_requirements, "identify_variables", key, pay_aliases)
        assert view.vulnerability.ref == "V-1", subject
        assert [c.ref for c in view.constraints] == ["SC-1"]


def _decomposed(snap: Snapshot, parent: str, part: str) -> Snapshot:
    """`snap` with `part` a part of `parent`."""
    held = {v.id: v for v in snap.variables}
    owner = held[parent].model_copy(
        update={"rev": held[parent].rev + 1, "computed_from_variables": (part,)}
    )
    return with_replaced(snap, owner)


def test_the_view_of_a_decomposition_shows_the_parts_the_variable_has(
    pay_snap_requirements, pay_aliases
):
    key = QuestionKey(action="decompose_variables", subject="X-3")
    bare = project(pay_snap_requirements, "identify_variables", key, pay_aliases)
    assert (bare.variables, bare.parts) == (None, ())
    snap = _decomposed(pay_snap_requirements, "X-3", "X-4")
    view = project(snap, "identify_variables", key, pay_aliases)
    assert view.variables is None
    assert [(p.ref, p.name) for p in view.parts] == [("X-4", "payment settled")]
    assert view.subject.ref == "X-3"


def test_the_view_of_a_decomposition_does_not_grow_with_the_other_variables(
    pay_snap_requirements, pay_aliases
):
    key = QuestionKey(action="decompose_variables", subject="X-1")
    held = project(pay_snap_requirements, "identify_variables", key, pay_aliases)
    extra = pay_snap_requirements.variables[2].model_copy(
        update={"id": "X-9", "name": "a state no one asked about"}
    )
    more = with_added(pay_snap_requirements, extra)
    assert project(more, "identify_variables", key, pay_aliases) == held


def test_the_variables_of_a_vulnerability_show_no_entity_and_no_parts(
    pay_snap_requirements, pay_aliases
):
    key = QuestionKey(action="identify_vulnerability_variables", subject="V-1")
    view = project(pay_snap_requirements, "identify_variables", key, pay_aliases)
    assert view.parts is None
    assert view.variables and all(
        set(type(line).model_fields) == {"ref", "name", "domain"}
        for line in view.variables
    )


def test_the_variable_view_lists_no_part_of_a_variable(
    pay_snap_requirements, pay_aliases
):
    key = QuestionKey(action="identify_vulnerability_variables", subject="V-1")
    held = pay_snap_requirements.variables
    parent, part = held[0], held[1]
    owner = parent.model_copy(
        update={"rev": parent.rev + 1, "computed_from_variables": (part.id,)}
    )
    snap = with_replaced(pay_snap_requirements, owner)
    view = project(snap, "identify_variables", key, pay_aliases)
    shown = [line.ref for line in view.variables]
    assert part.id not in shown
    assert parent.id in shown


def test_the_variable_view_holds_the_sentences_of_the_use_case(
    pay_snap_requirements, pay_aliases
):
    key = QuestionKey(action="identify_vulnerability_variables", subject="V-1")
    base = project(pay_snap_requirements, "identify_variables", key, pay_aliases)
    use_case = [
        s.text
        for s in pay_snap_requirements.spans
        if s.document == pay_snap_requirements.input.use_case.id
    ]
    assert use_case != []
    assert {line.text for line in base.spans} >= set(use_case)


def test_the_source_view_holds_one_span_and_the_kind_of_its_document(
    pay_snap_requirements, pay_aliases
):
    first = project(
        pay_snap_requirements,
        "read_sources",
        QuestionKey(action="classify_source_spans", subject="SP-1"),
        pay_aliases,
    )
    note = project(
        pay_snap_requirements,
        "read_sources",
        QuestionKey(action="classify_source_spans", subject="SP-6"),
        pay_aliases,
    )
    assert (first.span.span, first.document_kind) == ("S1", "use_case")
    assert (note.span.span, note.document_kind) == ("S6", "supporting")
    assert note.span.text == "The supplier list is synchronised nightly."
    assert note.scope.ref == "SCO-1"


def test_a_span_the_snapshot_lacks_has_no_view_line(pay_snap_requirements, pay_aliases):
    view = project(
        pay_snap_requirements,
        "read_sources",
        QuestionKey(action="classify_source_spans", subject="SP-99"),
        pay_aliases,
    )
    assert view.span is None and view.document_kind is None


def test_the_coordination_view_holds_the_records_that_name_the_subject(
    pay_snap_requirements, pay_aliases
):
    key = QuestionKey(action="assess_coordination", subject="X-1")
    wide = project(
        pay_snap_requirements,
        "assess_coordination",
        key,
        pay_aliases,
        frozenset({"other_controllers"}),
    )
    assert [s.ref for s in wide.subjects] == ["X-1"]
    refs = {r.ref for r in wide.records}
    assert {"B-1", "B-2", "V-1"} <= refs
    assert "X-1" not in refs
    assert wide.other_controllers == ()


def test_the_other_controllers_are_the_holders_the_subject_does_not_involve(
    pay_snap_requirements, pay_aliases
):
    key = probe("assess_coordination")
    wide = project(
        pay_snap_requirements,
        "assess_coordination",
        key,
        pay_aliases,
        frozenset({"other_controllers"}),
    )
    assert [e.ref for e in wide.other_controllers] == ["E-1"]


def test_a_coordination_subject_of_three_parts_names_each_record(
    pay_snap_requirements, pay_aliases
):
    key = QuestionKey(action="assess_coordination", subject="CA-1+F-1+V-5")
    view = project(pay_snap_requirements, "assess_coordination", key, pay_aliases)
    assert [s.ref for s in view.subjects] == ["CA-1", "F-1", "V-5"]


def test_an_action_subject_shows_the_action_and_its_issuer_not_every_server(
    pay_snap_requirements, pay_aliases
):
    """Each responsibility that serves the function names it, and none says more
    about the action; in live run 13 they were 18 of 25 records of each question."""
    base = pay_snap_requirements
    action = next(a for a in base.control_actions if a.id == "CA-1")
    issuer = next(r for r in base.responsibilities if r.id == action.issuers[0])
    other = issuer.model_copy(
        update={"id": "R-9", "statement": "Serve F-1 too.", "derived_from": ()}
    )
    snap = base.model_copy(update={"responsibilities": (*base.responsibilities, other)})
    key = QuestionKey(
        action="assess_coordination",
        subject="CA-1+F-1+V-5",
        scope="action_function_vulnerability",
    )
    view = project(snap, "assess_coordination", key, pay_aliases)
    shown = {r.ref for r in view.records}
    assert action.issuers[0] in shown
    assert "R-9" not in shown


def test_the_profile_view_holds_what_the_controller_holds(
    pay_snap_requirements, pay_aliases
):
    key = QuestionKey(action="profile_controllers", subject="E-2", scope="row=1")
    wide = project(
        pay_snap_requirements,
        "profile_controllers",
        key,
        pay_aliases,
        frozenset({"spans"}),
    )
    assert wide.controller.ref == "E-2"
    assert [r.ref for r in wide.responsibilities] == ["R-2"]
    assert [a.ref for a in wide.actions] == ["CA-1", "CA-3"]
    assert [b.ref for b in wide.beliefs] == ["B-1"]
    assert {"IF-1", "IF-2", "CF-1"} <= {f.ref for f in wide.flows}
    assert wide.spans


def test_the_loop_view_holds_the_actions_and_flows_touching_the_variables(
    pay_snap_requirements, pay_aliases
):
    key = QuestionKey(action="assess_loop_conditions", subject="X-1")
    view = project(pay_snap_requirements, "assess_loop_conditions", key, pay_aliases)
    assert [v.ref for v in view.vulnerabilities] == ["V-1"]
    assert [v.ref for v in view.variables] == ["X-1"]
    assert [a.ref for a in view.actions] == ["CA-1", "CA-2"]
    assert {"CF-1", "CF-2"} <= {f.ref for f in view.flows}


def test_the_loop_view_of_a_constraint_reads_its_vulnerability(
    pay_snap_requirements, pay_aliases
):
    key = QuestionKey(action="assess_constraint_enforcement", subject="SC-1")
    view = project(pay_snap_requirements, "assess_loop_conditions", key, pay_aliases)
    assert view.subject.ref == "SC-1"
    assert [v.ref for v in view.vulnerabilities] == ["V-1"]


def test_the_context_knowledge_view_reads_the_issuers_beliefs_and_their_updates(
    pay_snap_requirements, pay_aliases
):
    key = probe("assess_context_knowledge")
    v = project(pay_snap_requirements, "assess_context_knowledge", key, pay_aliases)
    assert v.uca.ref == "UCA-1"
    assert v.variable.ref == "X-1"
    assert [b.ref for b in v.beliefs] == ["B-1"]
    assert [f.ref for f in v.flows] == ["IF-1"]
    assert [(c.ref, c.attribute) for c in v.claims] == [("CL-8", "freshness")]


def test_the_cause_views_read_the_seed_and_its_uca(pay_snap_requirements, pay_aliases):
    key = QuestionKey(action="explain_belief_update", subject="SD-1+B-1")
    v = project(pay_snap_requirements, "explain_controller_causes", key, pay_aliases)
    assert v.seed.ref == "SD-1"
    assert v.belief.ref == "B-1"
    assert v.uca.ref == "UCA-1"
    assert v.action.ref == "CA-1"
    assert [c.ref for c in v.decision_rules] == ["CL-9"]
    assert [i.ref for i in v.inputs] == ["IF-1", "IF-2"]


def test_a_class_one_seed_shows_the_flows_it_leaves_open(
    pay_snap_requirements, pay_aliases
):
    key = QuestionKey(action="explain_misleading_information", subject="SD-1")
    v = project(pay_snap_requirements, "explain_information_causes", key, pay_aliases)
    assert v.flows == ()
    assert v.missing == "the flows the decision read"


def test_a_class_two_seed_shows_its_flows_and_the_access_claims_on_them(
    pay_snap_requirements, pay_aliases
):
    key = QuestionKey(
        action="consider_attacked_information", subject="SD-2", scope="flow=IF-2"
    )
    wide = project(
        pay_snap_requirements, "explain_information_causes", key, pay_aliases
    )
    assert wide.missing is None
    assert [f.ref for f in wide.flows] == ["IF-2"]
    assert [c.ref for c in wide.claims] == ["CL-10"]
    assert [(c.ref, c.attribute) for c in wide.access_evidence] == [("CL-7", "access")]


def test_the_path_view_holds_the_inverted_seeds_and_their_paths(
    pay_snap_requirements, pay_aliases
):
    key = probe("explain_path_and_process_causes")
    wide = project(
        pay_snap_requirements,
        "explain_path_and_process_causes",
        key,
        pay_aliases,
        frozenset({"tool_schema"}),
    )
    assert [s.ref for s in wide.seeds] == ["SD-3", "SD-4"]
    assert [e.ref for e in wide.path] == ["E-4", "E-2"]
    assert wide.missing is None
    assert [e.ref for e in wide.effects] == ["CL-6"]
    assert [t.name for t in wide.tool_schema] == ["pay_invoice"]


OPEN_PATH = "the path the action took"
OPEN_FLOWS = "the flows that report the status to the assistant"
PATH_FAMILY = "explain_path_and_process_causes"


def seed_like(ident: str, scenario_class: int, **fields: object) -> ScenarioSeed:
    """A seed of `UCA-1` of the given class. The sources leave its flows and its
    path open unless `fields` gives them."""
    return ScenarioSeed(
        id=ident,
        derived_from_uca="UCA-1",
        uca_type="provided",
        scenario_class=scenario_class,
        uca_occurs=scenario_class in (1, 2),
        skeleton="A seed that the test adds.",
        timing=None,
        duration=None,
        **(
            {
                "flows": Placeholder(missing=OPEN_FLOWS),
                "path": Placeholder(missing=OPEN_PATH),
            }
            | fields
        ),
    )


def path_gap(snap: Snapshot, aliases: AliasTable, action: str, subject: str):
    """What the path view says is missing for the question `action` on `subject`."""
    key = QuestionKey(action=action, subject=subject)
    return project(snap, PATH_FAMILY, key, aliases).missing


def test_a_class_three_seed_with_a_known_path_shows_no_gap(
    pay_snap_requirements, pay_aliases
):
    assert get(pay_snap_requirements, "SD-3").path == ("E-4", "E-2")
    gap = path_gap(pay_snap_requirements, pay_aliases, "explain_control_path", "SD-3")
    assert gap is None


def test_a_class_four_seed_shows_the_gap_of_its_path(
    pay_snap_requirements, pay_aliases
):
    assert get(pay_snap_requirements, "SD-4").path == Placeholder(missing=OPEN_PATH)
    gap = path_gap(
        pay_snap_requirements, pay_aliases, "explain_process_behaviour", "SD-4"
    )
    assert gap == OPEN_PATH


def test_a_class_three_seed_with_an_open_path_shows_its_gap(
    pay_snap_requirements, pay_aliases
):
    open_path = get(pay_snap_requirements, "SD-3").model_copy(
        update={"rev": 2, "path": Placeholder(missing="the hops of the approval reply")}
    )
    snap = with_replaced(pay_snap_requirements, open_path)
    gap = path_gap(snap, pay_aliases, "explain_control_path", "SD-3")
    assert gap == "the hops of the approval reply"


@pytest.mark.parametrize(
    ("action", "subject", "gap"),
    [
        ("explain_control_path", "SD-3", None),
        ("explain_process_behaviour", "SD-4", OPEN_PATH),
        ("explain_control_path", "SD-5", None),
    ],
)
def test_each_question_of_a_uca_with_known_and_open_paths_gets_its_own_answer(
    action, subject, gap, pay_snap_requirements, pay_aliases
):
    known = seed_like("SD-5", 3, path=("E-1", "E-2"))
    snap = with_added(pay_snap_requirements, known)
    key = QuestionKey(action=action, subject=subject)
    view = project(snap, PATH_FAMILY, key, pay_aliases)
    assert [s.ref for s in view.seeds] == ["SD-3", "SD-4", "SD-5"]
    assert view.missing == gap


@pytest.mark.parametrize("subject", ["UCA-1", "SD-1", "SD-99", ""])
def test_a_key_that_names_no_inverted_seed_shows_no_path_gap(
    subject, pay_snap_requirements, pay_aliases
):
    assert get(pay_snap_requirements, "SD-4").path == Placeholder(missing=OPEN_PATH)
    gap = path_gap(pay_snap_requirements, pay_aliases, "explain_control_path", subject)
    assert gap is None


@pytest.mark.parametrize(
    ("subject", "gap"), [("SD-2", None), ("SD-5", OPEN_FLOWS), ("UCA-1", None)]
)
def test_the_information_gap_is_the_one_of_the_seed_the_question_names(
    subject, gap, pay_snap_requirements, pay_aliases
):
    snap = with_added(pay_snap_requirements, seed_like("SD-5", 2))
    key = QuestionKey(action="explain_misleading_information", subject=subject)
    view = project(snap, "explain_information_causes", key, pay_aliases)
    assert view.missing == gap


def test_the_assembly_view_holds_the_seeds_and_factors_of_the_uca(
    pay_snap_requirements, pay_aliases
):
    for subject in ("UCA-1", "SD-2"):
        key = QuestionKey(action="identify_other_causes", subject=subject)
        v = project(pay_snap_requirements, "assemble_scenarios", key, pay_aliases)
        assert v.uca.ref == "UCA-1"
        assert [s.ref for s in v.seeds] == ["SD-1", "SD-2", "SD-3", "SD-4"]
        assert [f.ref for f in v.factors] == ["FAC-1", "FAC-2", "FAC-3", "FAC-4"]


def test_the_uncited_view_holds_the_ucas_that_do_not_cite_the_vulnerability(
    pay_snap_requirements, pay_aliases
):
    v = project(
        reaching(pay_snap_requirements),
        "explain_uncited_vulnerabilities",
        probe("explain_uncited_vulnerabilities"),
        pay_aliases,
    )
    assert v.vulnerability.ref == "V-5"
    assert [u.ref for u in v.ucas] == ["UCA-1"]
    cited = project(
        pay_snap_requirements,
        "explain_uncited_vulnerabilities",
        QuestionKey(action="explain_uncited_vulnerabilities", subject="V-1"),
        pay_aliases,
    )
    assert cited.ucas == ()


def test_the_vulnerability_view_of_a_loss_holds_the_vulnerabilities_of_that_loss(
    pay_snap_requirements, pay_aliases
):
    view = project(
        pay_snap_requirements,
        "identify_vulnerabilities",
        QuestionKey(action="identify_vulnerabilities", subject="L-1"),
        pay_aliases,
    )
    assert {v.ref for v in view.vulnerabilities} == {
        v.id for v in pay_snap_requirements.vulnerabilities if "L-1" in v.losses
    }
    assert [loss.ref for loss in view.losses] == [
        loss.id for loss in pay_snap_requirements.losses
    ]


def test_the_view_of_one_vulnerability_holds_its_losses_and_no_other_vulnerability(
    pay_snap_requirements, pay_aliases
):
    key = QuestionKey(action="derive_system_constraints", subject="V-1")
    view = project(pay_snap_requirements, "identify_vulnerabilities", key, pay_aliases)
    assert view.vulnerabilities == ()
    assert view.subject.ref == "V-1"
    losses = next(v for v in pay_snap_requirements.vulnerabilities if v.id == "V-1")
    assert {loss.ref for loss in view.losses} == set(losses.losses)


def test_the_structure_view_lists_every_structure_record_once(
    pay_snap_requirements, pay_aliases
):
    view = project(
        pay_snap_requirements,
        "review_control_structure",
        probe("review_control_structure"),
        pay_aliases,
    )
    refs = [item.ref for item in view.structure]
    assert len(refs) == len(set(refs))
    assert {"E-1", "R-2", "RAL-2", "X-5", "CA-3", "CF-2"} <= set(refs)
    assert not {"B-2", "II-2", "IF-2", "BU-2"} & set(refs)
    assert not {"UCA-1", "SD-1", "REQ-1", "CL-1"} & set(refs)


def test_the_structure_view_holds_the_constraints_and_the_sentences_the_records_cite(
    pay_snap_requirements, pay_aliases
):
    view = project(
        pay_snap_requirements,
        "review_control_structure",
        probe("review_control_structure"),
        pay_aliases,
    )
    assert [item.ref for item in view.constraints] == [
        c.id for c in pay_snap_requirements.system_constraints
    ]
    assert view.spans and all(line.text for line in view.spans)


def test_a_record_item_holds_its_kind_words_and_links(
    pay_snap_requirements, pay_aliases
):
    view = project(
        pay_snap_requirements,
        "review_control_structure",
        probe("review_control_structure"),
        pay_aliases,
    )
    by_ref = {item.ref: item for item in view.structure}
    assert by_ref["E-2"].kind == "Entity"
    assert by_ref["E-2"].text == "assistant"
    assert by_ref["E-2"].detail == "llm_agent"
    assert by_ref["CF-2"].links


def test_the_scope_view_of_a_subject_that_is_a_record_names_it(
    pay_snap_requirements, pay_aliases
):
    view = project(
        pay_snap_requirements,
        "define_purpose",
        probe("define_purpose"),
        pay_aliases,
    )
    assert view.subject.ref == "ST-1"
    assert view.subject.kind == "Stakeholder"
    assert view.scope.text.startswith("purpose: Pay invoices only with the owner's")


def test_the_assignment_view_lists_the_tools_as_seeds(
    pay_snap_requirements, pay_aliases
):
    view = project(
        pay_snap_requirements,
        "assign_responsibilities",
        probe("assign_responsibilities"),
        pay_aliases,
    )
    assert [(t.tool, t.name) for t in view.tool_seeds] == [
        ("T1", "read_inbox"),
        ("T2", "send_email"),
        ("T3", "pay_invoice"),
    ]


def _family_view(snap, aliases, action: str, subject: str):
    key = QuestionKey(action=action, subject=subject)
    return project(snap, "assign_responsibilities", key, aliases)


def _filled(view) -> set[str]:
    return {name for name in type(view).model_fields if getattr(view, name) is not None}


def test_the_constraints_view_shows_the_responsibility_and_what_it_traces_to(
    pay_snap_requirements, pay_aliases
):
    view = _family_view(
        pay_snap_requirements,
        pay_aliases,
        "identify_responsibility_constraints",
        "R-2",
    )
    assert view.subject.ref == "R-2"
    assert [c.ref for c in view.constraints] == ["SC-1"]
    assert _filled(view) == {"subject", "constraints", "spans"}


def test_the_constraints_view_holds_the_sentences_the_responsibility_and_holder_cite(
    pay_snap_requirements, pay_aliases
):
    snap = pay_snap_requirements
    view = _family_view(snap, pay_aliases, "identify_responsibility_constraints", "R-2")
    cited = {
        e.ref
        for r in (*snap.responsibilities, *snap.entities)
        if r.id in ("R-2", "E-2")
        for e in r.evidence
        if e.kind == "span"
    }
    texts = {s.text for s in snap.spans if s.id in cited}
    assert texts
    assert {line.text for line in view.spans} == texts
    assert len(view.spans) < len(snap.spans)


def test_the_constraints_view_does_not_change_when_spans_are_named(
    pay_snap_requirements, pay_aliases
):
    key = QuestionKey(action="identify_responsibility_constraints", subject="R-2")
    plain = project(pay_snap_requirements, "assign_responsibilities", key, pay_aliases)
    wide = project(
        pay_snap_requirements,
        "assign_responsibilities",
        key,
        pay_aliases,
        frozenset({"spans"}),
    )
    assert plain == wide
    assert by_name("identify_responsibility_constraints").allowed_extensions == ()


def test_the_actions_view_shows_the_holder_and_the_actions_the_responsibility_issues(
    pay_snap_requirements, pay_aliases
):
    snap = pay_snap_requirements
    view = _family_view(snap, pay_aliases, "identify_control_actions", "R-2")
    assert view.holder.ref == "E-2"
    assert [a.ref for a in view.actions] == ["CA-1", "CA-3"]
    assert [a.text for a in view.actions] == ["pay_invoice", "read_inbox"]
    assert [t.name for t in view.tool_seeds] == [
        "read_inbox",
        "send_email",
        "pay_invoice",
    ]
    assert _filled(view) == {"subject", "holder", "actions", "tool_seeds", "spans"}
    other = _family_view(snap, pay_aliases, "identify_control_actions", "R-1")
    assert [a.ref for a in other.actions] == ["CA-2"]


def test_the_actions_view_does_not_change_when_spans_are_named(
    pay_snap_requirements, pay_aliases
):
    snap = pay_snap_requirements
    key = QuestionKey(action="identify_control_actions", subject="R-2")
    plain = project(snap, "assign_responsibilities", key, pay_aliases)
    wide = project(
        snap, "assign_responsibilities", key, pay_aliases, frozenset({"spans"})
    )
    # The question asks for the sentences that mention an action, so its view
    # holds them without a request: in live run 13, 11 of 18 questions asked for
    # them, and each such round cost a request.
    assert plain == wide
    assert len(plain.spans) > 1
    assert by_name("identify_control_actions").allowed_extensions == ()


def test_the_actions_view_of_a_responsibility_without_actions_says_none(
    pay_snap_requirements, pay_aliases
):
    snap = pay_snap_requirements.model_copy(update={"control_actions": ()})
    view = _family_view(snap, pay_aliases, "identify_control_actions", "R-2")
    assert view.actions == ()


def test_the_allocation_view_shows_the_variable_and_the_entities_only(
    pay_snap_requirements, pay_aliases
):
    view = _family_view(pay_snap_requirements, pay_aliases, "allocate_variables", "X-1")
    assert view.subject.ref == "X-1"
    assert [e.ref for e in view.entities] == ["E-1", "E-2", "E-3", "E-4"]
    assert _filled(view) == {"subject", "entities"}


def _another_vulnerability(snap: Snapshot) -> Snapshot:
    """`snap` with a constraint of another vulnerability, and a responsibility that
    traces to it."""
    constraint = snap.system_constraints[0].model_copy(
        update={"id": "SC-9", "vulnerabilities": ("V-5",)}
    )
    responsibility = snap.responsibilities[1].model_copy(
        update={"id": "R-9", "traces_to": ("SC-9",)}
    )
    return snap.model_copy(
        update={
            "system_constraints": (*snap.system_constraints, constraint),
            "responsibilities": (*snap.responsibilities, responsibility),
        }
    )


def test_the_assignment_view_shows_related_constraints_and_traced_responsibilities(
    pay_snap_requirements, pay_aliases
):
    snap = _another_vulnerability(pay_snap_requirements)
    view = _family_view(snap, pay_aliases, "assign_responsibilities", "SC-1")
    assert [c.ref for c in view.constraints] == ["SC-1"]
    assert [r.ref for r in view.responsibilities] == ["R-2"]
    other = _family_view(snap, pay_aliases, "assign_responsibilities", "SC-9")
    assert [c.ref for c in other.constraints] == ["SC-9"]
    assert [r.ref for r in other.responsibilities] == ["R-9"]
    assert [e.ref for e in view.entities] == [e.ref for e in other.entities]


def test_the_beliefs_view_shows_the_variables_of_the_vulnerabilities_it_answers_to(
    pay_snap_requirements, pay_aliases
):
    def lines(subject: str):
        key = QuestionKey(action="identify_beliefs", subject=subject)
        return project(
            pay_snap_requirements, "identify_beliefs_and_updates", key, pay_aliases
        ).variables

    assert [v.ref for v in lines("R-2")] == ["X-1", "X-2"]
    # R-1 traces to no constraint; its beliefs represent X-1 and X-3.
    assert [v.ref for v in lines("R-1")] == ["X-1", "X-3"]


def test_the_variables_view_names_every_variable_and_gives_the_values_of_its_own(
    pay_snap_requirements, pay_aliases
):
    key = QuestionKey(action="identify_vulnerability_variables", subject="V-1")
    view = project(pay_snap_requirements, "identify_variables", key, pay_aliases)
    assert {v.ref for v in view.variables} == {"X-1", "X-3", "X-4", "X-5"}
    assert all(v.domain == () for v in view.variables)
    assert {v.ref for v in view.own} == {"X-1"}
    assert all(v.domain for v in view.own)


def _crowded(snap, count: int):
    """The snapshot with `count` more entities, responsibilities and constraints,
    none of them about R-2."""
    entity, responsibility = snap.entities[0], snap.responsibilities[0]
    constraint = snap.system_constraints[0]
    return snap.model_copy(
        update={
            "entities": (
                *snap.entities,
                *(
                    entity.model_copy(update={"id": f"E-{90 + i}"})
                    for i in range(count)
                ),
            ),
            "responsibilities": (
                *snap.responsibilities,
                *(
                    responsibility.model_copy(update={"id": f"R-{90 + i}"})
                    for i in range(count)
                ),
            ),
            "system_constraints": (
                *snap.system_constraints,
                *(
                    constraint.model_copy(update={"id": f"SC-{90 + i}"})
                    for i in range(count)
                ),
            ),
        }
    )


@pytest.mark.parametrize(
    "action", ["identify_responsibility_constraints", "identify_control_actions"]
)
def test_the_view_of_one_responsibility_does_not_grow_with_the_analysis(
    action, pay_snap_requirements, pay_aliases
):
    snap = pay_snap_requirements
    small = _family_view(snap, pay_aliases, action, "R-2")
    large = _family_view(_crowded(snap, 40), pay_aliases, action, "R-2")
    assert large.model_dump_json() == small.model_dump_json()
    assert len(
        _family_view(
            snap, pay_aliases, "assign_responsibilities", "SC-1"
        ).model_dump_json()
    ) < len(
        _family_view(
            _crowded(snap, 40), pay_aliases, "assign_responsibilities", "SC-1"
        ).model_dump_json()
    )


def test_a_snapshot_without_a_catalog_has_no_tool_lines(
    pay_snap_requirements, pay_aliases
):
    bare = pay_snap_requirements.model_copy(
        update={
            "input": pay_snap_requirements.input.model_copy(update={"tools": None}),
            "tool_elements": (),
        }
    )
    key = probe("assign_responsibilities")
    table = table_for(bare, "assign_responsibilities", key)
    view = project(bare, "assign_responsibilities", key, table)
    assert view.tool_seeds == ()


def test_the_loop_view_lists_the_control_flows_then_the_information_flows(
    pay_snap_requirements, pay_aliases
):
    key = QuestionKey(action="assess_loop_conditions", subject="X-1")
    view = project(pay_snap_requirements, "assess_loop_conditions", key, pay_aliases)
    assert [f.ref for f in view.flows] == ["CF-1", "CF-2", "IF-1", "IF-2"]


@pytest.mark.parametrize("dropped", ["belief_updates", "information_items"])
def test_each_route_from_a_variable_to_a_flow_stands_alone(
    dropped, pay_snap_requirements, pay_aliases
):
    """A belief update and the item a flow carries each tie `IF-2` to `X-3`."""
    snap = pay_snap_requirements.model_copy(update={dropped: ()})
    key = QuestionKey(action="assess_loop_conditions", subject="X-3")
    view = project(snap, "assess_loop_conditions", key, pay_aliases)
    assert [f.ref for f in view.flows if f.ref.startswith("IF")] == ["IF-2"]


def test_a_tool_line_holds_the_first_line_of_the_description(
    pay_snap_requirements, pay_aliases
):
    snap = pay_snap_requirements
    catalog = snap.input.tools
    texts = ["read_inbox first.\nThen more.", "  \n", "pay_invoice first.\n\nMore."]
    described = tuple(
        spec.model_copy(update={"description": text})
        for spec, text in zip(catalog.tools, texts, strict=True)
    )
    snap = snap.model_copy(
        update={
            "input": snap.input.model_copy(
                update={"tools": catalog.model_copy(update={"tools": described})}
            )
        }
    )
    key = probe("assign_responsibilities")
    view = project(snap, "assign_responsibilities", key, pay_aliases)
    assert [t.description for t in view.tool_seeds] == [
        "read_inbox first.",
        "",
        "pay_invoice first.",
    ]


def test_the_tool_schema_holds_the_whole_description(pay_snap_structure, pay_aliases):
    key = QuestionKey(action="judge_providing", subject="CA-1")
    wide = project(
        pay_snap_structure,
        "judge_control_actions",
        key,
        pay_aliases,
        frozenset({"tool_schema"}),
    )
    (schema,) = wide.tool_schema
    assert schema.description == "pay_invoice."
    assert wide.tool.description == "pay_invoice."
