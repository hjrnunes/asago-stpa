"""Every stage rejects a statement, name or label whose text is empty or blank."""

import json

import pytest
from s1_helpers import good_stage1
from s2_helpers import good_build, good_review
from s3_helpers import assistant_reply, initial
from s4_helpers import region
from test_s4_validators import problems_of

from asago_stpa.pipeline.schemas.s1 import ExclusionOut
from asago_stpa.pipeline.schemas.s3 import Stage3ProcessModelOutput
from asago_stpa.pipeline.schemas.s4 import FunctionNeedOut
from asago_stpa.pipeline.validators import s1 as s1_rules
from asago_stpa.pipeline.validators import s2 as s2_rules
from asago_stpa.pipeline.validators import s3 as s3_rules
from asago_stpa.pipeline.validators.common import blank_problems
from asago_stpa.pipeline.validators.s2 import Frame as Frame2

BLANKS = ("", "   ", "\n\t")
KNOWN = frozenset(f"SP-{n}" for n in range(1, 15))
RISKS = ("RK-1", "RK-2", "RK-3", "RK-4")


def test_blank_problems_names_each_blank_item_once():
    found = blank_problems("x.text", (("a", "ok"), ("b", " "), ("c", None), ("d", "")))
    assert found == ("x.text: is empty for b, c, d",)
    assert blank_problems("x.text", (("a", "ok"),)) == ()


S1_FIELDS = (
    ("stakeholders", "name", "stakeholders.name"),
    ("values", "description", "values.description"),
    ("losses", "statement", "losses.statement"),
    ("vulnerabilities", "condition", "vulnerabilities.condition"),
    ("system_constraints", "text", "system_constraints.text"),
    ("system_functions", "description", "system_functions.description"),
)


@pytest.mark.parametrize("blank", BLANKS)
@pytest.mark.parametrize(("table", "field", "label"), S1_FIELDS)
def test_stage_one_rejects_blank_statement_text(table, field, label, blank):
    out = good_stage1()
    first = getattr(out, table)[0]
    changed = first.model_copy(update={field: blank})
    bad = out.model_copy(update={table: (changed, *getattr(out, table)[1:])})
    found = s1_rules.problems(bad, KNOWN, RISKS)
    assert any(p.startswith(f"{label}: is empty for {first.temp_id}") for p in found)


def test_stage_one_rejects_a_blank_exclusion_text():
    out = good_stage1()
    exclusion = ExclusionOut(text=" ", reason="out of scope", risk_ids=(), spans=())
    scope = out.scope.model_copy(update={"exclusions": (exclusion,)})
    found = s1_rules.problems(out.model_copy(update={"scope": scope}), KNOWN, RISKS)
    assert "exclusions.text: is empty for 1" in found


def test_stage_one_accepts_filled_text():
    assert s1_rules.text_problems(good_stage1()) == ()


FRAME2 = Frame2(
    spans=KNOWN,
    constraints=frozenset({"SC-1a", "SC-1b", "SC-2a", "SC-3a"}),
    tools={"TL-1": "read_inbox", "TL-2": "send_email", "TL-3": "pay_invoice"},
)


@pytest.mark.parametrize("blank", BLANKS)
def test_stage_two_build_rejects_blank_text(blank):
    out = good_build()
    entity = out.entities[0].model_copy(update={"name": blank})
    resp = out.responsibilities[0].model_copy(update={"text": blank})
    action = out.control_actions[0].model_copy(update={"label": blank})
    found = s2_rules.build_text_problems(
        out.model_copy(
            update={
                "entities": (entity, *out.entities[1:]),
                "responsibilities": (resp, *out.responsibilities[1:]),
                "control_actions": (action, *out.control_actions[1:]),
            }
        )
    )
    assert [p.split(":")[0] for p in found] == [
        "entities.name",
        "responsibilities.text",
        "control_actions.label",
    ]
    assert s2_rules.build_text_problems(out) == ()


def test_stage_two_build_rejects_a_blank_constraint_text():
    out = good_build()
    first = out.responsibility_constraints[0]
    bad = out.model_copy(
        update={
            "responsibility_constraints": (
                first.model_copy(update={"text": " "}),
                *out.responsibility_constraints[1:],
            )
        }
    )
    assert s2_rules.build_text_problems(bad) == (
        f"responsibility_constraints.text: is empty for {first.temp_id}",
    )
    assert any(
        p.startswith("responsibility_constraints.text")
        for p in s2_rules.build_problems(bad, FRAME2)
    )


@pytest.mark.parametrize("blank", BLANKS)
def test_stage_two_review_rejects_blank_text(blank):
    rev = good_review()
    item = rev.information_items[0].model_copy(update={"label": blank})
    note = rev.review_notes[0].model_copy(update={"text": blank})
    bad = rev.model_copy(
        update={
            "information_items": (item, *rev.information_items[1:]),
            "review_notes": (note,),
        }
    )
    assert [p.split(":")[0] for p in s2_rules.review_text_problems(bad)] == [
        "information_items.label",
        "review_notes.text",
    ]
    assert s2_rules.review_text_problems(rev) == ()


def test_stage_two_review_rejects_blank_additions():
    rev = good_review()
    out = good_build()
    add = rev.additions.model_copy(
        update={
            "responsibilities": (
                out.responsibilities[0].model_copy(update={"text": " "}),
            ),
            "responsibility_constraints": (
                out.responsibility_constraints[0].model_copy(update={"text": ""}),
            ),
            "control_actions": (
                out.control_actions[0].model_copy(update={"label": ""}),
            ),
        }
    )
    found = s2_rules.review_text_problems(rev.model_copy(update={"additions": add}))
    assert [p.split(":")[0] for p in found] == [
        "additions.responsibilities.text",
        "additions.responsibility_constraints.text",
        "additions.control_actions.label",
    ]


SPANS = frozenset(s.id for s in initial().spans)
FRAME3 = s3_rules.Frame(
    controller="E-2",
    responsibilities=frozenset({"R-1", "R-2"}),
    flows=frozenset({"IF-1", "IF-2"}),
    spans=SPANS,
    max_variables=12,
    dedup_jaccard=0.9,
)


@pytest.mark.parametrize("blank", BLANKS)
def test_stage_three_rejects_a_blank_freshness_statement(blank):
    text = assistant_reply(initial()).strip("`").removeprefix("json\n")
    body = json.loads(text)
    body["belief_updates"][0]["freshness_claims"] = [
        {
            "statement": blank,
            "update_guarantee": "unknown",
            "update_interval": None,
            "max_observation_age": None,
            "spans": [],
        }
    ]
    out = Stage3ProcessModelOutput.model_validate(body)
    found = s3_rules.process_model_problems(out, FRAME3)
    assert any("freshness_claims.statement: is empty for 1" in p for p in found)


@pytest.mark.parametrize("blank", BLANKS)
def test_stage_three_rejects_a_blank_variable_name(blank):
    text = assistant_reply(initial()).strip("`").removeprefix("json\n")
    body = json.loads(text)
    body["variables"][0]["name"] = blank
    out = Stage3ProcessModelOutput.model_validate(body)
    found = s3_rules.variable_problems(out, FRAME3)
    assert any(p.startswith("variables.name: is empty for") for p in found)


@pytest.mark.parametrize("blank", BLANKS)
def test_stage_four_rejects_a_blank_rationale(blank):
    region_reply = region("provided", vulns=("V-2",)).model_copy(
        update={"rationale": blank}
    )
    need = FunctionNeedOut(
        context=(), function_refs=("F-1",), verdict="needed", rationale=blank
    )
    found = problems_of(region_reply, needs=(need,))
    assert any(p.startswith("regions.rationale: is empty for [") for p in found)
    assert "function_needs.rationale: is empty for [0]" in found


def test_a_blank_review_note_is_named_by_its_place_counted_from_one():
    rev = good_review()
    note = rev.review_notes[0]
    blank = note.model_copy(update={"text": " "})
    bad = rev.model_copy(update={"review_notes": (note, blank, blank)})
    assert s2_rules.review_text_problems(bad) == (
        "review_notes.text: is empty for 2, 3",
    )
    first = rev.model_copy(update={"review_notes": (blank,)})
    assert s2_rules.review_text_problems(first) == (
        "review_notes.text: is empty for 1",
    )
