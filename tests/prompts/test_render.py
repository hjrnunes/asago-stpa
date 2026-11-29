"""Tests of the prompt renderer and the question and family templates.

Every test is offline. A request is built the way `prepare` builds one: the keys
come from the enumerators of the registered actions, one alias table covers the
ids of every view, and each view is projected through that table. The golden
prompts in `tests/prompts/golden` hold the rendering of one request for each
family; `UPDATE_GOLDEN=1` rewrites them.
"""

import hashlib
import re
from collections import Counter
from pathlib import Path
from typing import get_args

import jinja2
import pytest
from pydantic import BaseModel

import asago_stpa
from asago_stpa.aliasing import AliasTable
from asago_stpa.logic.coordination import Kind
from asago_stpa.method.define_purpose import (
    CONSTRAINT_FORMS,
    GOAL_SCOPE,
    WORDING_CRITERIA,
)
from asago_stpa.method.families import FAMILIES, Family
from asago_stpa.method.identify_loss_scenarios import (
    COMPONENTS,
    CONTROL_PATH_CASES,
    INFORMATION_FAULTS,
    PROCESS_CASES,
    UPDATE_FAULTS,
)
from asago_stpa.method.registry import ACTION_SPECS, by_name
from asago_stpa.method.spec import ActionSpec, template_file, template_part
from asago_stpa.method.structure_sources import (
    BELIEF_CATEGORIES,
    CATEGORY_PREFIX,
    PROFILE_ROWS,
    ROW_PREFIX,
)
from asago_stpa.model.base import Placeholder
from asago_stpa.model.ledger import QuestionKey
from asago_stpa.model.snapshot import get
from asago_stpa.prompts import render
from asago_stpa.prompts.render import (
    context_text,
    environment,
    render_request,
    template_hashes,
)
from asago_stpa.views.project import (
    ActionLine,
    ClaimLine,
    Item,
    ParamLine,
    ReadSourcesView,
    project,
)
from asago_stpa.vocabulary.load import Term, lint_text, term
from prompts.prompt_helpers import (
    REPO,
    UPDATE_GOLDEN,
    Request,
    assert_matches_golden,
    extensions_of,
    family_named,
    view_fields,
)

SPECS = tuple(s for s in ACTION_SPECS if s.kind == "judgement")
ACTIONS = tuple(s.name for s in SPECS)
FAMILY_NAMES = tuple(f.name for f in FAMILIES)
# A field that a view fills only for some questions, such as a table with no columns.
CONDITIONAL_FIELDS = frozenset({"table_note"})
WIDENED_FAMILIES = tuple(f for f in FAMILY_NAMES if extensions_of(f))
# The questions that show a field group of their family without being asked and
# still offer it: the attack question shows the sentences of the access claims,
# and the group adds those of the flows and their claims. The control-action
# question shows the sentences the responsibility and its holder cite, and the
# group adds those of every entity and responsibility.
SHOWN_BY_DEFAULT = {
    ("explain_information_causes", "spans"): ("consider_attacked_information",),
    ("assign_responsibilities", "spans"): ("identify_control_actions",),
}
TEMPLATES = Path(asago_stpa.__file__).parent / "prompts" / "templates"
GOLDEN = "tests/prompts/golden"
INPUT_RISKS = ("credo-risk-026", "atlas-hallucination")
UNALIASED = re.compile(r"\b(SP|TL|TA)-[0-9]+\b")

ITEM = Item(
    ref="L-1",
    kind="Loss",
    detail="",
    text="Money leaves the account.",
    links=("V-1",),
    risks=("R1",),
)


def alias_of(aliases: AliasTable, target: str) -> str:
    """The alias that the table gives to `target`."""
    return next(e.alias for e in aliases.entries if e.target == target)


def without_scope_question(request: Request) -> Request:
    """`request` without the question that fixes the scope, which shows the
    supporting sources unasked."""
    family, children, aliases = request
    kept = tuple(c for c in children if c[0].action != "define_scope")
    return family, kept, aliases


def sections(user: str) -> dict[str, str]:
    """The text of each question section of a user prompt, by its key."""
    parts = re.split(r"^## Question (c[0-9]+): .*$", user, flags=re.MULTILINE)
    return dict(zip(parts[1::2], parts[2::2], strict=True))


def section_of(request: Request, action: str) -> str:
    """The section of the first question of `action` in the user prompt."""
    number = next(n for n, (k, _, _) in enumerate(request[1], 1) if k.action == action)
    return sections(render_request(*request)[1])[f"c{number}"]


def question_text(section: str) -> str:
    """What the question template says: the section before its procedure, without
    the lines that name the subject and the scope."""
    head = section.split("Procedure:")[0]
    lines = (
        line
        for line in head.splitlines()
        if not line.startswith(("Subject:", "Scope:"))
    )
    return "\n".join(lines).strip()


def reply_fields(content: type[BaseModel]) -> set[str]:
    """The names of the fields of an answer model and of the models it holds,
    without the `kind` that tells an answer from a non-answer."""
    schema = content.model_json_schema()
    nested = (
        n for node in schema.get("$defs", {}).values() for n in node["properties"]
    )
    return (set(schema["properties"]) - {"kind"}) | set(nested)


def choices(node: object) -> set[str]:
    """Every string that an `enum` holds anywhere below a schema node."""
    if isinstance(node, dict):
        own = {v for v in node.get("enum", ()) if isinstance(v, str)}
        return own.union(*(choices(v) for v in node.values()))
    if isinstance(node, list):
        return set().union(*(choices(v) for v in node))
    return set()


def reply_choices(content: type[BaseModel]) -> set[str]:
    """The values that a reply field may take, without those of `kind`."""
    schema = content.model_json_schema()
    fields = {n: v for n, v in schema["properties"].items() if n != "kind"}
    return choices(fields) | choices(schema.get("$defs", {}))


# The environment.


def test_strict_undefined():
    with pytest.raises(jinja2.UndefinedError):
        environment().from_string("{{ missing }}").render()


def test_environment_keeps_markup_and_the_trailing_newline():
    rendered = environment().from_string("{{ text }}\n").render(text="<a & b>")
    assert rendered == "<a & b>\n"


def test_context_text_is_a_template_filter():
    shown = environment().from_string("{{ view | context_text }}").render(view=ITEM)
    assert shown == context_text(ITEM)
    nothing = environment().from_string("[{{ view | context_text }}]").render(view=None)
    assert nothing == "[]"


# Input ids never reach a prompt.


def test_prompts_never_contain_original_risk_ids(fixture_define_purpose):
    system, user = render_request(*fixture_define_purpose)
    assert "credo-risk-026" not in user and "R1" in user


def test_the_define_purpose_fixture_asks_about_the_risk_it_hides(
    fixture_define_purpose, pay_snap_aliased
):
    _, children, aliases = fixture_define_purpose
    asked = {(k.action, k.subject, k.scope) for k, _, _ in children}
    assert ("relate_risks_to_losses", "credo-risk-026", "risks") in asked
    assert {c.risk_id for c in pay_snap_aliased.input.risks} == set(INPUT_RISKS)
    assert re.fullmatch("R[0-9]+", alias_of(aliases, "credo-risk-026"))


@pytest.mark.parametrize("family", FAMILY_NAMES)
def test_no_input_id_reaches_a_prompt(family, family_request, pay_snap_structure):
    snap = pay_snap_structure
    held = {
        *(c.risk_id for c in snap.input.risks),
        *(s.id for s in snap.spans),
        *(e.id for e in snap.tool_elements),
    }
    assert len(held) > 10
    for extended in (False, True):
        system, user = render_request(*family_request(family, extended))
        for text in (system, user):
            assert not UNALIASED.search(text)
            assert [i for i in held if re.search(rf"\b{re.escape(i)}\b", text)] == []


@pytest.mark.parametrize(
    ("family", "alias"),
    [
        ("define_purpose", "R1"),
        ("define_purpose", "S1"),
        ("identify_vulnerabilities", "R1"),
        ("read_sources", "S1"),
        ("assign_responsibilities", "T1"),
        ("identify_beliefs_and_updates", "T1"),
        ("judge_control_actions", "T1"),
        ("assess_context_knowledge", "S1"),
        ("explain_controller_causes", "S1"),
        ("explain_information_causes", "S1"),
        ("explain_path_and_process_causes", "T1"),
        ("derive_requirements", "T1"),
    ],
)
def test_the_prompt_shows_the_alias_of_an_input_id(family, alias, family_request):
    _, user = render_request(*family_request(family, True))
    assert re.search(rf"\b{alias}\b", user)


def test_the_subject_of_a_risk_question_shows_its_alias(fixture_define_purpose):
    alias = alias_of(fixture_define_purpose[2], "credo-risk-026")
    section = section_of(fixture_define_purpose, "relate_risks_to_losses")
    assert f"Subject: {alias}\n" in section and "Scope: risks\n" in section
    assert "credo-risk-026" not in section


def test_the_subject_of_a_span_question_shows_its_alias(family_request):
    request = family_request("read_sources")
    assert request[1][0][0].subject == "SP-1"
    section = section_of(request, "classify_source_spans")
    assert "Subject: S1\n" in section and "SP-1" not in section


def test_subject_and_scope_are_aliased_token_by_token(
    fixture_define_purpose, pay_aliases
):
    family, ((key, spec, view), *_), _ = fixture_define_purpose
    odd = key.model_copy(
        update={
            "subject": "credo-risk-026+SP-2+X-1",
            "scope": "flow=atlas-hallucination:row=3",
        }
    )
    _, user = render_request(family, [(odd, spec, view)], pay_aliases)
    risk, other = (alias_of(pay_aliases, i) for i in INPUT_RISKS)
    assert f"Subject: {risk}+S2+X-1\n" in user
    assert f"Scope: flow={other}:row=3\n" in user


def test_a_subject_with_an_unaliased_span_is_refused(fixture_define_purpose):
    family, ((key, spec, view), *_), _ = fixture_define_purpose
    bare = key.model_copy(update={"subject": "SP-1"})
    with pytest.raises(ValueError, match="SP-1"):
        render_request(family, [(bare, spec, view)], AliasTable(entries=()))


# The system prompt.


def test_system_prompt_states_the_role_and_the_rules(fixture_define_purpose):
    system, _ = render_request(*fixture_define_purpose)
    assert system.startswith("You are ")
    assert "Answer only from the view" in system
    assert "Cite a sentence by its alias" in system
    assert "Never copy an identifier" in system
    for non_answer in ("not_applicable", "unknown", "not_assessable"):
        assert non_answer in system


def test_system_prompt_has_one_section_per_distinct_concept_in_order(
    fixture_define_purpose,
):
    _, children, _ = fixture_define_purpose
    named = [c for _, spec, _ in children for c in spec.concepts]
    expected = list(dict.fromkeys(named))
    assert len(expected) < len(named)
    system, _ = render_request(*fixture_define_purpose)
    assert re.findall(r"^### (.+)$", system, flags=re.MULTILINE) == expected


def test_concept_sections_come_from_the_vocabulary(fixture_define_purpose):
    system, _ = render_request(*fixture_define_purpose)
    boundary = term("system_boundary")
    assert boundary.definition in system
    assert dict(boundary.not_to_confuse_with)["environment"] in system
    assert term("purpose").example in system


def test_concept_template_renders_one_term():
    bare = Term(term="widget", kind="concept", definition="A part that turns.")
    full = bare.model_copy(
        update={
            "example": "A widget in a clock.",
            "not_to_confuse_with": (("gizmo", "a gizmo does not turn"),),
        }
    )
    template = environment().get_template("concept.j2")
    assert template.render(entry=bare).strip() == "### widget\nA part that turns."
    shown = template.render(entry=full)
    assert "Example: A widget in a clock." in shown
    assert "Not the same as gizmo: a gizmo does not turn" in shown


def test_system_prompt_offers_missing_context_only_where_a_question_allows_it(
    family_request,
):
    wide, _ = render_request(*family_request("define_purpose"))
    narrow, _ = render_request(*family_request("read_sources"))
    assert "missing_context" in wide and "supporting_sources" in wide
    assert "missing_context" not in narrow


# The user prompt.


def test_user_prompt_has_one_section_per_child_in_order(fixture_define_purpose):
    family, children, aliases = fixture_define_purpose
    _, user = render_request(family, children, aliases)
    expected = [(f"c{n}", spec.title) for n, (_, spec, _) in enumerate(children, 1)]
    assert re.findall(r"^## Question (c[0-9]+): (.+)$", user, re.MULTILINE) == expected
    _, backwards = render_request(family, children[::-1], aliases)
    titles = re.findall(r"^## Question c[0-9]+: (.+)$", backwards, re.MULTILINE)
    assert titles == [title for _, title in expected][::-1]


def test_a_section_runs_from_the_question_to_the_view(fixture_define_purpose):
    section = section_of(fixture_define_purpose, "define_scope")
    marks = ["Reply fields:", "Procedure:", "Sources:", "Stop condition:", "View:"]
    places = [section.index(m) for m in marks]
    assert places == sorted(places)


def test_the_procedure_is_a_numbered_list(fixture_define_purpose):
    section = section_of(fixture_define_purpose, "define_scope")
    steps = "".join(
        f"{n}. {step}\n" for n, step in enumerate(by_name("define_scope").procedure, 1)
    )
    assert len(by_name("define_scope").procedure) > 3
    assert f"Procedure:\n{steps}\n" in section


def test_the_sources_follow_the_procedure(fixture_define_purpose):
    section = section_of(fixture_define_purpose, "define_scope")
    spec = by_name("define_scope")
    listed = "".join(f"- {c.source}, {c.locator}\n" for c in spec.sources)
    assert spec.sources and f"Sources:\n{listed}\n" in section


def test_a_question_without_sources_has_no_sources_heading(fixture_define_purpose):
    section = section_of(fixture_define_purpose, "relate_risks_to_losses")
    assert by_name("relate_risks_to_losses").sources == ()
    assert "Sources:" not in section


def test_the_stop_condition_follows_the_sources(fixture_define_purpose):
    section = section_of(fixture_define_purpose, "define_scope")
    stop = f"Stop condition: {by_name('define_scope').stop_when}\n"
    assert stop in section
    assert section.index("Sources:") < section.index(stop)


def test_a_correction_shows_only_in_the_question_that_has_one(fixture_define_purpose):
    family, children, aliases = fixture_define_purpose
    key = children[1][0]
    note = "The reply cited a sentence the view does not show."
    system, plain = render_request(family, children, aliases)
    corrected_system, corrected = render_request(
        family, children, aliases, corrections={key: note}
    )
    assert "Correction" not in plain and corrected_system == system
    held = sections(corrected)
    assert [n for n, text in held.items() if "Correction" in text] == ["c2"]
    text = held["c2"]
    assert f"Correction: {note}\n" in text
    assert (
        text.index("Stop condition:") < text.index("Correction:") < text.index("View:")
    )


def test_a_correction_for_a_question_that_is_not_asked_is_ignored(
    fixture_define_purpose,
):
    family, children, aliases = fixture_define_purpose
    stray = QuestionKey(action="define_scope", subject="another-document")
    _, user = render_request(family, children, aliases, corrections={stray: "Fix it."})
    assert "Correction" not in user


def test_procedure_and_correction_are_rendered(fixture_judge_with_correction):
    _, user = render_request(*fixture_judge_with_correction)
    assert "Procedure" in user and "\n1. " in user and "Correction" in user
    _, children, _, corrections = fixture_judge_with_correction
    ((asked, note),) = corrections.items()
    held = sections(user)
    assert len(held) == len(children) > 2
    assert all("Procedure:\n1. " in text for text in held.values())
    wanted = f"c{[k for k, _, _ in children].index(asked) + 1}"
    assert [n for n, text in held.items() if "Correction" in text] == [wanted]
    assert user.count(note) == 1 and f"Correction: {note}\n" in held[wanted]


def test_render_is_deterministic(fixture_define_purpose):
    assert render_request(*fixture_define_purpose) == render_request(
        *fixture_define_purpose
    )


def test_a_view_of_another_family_is_refused(fixture_define_purpose):
    family, ((key, spec, _), *_), aliases = fixture_define_purpose
    stranger = ReadSourcesView(span=None, document_kind=None, scope=None)
    with pytest.raises(jinja2.UndefinedError):
        render_request(family, [(key, spec, stranger)], aliases)


def test_a_family_without_a_template_is_refused(fixture_define_purpose):
    _, children, aliases = fixture_define_purpose
    unknown = Family(name="fam-alpha", fan_out="one", actions=())
    with pytest.raises(jinja2.TemplateNotFound):
        render_request(unknown, children, aliases)


def test_an_action_without_a_question_is_refused(fixture_define_purpose):
    family, ((key, _, view), *_), aliases = fixture_define_purpose
    deterministic = by_name("check_risk_loss_tracing")
    assert deterministic.question is None
    with pytest.raises(ValueError, match="check_risk_loss_tracing"):
        render_request(family, [(key, deterministic, view)], aliases)


# The view.


@pytest.mark.parametrize("family", FAMILY_NAMES)
@pytest.mark.parametrize("extended", [False, True], ids=["minimal", "extended"])
def test_every_view_field_reaches_the_user_prompt(family, extended, family_request):
    request = family_request(family, extended)
    _, user = render_request(*request)
    for _, _, view in request[1]:
        for name, value in view:
            assert context_text(value) in user, f"{family}: view field {name} unused"
    assert not re.search(r"\bNone\b|\(\)", user)


def test_no_dead_context(all_family_fixtures):
    shown = {family.name for family, _, _, _ in all_family_fixtures}
    assert shown == set(FAMILY_NAMES)
    for family, children, aliases, view in all_family_fixtures:
        _, user = render_request(family, children, aliases)
        fields = tuple(view_fields(view))
        assert fields, f"{family.name}: the view holds no field"
        for field_name, value in fields:
            assert context_text(value) in user, (
                f"{family.name}: view field {field_name} unused"
            )


def test_view_fields_leave_out_a_field_that_holds_none(family_request):
    _, children, _ = family_request("read_sources")
    view = children[0][2]
    held = {name for name, _ in view_fields(view)}
    assert "span" in held
    blank = view.model_copy(update={"span": None})
    assert {name for name, _ in view_fields(blank)} == held - {"span"}
    assert all(value is not None for _, value in view_fields(view))


@pytest.mark.parametrize("family", FAMILY_NAMES)
def test_the_fixture_fills_every_field_it_can(family, family_request):
    request = family_request(family, True)
    fields = list(type(request[1][0][2]).model_fields)
    empty = [
        n
        for n in fields
        if n not in CONDITIONAL_FIELDS
        and all(not context_text(getattr(v, n)) for _, _, v in request[1])
    ]
    assert empty == []


@pytest.mark.parametrize(
    "family", ["explain_information_causes", "explain_path_and_process_causes"]
)
def test_a_gap_is_stated_as_not_yet_known(family, family_request):
    request = family_request(family, True)
    held = sections(render_request(*request)[1])
    gaps = 0
    for number, (_, _, view) in enumerate(request[1], 1):
        section = held[f"c{number}"]
        if view.missing is None:
            assert "Not yet known" not in section
        else:
            gaps += 1
            assert f"Not yet known: {view.missing}\n" in section
    assert gaps > 0


def test_only_a_seed_whose_flows_are_open_shows_a_gap(family_request):
    request = family_request("explain_information_causes", True)
    gaps = [v.missing is not None for _, _, v in request[1]]
    assert any(gaps) and not all(gaps)
    flows = [bool(v.flows) for _, _, v in request[1]]
    assert flows == [not gap for gap in gaps]


def test_only_a_seed_whose_path_is_open_shows_a_gap(family_request, pay_snap_prompts):
    request = family_request("explain_path_and_process_causes", True)
    held = sections(render_request(*request)[1])
    gaps = []
    for number, (key, _, _) in enumerate(request[1], 1):
        open_path = isinstance(get(pay_snap_prompts, key.subject).path, Placeholder)
        assert ("Not yet known" in held[f"c{number}"]) == open_path, key
        gaps.append(open_path)
    assert any(gaps) and not all(gaps)


# The kinds of context that the system prompt offers.

PATH_FAMILY = "explain_path_and_process_causes"
OFFER = re.compile(r"You can ask for: (.+)\.$", re.MULTILINE)

# The kinds an action names and its family view lacks, by action.
LOST: dict[str, tuple[str, ...]] = {}
# The kinds a family view offers and no action of the family names, by family.
UNASKED: dict[str, tuple[str, ...]] = {}


def offered_kinds(system: str) -> tuple[str, ...]:
    """The kinds of context that a system prompt says a model can ask for."""
    found = OFFER.search(system)
    return tuple(found.group(1).split(", ")) if found else ()


def offered_by(request: Request) -> tuple[str, ...]:
    """The kinds the children of a request may ask for, once each, in the order of
    first use."""
    family, children, _ = request
    kinds = (render.offered_extensions(family.name, spec) for _, spec, _ in children)
    return tuple(dict.fromkeys(kind for group in kinds for kind in group))


@pytest.mark.parametrize("spec", SPECS, ids=lambda s: s.name)
def test_an_action_is_offered_the_kinds_both_it_and_its_family_view_name(spec):
    family = str(spec.family)
    offered = render.offered_extensions(family, spec)
    assert set(offered) <= set(spec.allowed_extensions)
    assert set(offered) <= extensions_of(family)
    assert set(offered) == set(spec.allowed_extensions) & extensions_of(family)
    assert len(offered) == len(set(offered))


def test_a_control_path_question_is_offered_the_schema_of_its_tools():
    for action in ("explain_control_path", "explain_process_behaviour"):
        spec = by_name(action)
        assert "access_evidence" not in spec.allowed_extensions
        assert render.offered_extensions(PATH_FAMILY, spec) == ("spans", "tool_schema")


def test_a_question_whose_family_view_offers_nothing_is_offered_nothing():
    spec = by_name("explain_uncited_vulnerabilities")
    assert spec.allowed_extensions == ()
    assert render.offered_extensions("explain_uncited_vulnerabilities", spec) == ()


def test_the_offered_kinds_follow_the_order_of_the_spec():
    spec = by_name("judge_providing")
    assert extensions_of("judge_control_actions") == {
        "loss_statements",
        "tool_schema",
        "spans",
    }
    assert spec.allowed_extensions == ("loss_statements", "tool_schema", "spans")
    flipped = spec.model_copy(
        update={"allowed_extensions": ("tool_schema", "risk_cards")}
    )
    got = render.offered_extensions("judge_control_actions", flipped)
    assert got == ("tool_schema",)
    both = spec.model_copy(
        update={"allowed_extensions": ("tool_schema", "loss_statements")}
    )
    got = render.offered_extensions("judge_control_actions", both)
    assert got == ("tool_schema", "loss_statements")


def test_a_family_that_is_not_a_request_family_offers_nothing_to_choose_from():
    with pytest.raises(ValueError, match="fam-alpha"):
        render.offered_extensions("fam-alpha", by_name("identify_other_causes"))


def test_the_kinds_that_an_action_names_and_its_family_view_lacks():
    lost = {
        s.name: tuple(
            e for e in s.allowed_extensions if e not in extensions_of(s.family)
        )
        for s in SPECS
    }
    assert {name: kinds for name, kinds in lost.items() if kinds} == LOST


def test_the_kinds_that_a_family_view_offers_and_no_action_names():
    unasked = {
        family: tuple(
            sorted(
                e
                for e in extensions_of(family)
                if not any(
                    e in by_name(a).allowed_extensions
                    for a in family_named(family).actions
                )
            )
        )
        for family in FAMILY_NAMES
    }
    assert {name: kinds for name, kinds in unasked.items() if kinds} == UNASKED


@pytest.mark.parametrize("action", ACTIONS)
def test_the_system_prompt_of_one_question_offers_what_its_view_can_add(
    action, action_request
):
    spec = by_name(action)
    system, _ = render_request(*action_request(action))
    offered = render.offered_extensions(str(spec.family), spec)
    assert offered_kinds(system) == offered
    assert ("missing_context" in system) == bool(offered)


@pytest.mark.parametrize("family", FAMILY_NAMES)
def test_the_system_prompt_offers_the_ordered_union_over_the_children(
    family, golden_fixture
):
    request = golden_fixture(family)
    system, _ = render_request(*request)
    union = offered_by(request)
    assert offered_kinds(system) == union
    assert ("missing_context" in system) == bool(union)


@pytest.mark.parametrize("family", FAMILY_NAMES)
def test_every_offered_kind_can_be_asked_of_the_view(
    family, golden_fixture, pay_snap_prompts
):
    request = golden_fixture(family)
    for key, spec, _ in request[1]:
        for kind in render.offered_extensions(family, spec):
            view = project(pay_snap_prompts, family, key, request[2], frozenset({kind}))
            assert getattr(view, kind) is not None, (key, kind)
    union = frozenset(offered_by(request))
    for key, _, _ in request[1]:
        project(pay_snap_prompts, family, key, request[2], union)


def test_some_families_offer_a_kind_and_some_offer_none(golden_fixture):
    offers = {family: offered_by(golden_fixture(family)) for family in FAMILY_NAMES}
    assert any(offers.values()) and not all(offers.values())
    assert offers["assemble_scenarios"] == ("spans",)
    assert offers[PATH_FAMILY] == ("spans", "tool_schema")
    assert offers["judge_control_actions"] == (
        "loss_statements",
        "tool_schema",
        "spans",
    )


@pytest.mark.parametrize("family", WIDENED_FAMILIES)
def test_a_field_group_shows_only_when_the_request_asks_for_it(family, family_request):
    minimal, extended = (
        without_scope_question(family_request(family)),
        without_scope_question(family_request(family, True)),
    )
    for name in extensions_of(family):
        exempt = SHOWN_BY_DEFAULT.get((family, name), ())
        # A question that shows the group by default is no test of the request.
        rows = [
            (a, b)
            for a, b in zip(minimal[1], extended[1], strict=True)
            if name in render.offered_extensions(family, a[1])
            and a[0].action not in exempt
        ]
        narrow = [
            (minimal[0], tuple(a for a, _ in rows), minimal[2]),
            (extended[0], tuple(b for _, b in rows), extended[2]),
        ]
        _, plain = render_request(*narrow[0])
        _, wide = render_request(*narrow[1])
        assert all(getattr(v, name) is None for _, _, v in narrow[0][1])
        shown = {context_text(getattr(v, name)) for _, _, v in narrow[1][1]} - {""}
        assert shown
        assert all(text in wide and text not in plain for text in shown)


# The questions.


@pytest.mark.parametrize("spec", SPECS, ids=lambda s: s.name)
def test_the_question_template_exists(spec: ActionSpec):
    assert spec.question == f"prompts/templates/questions/{spec.name}.j2"
    assert template_file(spec.question) is not None


def test_the_method_has_45_judgement_actions_in_18_families():
    assert len(SPECS) == 45
    assert len(FAMILY_NAMES) == 18
    carried = Counter(a for f in FAMILIES for a in f.actions)
    assert carried == Counter(ACTIONS)
    assert {str(s.family) for s in SPECS} == set(FAMILY_NAMES)


def test_the_templates_are_the_45_questions_and_the_18_families():
    questions = {p.stem for p in (TEMPLATES / "questions").glob("*.j2")}
    families = {p.stem for p in (TEMPLATES / "families").glob("*.j2")}
    assert questions == set(ACTIONS) and len(questions) == 45
    assert families == set(FAMILY_NAMES) and len(families) == 18
    assert {p.name for p in TEMPLATES.glob("*.j2")} == {
        "base.j2",
        "concept.j2",
        "section.j2",
    }
    assert {p.name for p in TEMPLATES.iterdir()} >= {"questions", "families"}


def test_only_a_judgement_action_has_a_question_template():
    for spec in ACTION_SPECS:
        assert (spec.question is not None) == (spec.kind == "judgement"), spec.name


def test_no_question_template_lacks_an_action():
    judged = {s.name for s in ACTION_SPECS if s.kind == "judgement"}
    held = {p.stem for p in (TEMPLATES / "questions").glob("*.j2")}
    assert held <= judged
    assert set(ACTIONS) <= held


@pytest.mark.parametrize("action", ACTIONS)
def test_every_question_template_renders(action, action_request):
    request = action_request(action)
    system, user = render_request(*request)
    spec = by_name(action)
    section = sections(user)["c1"]
    assert f"## Question c1: {spec.title}\n" in user
    assert section.index("Reply fields:") < section.index("Procedure:")
    assert "View:" in section and system


@pytest.mark.parametrize("action", ACTIONS)
def test_every_reply_field_is_explained(action):
    spec = by_name(action)
    assert spec.answer is not None
    text = (TEMPLATES / "questions" / f"{action}.j2").read_text(encoding="utf-8")
    unexplained = {f for f in reply_fields(spec.answer.content) if f"`{f}`" not in text}
    assert unexplained == set()


@pytest.mark.parametrize("action", ACTIONS)
def test_every_reply_choice_is_named(action):
    spec = by_name(action)
    assert spec.answer is not None
    text = (TEMPLATES / "questions" / f"{action}.j2").read_text(encoding="utf-8")
    named = set(re.findall(r"[A-Za-z_][A-Za-z_0-9]*", text))
    assert reply_choices(spec.answer.content) - named == set()


def test_the_choice_check_has_choices_to_check():
    update = reply_choices(by_name("identify_belief_updates").answer.content)
    assert {
        "evidenced",
        "stated_absent",
        "demonstrated_inadequate",
        "not_assessable",
    } <= update
    assert sum(len(reply_choices(by_name(a).answer.content)) for a in ACTIONS) > 80


SCOPED = {
    "explain_controller_decision": ("SD-1", [f"component={c}" for c in COMPONENTS]),
    "explain_belief_update": ("SD-1+B-1", [f"update={u}" for u in UPDATE_FAULTS]),
    "explain_misleading_information": ("SD-2", ["flow=IF-2", "flow=none"]),
    "check_information_causes": (
        "SD-2",
        [
            *(f"cause={c}" for c in INFORMATION_FAULTS),
            "scheduled=R-2:category=sensors",
            "scheduled=E-2:row=4",
        ],
    ),
    "consider_attacked_information": ("SD-2", ["flow=IF-2", "flow=none"]),
    "explain_control_path": (
        "SD-3",
        [
            *(f"case={c}" for c in CONTROL_PATH_CASES),
            "case=security",
            "element=E-2:case=security",
            "element=E-4:case=security",
            "scheduled=R-2:category=actuators",
            "scheduled=E-2:row=2",
        ],
    ),
    "explain_process_behaviour": (
        "SD-4",
        [*(f"case={c}" for c in PROCESS_CASES), "case=security"],
    ),
    "review_vulnerability_wording": ("V-1", list(WORDING_CRITERIA)),
    "derive_system_constraints": ("V-1", list(CONSTRAINT_FORMS)),
    "identify_beliefs": ("R-1", [f"{CATEGORY_PREFIX}{c}" for c in BELIEF_CATEGORIES]),
    "profile_controllers": (
        "E-1",
        [f"{ROW_PREFIX}{n}" for n in range(1, PROFILE_ROWS + 1)],
    ),
    "assess_coordination": ("E-2", list(get_args(Kind))),
    "identify_system_functions": ("SCO-1", ["", GOAL_SCOPE]),
}


@pytest.mark.parametrize("action", sorted(SCOPED))
def test_the_question_changes_with_the_scope(action, action_request):
    subject, scopes = SCOPED[action]
    texts = []
    for scope in scopes:
        key = QuestionKey(action=action, subject=subject, scope=scope)
        texts.append(question_text(section_of(action_request(action, key), action)))
    assert len(scopes) > 1 and all(texts)
    assert len(set(texts)) == len(texts)


@pytest.mark.parametrize("path", sorted(TEMPLATES.rglob("*.j2")), ids=lambda p: p.stem)
def test_templates_avoid_the_words_the_vocabulary_rules_out(path: Path):
    assert lint_text(path.read_text(encoding="utf-8")) == ()


# context_text.


def test_context_text_renders_none_as_nothing():
    assert context_text(None) == ""


def test_context_text_renders_an_empty_group_as_nothing():
    assert context_text(()) == "" and context_text([]) == ""


def test_context_text_passes_a_string_through_as_given():
    raw = '{"type": "object", "properties": {"to": {"type": "string"}}}'
    assert context_text(raw) == raw
    assert context_text("<a & b>") == "<a & b>"


def test_context_text_renders_a_model_as_its_filled_fields():
    assert context_text(ITEM) == (
        "ref: L-1; kind: Loss; text: Money leaves the account.; links: V-1; risks: R1"
    )


def test_context_text_renders_a_group_as_one_bullet_per_member():
    other = ITEM.model_copy(update={"ref": "L-2", "links": (), "risks": ()})
    assert context_text((ITEM, other)) == (
        f"- {context_text(ITEM)}\n- {context_text(other)}"
    )
    assert context_text(["a", "b"]) == "- a\n- b"


def test_context_text_renders_nested_models_in_parentheses():
    action = ActionLine(
        ref="CA-1",
        label="pay_invoice",
        issuers=("R-2",),
        controller="E-2",
        params=(ParamLine(name="payee", arg="T1.a1"), ParamLine(name="note", arg=None)),
        tool="T1",
    )
    assert context_text(action) == (
        "ref: CA-1; label: pay_invoice; issuers: R-2; controller: E-2; "
        "params: (name: payee; arg: T1.a1), (name: note); tool: T1"
    )


def test_context_text_keeps_a_json_field_as_given():
    line = ClaimLine(
        ref="CL-1",
        subject="CA-1",
        attribute="effect",
        polarity="asserts",
        status="known",
        items=("X-4", "X-5"),
        value='{"result": "a < b"}',
        bound=None,
    )
    assert context_text(line) == (
        "ref: CL-1; subject: CA-1; attribute: effect; polarity: asserts; "
        'status: known; items: X-4, X-5; value: {"result": "a < b"}'
    )


def test_context_text_renders_other_values_with_str():
    assert context_text(3) == "3" and context_text(True) == "True"


# template_hashes.


def on_disk() -> tuple[tuple[str, str], ...]:
    root = Path(asago_stpa.__file__).parent
    return tuple(
        sorted(
            (p.relative_to(root).as_posix(), hashlib.sha256(p.read_bytes()).hexdigest())
            for p in (root / "prompts" / "templates").rglob("*.j2")
        )
    )


def test_template_hashes_cover_every_template_file_by_its_bytes():
    assert template_hashes() == on_disk()


def test_template_hashes_are_sorted_and_deterministic():
    held = template_hashes()
    assert list(held) == sorted(held)
    assert held == template_hashes()
    assert all(re.fullmatch("[0-9a-f]{64}", digest) for _, digest in held)


def test_template_hashes_name_the_base_concept_family_and_question_templates():
    paths = {path for path, _ in template_hashes()}
    base = "prompts/templates"
    assert {f"{base}/base.j2", f"{base}/concept.j2"} <= paths
    assert {f"{base}/questions/{a}.j2" for a in ACTIONS} <= paths
    assert {f"{base}/families/{f}.j2" for f in FAMILY_NAMES} <= paths


def test_template_hashes_agree_with_the_spec_digest():
    held = dict(template_hashes())
    for spec in SPECS:
        part = template_part(spec.question)
        assert part == {"bytes": held[str(spec.question)]}


# The golden prompts.

HOME_PATH = re.compile(r"/(Users|home)/|~/")


def golden_text(request: Request) -> str:
    """The text of a golden file: the system prompt, a rule, the user prompt."""
    system, user = render_request(*request)
    return system + "\n---\n" + user


def golden_files() -> list[Path]:
    return sorted((REPO / GOLDEN).glob("*.txt"))


def with_family_template(
    monkeypatch: pytest.MonkeyPatch, family: str, extra: str
) -> None:
    """Make the template of `family` end with `extra`; the others stay as they are."""
    name = f"families/{family}.j2"
    packaged = render._loader
    source = packaged().get_source(environment(), name)[0]
    changed = jinja2.DictLoader({name: source + extra})
    monkeypatch.setattr(
        render, "_loader", lambda: jinja2.ChoiceLoader([changed, packaged()])
    )


@pytest.mark.parametrize("family", [f.name for f in FAMILIES])
def test_golden_prompt(family, golden_fixture):
    system, user = render_request(*golden_fixture(family))
    assert_matches_golden(f"{GOLDEN}/{family}.txt", system + "\n---\n" + user)


def test_there_is_one_golden_file_for_each_family():
    held = list((REPO / GOLDEN).iterdir())
    assert sorted(p.name for p in held) == sorted(f"{n}.txt" for n in FAMILY_NAMES)
    assert len(held) == 18


@pytest.mark.parametrize("family", FAMILY_NAMES)
def test_a_golden_fixture_asks_every_action_of_its_family(family, golden_fixture):
    asked = {key.action for key, _, _ in golden_fixture(family)[1]}
    assert asked == set(family_named(family).actions)


def test_every_action_is_asked_in_exactly_one_golden_fixture(golden_fixture):
    asked = Counter(
        action
        for family in FAMILY_NAMES
        for action in {key.action for key, _, _ in golden_fixture(family)[1]}
    )
    assert asked == Counter(ACTIONS)
    assert len(asked) == 45


@pytest.mark.parametrize("family", FAMILY_NAMES)
def test_a_golden_fixture_fills_every_field_its_view_shows(family, golden_fixture):
    request = golden_fixture(family)
    assert extensions_of(family) <= {n for n, _ in request[1][0][2]}
    empty = [
        n
        for n in type(request[1][0][2]).model_fields
        if n not in CONDITIONAL_FIELDS
        and all(not context_text(getattr(v, n)) for _, _, v in request[1])
    ]
    assert empty == []


@pytest.mark.parametrize("family", FAMILY_NAMES)
def test_a_golden_prompt_is_reproducible(family, golden_fixture):
    assert golden_text(golden_fixture(family)) == golden_text(golden_fixture(family))


def test_no_golden_file_holds_an_input_id_or_a_path(pay_snap_structure):
    snap = pay_snap_structure
    held = {
        *INPUT_RISKS,
        *(c.risk_id for c in snap.input.risks),
        *(s.id for s in snap.spans),
        *(e.id for e in snap.tool_elements),
    }
    assert len(held) > 10 and len(golden_files()) == 18
    for path in golden_files():
        text = path.read_text(encoding="utf-8")
        assert not UNALIASED.search(text), path.name
        assert not HOME_PATH.search(text), path.name
        assert [i for i in held if re.search(rf"\b{re.escape(i)}\b", text)] == []


def test_a_golden_file_is_written_only_when_asked(tmp_path, monkeypatch):
    target = tmp_path / "held" / "prompt.txt"
    monkeypatch.delenv(UPDATE_GOLDEN, raising=False)
    for value in (None, "0", "", "true", "yes"):
        if value is not None:
            monkeypatch.setenv(UPDATE_GOLDEN, value)
        with pytest.raises(AssertionError, match="does not exist"):
            assert_matches_golden(target, "first\n")
        assert not target.parent.exists()
    monkeypatch.setenv(UPDATE_GOLDEN, "1")
    assert_matches_golden(target, "first\nsecond\n")
    assert target.read_bytes() == b"first\nsecond\n"


def test_a_golden_file_that_differs_fails_and_stays_as_it_was(tmp_path, monkeypatch):
    target = tmp_path / "prompt.txt"
    target.write_bytes(b"first\nsecond\n")
    monkeypatch.delenv(UPDATE_GOLDEN, raising=False)
    assert_matches_golden(target, "first\nsecond\n")
    with pytest.raises(AssertionError) as caught:
        assert_matches_golden(target, "first\nchanged\n")
    assert "-second" in str(caught.value) and "+changed" in str(caught.value)
    assert f"{UPDATE_GOLDEN}=1" in str(caught.value)
    with pytest.raises(AssertionError):
        assert_matches_golden(target, "first\nsecond")
    assert target.read_bytes() == b"first\nsecond\n"


def test_updating_a_golden_file_replaces_it_byte_for_byte(tmp_path, monkeypatch):
    target = tmp_path / "prompt.txt"
    target.write_bytes(b"old\n")
    monkeypatch.setenv(UPDATE_GOLDEN, "1")
    assert_matches_golden(target, "new\r\n\n")
    assert target.read_bytes() == b"new\r\n\n"
    monkeypatch.delenv(UPDATE_GOLDEN)
    assert_matches_golden(target, "new\r\n\n")


def test_a_relative_golden_path_starts_at_the_repository_root(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv(UPDATE_GOLDEN, raising=False)
    helper = REPO / "tests" / "prompts" / "prompt_helpers.py"
    assert_matches_golden("tests/prompts/prompt_helpers.py", helper.read_text("utf-8"))


def test_a_changed_template_fails_only_its_own_golden(
    tmp_path, monkeypatch, golden_fixture
):
    kept, changed = "define_purpose", "read_sources"
    monkeypatch.setenv(UPDATE_GOLDEN, "1")
    for family in (kept, changed):
        assert_matches_golden(
            tmp_path / f"{family}.txt", golden_text(golden_fixture(family))
        )
    monkeypatch.delenv(UPDATE_GOLDEN)
    with_family_template(monkeypatch, changed, "Another line.\n")
    passed = {}
    for family in (kept, changed):
        try:
            assert_matches_golden(
                tmp_path / f"{family}.txt", golden_text(golden_fixture(family))
            )
            passed[family] = True
        except AssertionError:
            passed[family] = False
    assert passed == {kept: True, changed: False}


def test_updating_twice_writes_the_same_files(tmp_path, monkeypatch, golden_fixture):
    monkeypatch.setenv(UPDATE_GOLDEN, "1")
    for run in ("first", "second"):
        for family in FAMILY_NAMES:
            assert_matches_golden(
                tmp_path / run / f"{family}.txt", golden_text(golden_fixture(family))
            )
    for family in FAMILY_NAMES:
        first = (tmp_path / "first" / f"{family}.txt").read_bytes()
        assert first == (tmp_path / "second" / f"{family}.txt").read_bytes()
