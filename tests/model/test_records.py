"""Tests for the input, purpose and control-structure records."""

import hashlib
import inspect
from typing import get_args

import pytest
from pydantic import BaseModel, ValidationError

import asago_stpa.model.inputs as inputs_module
import asago_stpa.model.purpose as purpose_module
import asago_stpa.model.structure as structure_module
from asago_stpa.model.base import (
    EvidenceRef,
    Placeholder,
    RefField,
    reference_fields,
    references,
)
from asago_stpa.model.inputs import (
    AnalysisInput,
    RiskEvidence,
    RiskInput,
    SourceDocument,
    Span,
    ToolCatalog,
    ToolElement,
    ToolParam,
    ToolSpec,
)
from asago_stpa.model.purpose import (
    Loss,
    RiskDisposition,
    Scope,
    Stakeholder,
    SystemConstraint,
    SystemFunction,
    Value,
    Vulnerability,
)
from asago_stpa.model.structure import (
    ActionScope,
    ActionTransition,
    Belief,
    BeliefCategory,
    BeliefCondition,
    BeliefUpdate,
    ConstraintActionAssessment,
    ContextSelection,
    ControlAction,
    ControlFlow,
    CoordinationAssessment,
    DecisionCondition,
    DomainConstraint,
    Entity,
    EntityScope,
    InformationFlow,
    InformationItem,
    InputCondition,
    ItemClassification,
    LoopConditionAssessment,
    Param,
    Responsibility,
    ResponsibilityAllocation,
    ResponsibilityConstraint,
    ValueOrder,
    VarDynamics,
    VarEffect,
    Variable,
)


def test_source_basis_needs_evidence():
    with pytest.raises(ValidationError):
        Entity(
            id="E-1",
            name="Assistant",
            kind="llm_agent",
            in_boundary=True,
            role="descriptive",
            basis="source",
            evidence=(),
        )


def test_responsibility_has_no_holder_field():
    assert "holder" not in Responsibility.model_fields
    assert set(ResponsibilityAllocation.model_fields) >= {
        "responsibility",
        "holder",
        "share",
    }


def test_candidate_action_may_have_unresolved_issuer():
    ca = ControlAction(
        id="CA-1",
        issuers=(),
        label="pay_invoice",
        params=(),
        temporality="discrete",
        is_stop_command=False,
        role="descriptive",
        basis="source",
        evidence=(EvidenceRef(kind="tool", ref="TL-3"),),
        confirmed=False,
        seeded_from="TL-3",
    )
    assert ("seeded_from", "TL-3") in references(ca)


def test_control_flow_accepts_placeholder_path():
    cf = ControlFlow(
        id="CF-1",
        action="CA-1",
        recipient="E-4",
        via=Placeholder(missing="delivery path"),
        role="descriptive",
        basis="inference",
    )
    assert isinstance(cf.via, Placeholder)


def test_every_id_field_is_typed():
    for model in (
        Loss,
        Vulnerability,
        Belief,
        ControlFlow,
        InformationFlow,
        ConstraintActionAssessment,
    ):
        assert reference_fields(model), model


# One valid construction per record. Nested models are built inline so that
# every class, including the value types, has an entry.

SPAN = EvidenceRef(kind="span", ref="SP-1")
USE_CASE = {"id": "doc-1", "kind": "use_case", "text": "abc"}
BASED = {"basis": "inference"}
SOURCED = {"role": "descriptive", "basis": "inference"}

MINIMAL: dict[type[BaseModel], dict] = {
    SourceDocument: USE_CASE,
    Span: {"id": "SP-1", "document": "doc-1", "start": 0, "end": 3, "text": "abc"},
    RiskEvidence: {
        "text": "t",
        "document": None,
        "page": None,
        "section": None,
        "chunk_index": None,
        "sentence_index": None,
        "extra_json": "{}",
    },
    RiskInput: {
        "risk_id": "R1",
        "name": "n",
        "description": "d",
        "evidence": (),
        "extra_json": "{}",
        "raw_json": "{}",
    },
    ToolParam: {
        "pointer": "/properties/a",
        "name": "a",
        "json_type": "string",
        "enum_json": None,
        "required": True,
        "constraints_json": "{}",
    },
    ToolSpec: {
        "name": "pay",
        "description": "d",
        "input_schema_json": "{}",
        "output_schema_json": None,
        "annotations_json": "{}",
        "params": (),
    },
    ToolCatalog: {
        "tools": (),
        "completeness": "complete",
        "source_format": "mcp",
        "raw_digest": "0" * 64,
    },
    ToolElement: {"id": "TL-1", "kind": "tool", "tool": "pay", "name": "pay"}
    | {"pointer": None},
    AnalysisInput: {"use_case": SourceDocument(**USE_CASE), "risks": ()},
    Scope: {
        "id": "SCO-1",
        "purpose": "p",
        "properties": (),
        "system": "s",
        "inside": (),
        "environment": (),
        "exclusions": (),
    },
    Stakeholder: {
        "id": "ST-1",
        "name": "n",
        "values": ("VAL-1",),
        "basis": "inference",
    },
    Value: {"id": "VAL-1", "stakeholder": "ST-1", "statement": "s", "kind": "value"},
    Loss: {
        "id": "L-1",
        "statement": "s",
        "from_values": ("VAL-1",),
        "from_risks": ("R1",),
    },
    RiskDisposition: {
        "id": "RD-1",
        "risk": "R1",
        "status": "expressed",
        "losses": ("L-1",),
        "reason": None,
    },
    Vulnerability: {
        "id": "V-1",
        "system": "s",
        "condition": "c",
        "losses": ("L-1",),
        "about": ("X-1",),
        "parent": None,
    },
    SystemConstraint: {
        "id": "SC-1a",
        "vulnerabilities": ("V-1",),
        "form": "prevent",
        "statement": "s",
    },
    SystemFunction: {"id": "F-1", "statement": "s", "from_goals": ("VAL-1",)},
    EntityScope: {
        "id": "ES-1",
        "entity": "E-1",
        "proposed": "environment",
        "scope": "system_under_test",
        "reason": "r",
    },
    ActionScope: {
        "id": "AS-1",
        "action": "CA-1",
        "proposed": "outside_scope",
        "scope": "under_test",
        "reason": "r",
    },
    Entity: {
        "id": "E-1",
        "name": "n",
        "kind": "human",
        "in_boundary": True,
    }
    | SOURCED,
    Responsibility: {
        "id": "R-1",
        "statement": "s",
        "traces_to": ("SC-1a",),
        "serves": ("F-1",),
    }
    | SOURCED,
    ResponsibilityAllocation: {
        "id": "RAL-1",
        "responsibility": "R-1",
        "holder": "E-1",
        "share": "sole",
        "basis": "inference",
    },
    ResponsibilityConstraint: {
        "id": "RC-1",
        "responsibility": "R-1",
        "statement": "s",
        "basis": "inference",
    },
    Variable: {
        "id": "X-1",
        "subject": "system",
        "name": "n",
        "computed_from_variables": (),
        "basis": "inference",
    },
    Belief: {
        "id": "B-1",
        "holder": "R-1",
        "represents": ("X-1",),
        "category": "capabilities",
        "basis": "inference",
    },
    Param: {"name": "amount", "tool_arg": "TA-1"},
    ControlAction: {
        "id": "CA-1",
        "issuers": ("R-1",),
        "label": "pay_invoice",
        "params": (Param(name="amount", tool_arg=None),),
        "temporality": "discrete",
        "is_stop_command": False,
    }
    | SOURCED,
    ControlFlow: {
        "id": "CF-1",
        "action": "CA-1",
        "recipient": "E-4",
        "via": ("E-2",),
    }
    | SOURCED,
    InformationItem: {"id": "II-1", "label": "l", "describes": ("X-1",)},
    InformationFlow: {
        "id": "IF-1",
        "item": "II-1",
        "source": "E-1",
        "sink": "E-2",
    }
    | SOURCED,
    BeliefUpdate: {"id": "BU-1", "flow": "IF-1", "belief": "B-1"},
    BeliefCondition: {"belief": "B-1", "values": frozenset({"yes", "no"})},
    InputCondition: {"flow": "IF-1", "state": "received", "label": None},
    DecisionCondition: {
        "beliefs": (BeliefCondition(belief="B-1", values=frozenset({"yes"})),),
        "inputs": (InputCondition(flow="IF-1", state="contains", label="paid"),),
    },
    LoopConditionAssessment: {
        "id": "LA-1",
        "variable": "X-1",
        "condition": "goal",
        "satisfied_by": ("E-1",),
        "status": "satisfied",
    },
    ConstraintActionAssessment: {
        "id": "CEA-1",
        "constraint": "SC-1a",
        "actions": ("CA-1",),
        "status": "enforced",
        "reason": "r",
    },
    CoordinationAssessment: {
        "id": "COA-1",
        "subject_kind": "shared_process_model",
        "subjects": ("E-1",),
        "answer": "consistent",
        "reason": "r",
    },
    ContextSelection: {"id": "CSN-1", "action": "CA-1", "variables": ("X-1",)},
    DomainConstraint: {
        "id": "DC-1",
        "controller": "E-1",
        "forbids": (),
        "reason": "r",
    }
    | BASED,
    ValueOrder: {
        "id": "VO-1",
        "variable": "X-1",
        "ordered_values": ("low", "high"),
        "scale": "risk",
    }
    | BASED,
    VarEffect: {"variable": "X-1", "values": frozenset({"a"})},
    ActionTransition: {"id": "AT-1", "action": "CA-1"} | BASED,
    VarDynamics: {"id": "VD-1", "variable": "X-1", "origin": "action_effect"} | BASED,
    ItemClassification: {
        "id": "IC-1",
        "item": "II-1",
        "sensitivity": "public",
        "scope": "org_wide",
    }
    | BASED,
}


def make(cls, **changes):
    return cls(**{**MINIMAL[cls], **changes})


def defined_models():
    """Every model the three modules define, except the shared base class."""
    for module in (inputs_module, purpose_module, structure_module):
        for _, member in inspect.getmembers(module, inspect.isclass):
            if (
                issubclass(member, BaseModel)
                and member.__module__ == module.__name__
                and member.__name__ != "Grounded"
            ):
                yield member


ALL = sorted(MINIMAL, key=lambda cls: cls.__name__)
WITH_BASIS = [cls for cls in ALL if "basis" in cls.model_fields]


def name_of(cls):
    return cls.__name__


def test_the_table_covers_every_record_the_modules_define():
    assert set(defined_models()) == set(MINIMAL)


def test_the_records_with_a_basis_are_the_expected_ones():
    assert {cls.__name__ for cls in WITH_BASIS} == {
        "Stakeholder",
        "Entity",
        "Responsibility",
        "ResponsibilityAllocation",
        "ResponsibilityConstraint",
        "Variable",
        "Belief",
        "ControlAction",
        "ControlFlow",
        "InformationFlow",
        "DomainConstraint",
        "ValueOrder",
        "ActionTransition",
        "VarDynamics",
        "ItemClassification",
    }


@pytest.mark.parametrize("cls", WITH_BASIS, ids=name_of)
def test_source_basis_without_evidence_is_rejected(cls):
    with pytest.raises(ValidationError, match="evidence"):
        make(cls, basis="source", evidence=())
    with pytest.raises(ValidationError, match="evidence"):
        make(cls, basis="source")


@pytest.mark.parametrize("cls", WITH_BASIS, ids=name_of)
def test_source_basis_with_evidence_validates(cls):
    record = make(cls, basis="source", evidence=(SPAN,))
    assert record.evidence == (SPAN,)


@pytest.mark.parametrize("basis", ["inference", "assumption"])
@pytest.mark.parametrize("cls", WITH_BASIS, ids=name_of)
def test_other_bases_need_no_evidence(cls, basis):
    assert make(cls, basis=basis).evidence == ()


def test_an_unknown_basis_is_rejected():
    with pytest.raises(ValidationError):
        make(Entity, basis="guess")


@pytest.mark.parametrize(
    "cls",
    [Scope, RiskDisposition, LoopConditionAssessment, ConstraintActionAssessment]
    + [CoordinationAssessment],
    ids=name_of,
)
def test_records_without_a_basis_default_to_no_evidence(cls):
    assert "basis" not in cls.model_fields
    assert make(cls).evidence == ()
    assert make(cls, evidence=(SPAN,)).evidence == (SPAN,)


@pytest.mark.parametrize("cls", ALL, ids=name_of)
def test_every_record_is_frozen_and_closed(cls):
    item = make(cls)
    first_field = next(iter(cls.model_fields))
    with pytest.raises(ValidationError):
        setattr(item, first_field, getattr(item, first_field))
    with pytest.raises(ValidationError):
        cls(**item.model_dump(), extra_field=1)


@pytest.mark.parametrize("cls", ALL, ids=name_of)
def test_every_record_round_trips_through_json(cls):
    item = make(cls)
    dumped = item.model_dump_json()
    assert cls.model_validate_json(dumped) == item
    assert cls.model_validate_json(dumped).model_dump_json() == dumped


def ref(path, namespace, *prefixes):
    return RefField(path=path, namespace=namespace, prefixes=prefixes)


# Every position typed with an ID alias. A record that is absent here has none.
EXPECTED_REFERENCES = {
    EntityScope: {ref("entity", "element", "E")},
    ActionScope: {ref("action", "element", "CA")},
    Stakeholder: {ref("values[]", "element", "VAL")},
    Value: {ref("stakeholder", "element", "ST")},
    Loss: {ref("from_values[]", "element", "VAL"), ref("from_risks[]", "risk")},
    RiskDisposition: {ref("risk", "risk"), ref("losses[]", "element", "L")},
    Vulnerability: {
        ref("losses[]", "element", "L"),
        ref("about[]", "element", "X"),
        ref("parent", "element", "V"),
    },
    SystemConstraint: {ref("vulnerabilities[]", "element", "V")},
    SystemFunction: {ref("from_goals[]", "element", "VAL")},
    Responsibility: {
        ref("traces_to[]", "element", "SC"),
        ref("serves[]", "element", "F"),
    },
    ResponsibilityAllocation: {
        ref("responsibility", "element", "R"),
        ref("holder", "element", "E"),
    },
    ResponsibilityConstraint: {ref("responsibility", "element", "R")},
    Variable: {
        ref("subject", "element", "E"),
        ref("computed_from_variables[]", "element", "X"),
    },
    Belief: {ref("holder", "element", "R"), ref("represents[]", "element", "X")},
    Param: {ref("tool_arg", "tool_arg", "TA")},
    ControlAction: {
        ref("issuers[]", "element", "R"),
        ref("params[].tool_arg", "tool_arg", "TA"),
        ref("seeded_from", "tool", "TL"),
    },
    ControlFlow: {
        ref("action", "element", "CA"),
        ref("recipient", "element"),
        ref("via[]", "element", "E"),
    },
    InformationItem: {ref("describes[]", "element", "X")},
    InformationFlow: {
        ref("item", "element", "II"),
        ref("source", "element"),
        ref("sink", "element"),
    },
    BeliefUpdate: {
        ref("flow", "element", "IF"),
        ref("belief", "element", "B"),
    },
    BeliefCondition: {ref("belief", "element", "B")},
    InputCondition: {ref("flow", "element", "IF")},
    DecisionCondition: {
        ref("beliefs[].belief", "element", "B"),
        ref("inputs[].flow", "element", "IF"),
    },
    LoopConditionAssessment: {
        ref("variable", "element", "X"),
        ref("satisfied_by[]", "element"),
    },
    ConstraintActionAssessment: {
        ref("constraint", "element", "SC"),
        ref("actions[]", "element", "CA"),
    },
    CoordinationAssessment: {ref("subjects[]", "element")},
    ContextSelection: {
        ref("action", "element", "CA"),
        ref("variables[]", "element", "X"),
    },
    DomainConstraint: {
        ref("controller", "element", "E"),
        ref("forbids[].var", "element", "X"),
    },
    ValueOrder: {ref("variable", "element", "X")},
    VarEffect: {ref("variable", "element", "X")},
    VarDynamics: {ref("variable", "element", "X")},
    ItemClassification: {
        ref("item", "element", "II"),
        ref("owner_entity", "element", "E"),
    },
    ActionTransition: {
        ref("action", "element", "CA"),
        ref("requires_state[].var", "element", "X"),
        ref("produces[].variable", "element", "X"),
        ref("precedes[]", "element", "CA"),
        ref("deadline_after[]", "element"),
    },
}


@pytest.mark.parametrize("cls", ALL, ids=name_of)
def test_reference_fields_name_every_id_position(cls):
    assert set(reference_fields(cls)) == EXPECTED_REFERENCES.get(cls, set())


def test_id_positions_are_not_reported_twice():
    for cls in ALL:
        fields = reference_fields(cls)
        assert len(fields) == len(set(fields)), cls


def test_references_list_the_ids_a_flow_holds():
    flow = make(ControlFlow, recipient="E-9", via=("E-2", "E-3"))
    assert references(flow) == (
        ("action", "CA-1"),
        ("recipient", "E-9"),
        ("via[]", "E-2"),
        ("via[]", "E-3"),
    )


def test_references_skip_placeholders_in_flows():
    control = make(ControlFlow, via=Placeholder(missing="delivery path"))
    assert references(control) == (("action", "CA-1"), ("recipient", "E-4"))
    information = make(InformationFlow, source=Placeholder(missing="origin"))
    assert references(information) == (("item", "II-1"), ("sink", "E-2"))


def test_variable_subject_is_an_entity_or_the_system():
    assert references(make(Variable, subject="system")) == ()
    assert references(make(Variable, subject="E-3")) == (("subject", "E-3"),)


def test_decision_conditions_reference_beliefs_and_flows():
    condition = MINIMAL[DecisionCondition]
    assert references(DecisionCondition(**condition)) == (
        ("beliefs[].belief", "B-1"),
        ("inputs[].flow", "IF-1"),
    )


def test_control_action_references_its_issuer_tool_and_arguments():
    action = make(
        ControlAction,
        params=(Param(name="a", tool_arg="TA-2"), Param(name="b", tool_arg=None)),
        seeded_from="TL-1",
    )
    assert references(action) == (
        ("issuers[]", "R-1"),
        ("params[].tool_arg", "TA-2"),
        ("seeded_from", "TL-1"),
    )


def test_unresolved_issuer_has_no_reference():
    action = make(ControlAction, issuers=(), confirmed=False)
    assert references(action) == ()


def test_the_input_models_carry_no_references():
    assert reference_fields(AnalysisInput) == ()
    assert reference_fields(ToolCatalog) == ()
    assert reference_fields(Span) == ()


def test_entities_and_actions_are_confirmed_unless_they_say_otherwise():
    assert make(Entity).confirmed is True
    assert make(Entity, confirmed=False).confirmed is False
    assert make(ControlAction).confirmed is True
    assert make(ControlAction, confirmed=False).confirmed is False
    assert make(ControlAction).seeded_from is None


def test_a_control_action_must_state_its_issuer_even_when_unresolved():
    fields = {k: v for k, v in MINIMAL[ControlAction].items() if k != "issuers"}
    with pytest.raises(ValidationError):
        ControlAction(**fields)
    assert ControlAction(**fields, issuers=()).issuers == ()


def test_variable_temporal_scope_defaults_to_none():
    assert make(Variable).temporal_scope is None
    assert make(Variable, temporal_scope="last month").temporal_scope == "last month"


def test_allocations_carry_the_holder_and_share():
    allocation = make(ResponsibilityAllocation, share="backup", holder="E-7")
    assert (allocation.responsibility, allocation.holder, allocation.share) == (
        "R-1",
        "E-7",
        "backup",
    )


def test_a_decision_condition_keeps_values_as_a_sorted_set():
    condition = BeliefCondition(belief="B-1", values=frozenset({"b", "a"}))
    assert condition.model_dump_json() == '{"belief":"B-1","values":["a","b"]}'


# The allowed values of every closed vocabulary.
VOCABULARIES = [
    (SourceDocument, "kind", {"use_case", "supporting", "tool_description"}),
    (ToolCatalog, "completeness", {"complete", "partial"}),
    (ToolCatalog, "source_format", {"mcp", "openapi"}),
    (ToolElement, "kind", {"tool", "tool_arg"}),
    (Value, "kind", {"value", "goal"}),
    (
        RiskDisposition,
        "status",
        {"expressed", "outside_boundary", "not_applicable", "unresolved"},
    ),
    (SystemConstraint, "form", {"prevent", "detect_minimise"}),
    (
        Entity,
        "kind",
        {
            "human",
            "llm_agent",
            "software",
            "external_service",
            "data_store",
            "organization",
        },
    ),
    (ResponsibilityAllocation, "share", {"sole", "shared", "backup"}),
    (
        Belief,
        "category",
        {
            "current_states_and_modes",
            "previous_states",
            "capabilities",
            "dynamic_behaviour",
            "previous_actions",
            "predictions",
            "other_processes",
            "other_controllers",
            "actuators",
            "sensors",
        },
    ),
    (ControlAction, "temporality", {"discrete", "continuous"}),
    (InputCondition, "state", {"received", "not_received", "contains"}),
    (
        LoopConditionAssessment,
        "condition",
        {"goal", "action", "model", "observability"},
    ),
    (
        LoopConditionAssessment,
        "status",
        {"satisfied", "not_satisfied", "not_assessable"},
    ),
    (
        ConstraintActionAssessment,
        "status",
        {"enforced", "no_action", "not_assessable"},
    ),
    (
        CoordinationAssessment,
        "subject_kind",
        {
            "action_function_vulnerability",
            "shared_responsibility",
            "shared_process_model",
            "multi_process",
        },
    ),
    (
        CoordinationAssessment,
        "answer",
        {"consistent", "inconsistent", "not_assessable"},
    ),
]


@pytest.mark.parametrize(
    ("cls", "field", "allowed"),
    VOCABULARIES,
    ids=[f"{cls.__name__}.{field}" for cls, field, _ in VOCABULARIES],
)
def test_closed_vocabularies_accept_only_their_values(cls, field, allowed):
    assert set(get_args(cls.model_fields[field].annotation)) == allowed
    for value in allowed:
        assert getattr(make(cls, **{field: value}), field) == value
    with pytest.raises(ValidationError):
        make(cls, **{field: "invented"})


def test_belief_categories_are_the_ten_of_the_published_list():
    assert len(get_args(BeliefCategory)) == 10


def test_the_source_document_digest_is_the_sha256_of_its_text():
    doc = SourceDocument(id="doc-1", kind="use_case", text="abc")
    assert doc.digest == (
        "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad"
    )
    assert doc.digest == hashlib.sha256(b"abc").hexdigest()


@pytest.mark.parametrize(
    "text",
    ["", "Invoice APPROVED\n", "  padded  ", "caf\u00e9 \u2713"],
    ids=["empty", "case-and-newline", "whitespace", "non-ascii"],
)
def test_the_digest_hashes_the_exact_utf8_text(text):
    doc = SourceDocument(id="d", kind="supporting", text=text)
    assert doc.digest == hashlib.sha256(text.encode("utf-8")).hexdigest()


def test_the_digest_follows_the_text_only():
    base = SourceDocument(id="doc-1", kind="use_case", text="abc")
    same_text = SourceDocument(id="doc-2", kind="supporting", text="abc")
    other_text = SourceDocument(id="doc-1", kind="use_case", text="abd")
    assert base.digest == same_text.digest
    assert base.digest != other_text.digest
    assert len(base.digest) == 64


def test_the_digest_is_not_part_of_the_serialised_document():
    doc = SourceDocument(id="doc-1", kind="use_case", text="abc")
    assert set(doc.model_dump()) == {"id", "kind", "text"}
    assert SourceDocument.model_validate_json(doc.model_dump_json()) == doc


def test_an_analysis_input_defaults_to_no_tools_and_no_supporting_sources():
    item = make(AnalysisInput)
    assert item.tools is None
    assert item.supporting_sources == ()


def test_an_action_scope_keeps_its_promotion_evidence_whole():
    base = {
        "id": "CAS-1",
        "rev": 0,
        "derived_from": (),
        "action": "CA-1",
        "proposed": "outside_scope",
        "scope": "environment_state",
        "reason": "A test can set it up.",
    }
    whole = {"causal_link": "it sets x", "intervention": "play", "observable": "reply"}
    assert ActionScope.model_validate({**base, **whole}).observable == "reply"
    assert ActionScope.model_validate(base).causal_link is None
    with pytest.raises(ValueError, match="all set or all empty"):
        ActionScope.model_validate({**base, "causal_link": "it sets x"})
