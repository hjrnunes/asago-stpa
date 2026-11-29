"""Tests of `prepare`: the request that one judgement work item becomes.

A request is built the way the prompt tests build one: the keys come from the
questions of the work item, one alias table covers the ids of every view, and each
view is projected through that table and widened with the kinds of context the
question's model asked for. `prepare` adds the reply schema, the harness metadata
and the identity of the request.
"""

import hashlib
import json
import re

import pytest
from core_helpers import (
    case_tools,
    flat_of,
    planned,
    submission,
    three_replies,
    use_spec,
)
from method.structure_inputs import catalog_of
from prompts.prompt_helpers import (
    build_request,
    extra_keys,
    family_named,
    keys_of,
    merged,
)

from asago_stpa.aliasing import AliasTable, build_alias_table
from asago_stpa.core import (
    MISSING_CONTEXT,
    PreparedRequest,
    WorkItem,
    apply,
    compile_submission,
    pending_work,
    prepare,
)
from asago_stpa.inputs.tools import load_catalog, tool_elements
from asago_stpa.ledger.generate import questions_for, sync_ledger
from asago_stpa.method.registry import ACTION_SPECS, by_name
from asago_stpa.model.ledger import Budgets, QuestionKey
from asago_stpa.model.snapshot import Snapshot, get, with_added
from asago_stpa.prompts.render import offered_extensions, render_request
from asago_stpa.replies.schema import portable_problems, reply_schema
from asago_stpa.views.project import project, view_ids

BUDGETS = Budgets()
CONTEXT_KEY = QuestionKey(action="select_context_variables", subject="CA-1", scope="")
SECOND_KEY = QuestionKey(action="select_context_variables", subject="CA-2", scope="")
PATH_KEY = QuestionKey(action="trace_control_paths", subject="CA-1", scope="")
JUDGE = "judge_control_actions"
PATHS = "identify_beliefs_and_updates"
TOOL_SCHEMA = "Schemas of the tools:"
LOSSES = "Losses that the vulnerabilities lead to:"
HEX_16 = re.compile(r"[0-9a-f]{16}")
INPUT_RISKS = ("credo-risk-026", "atlas-hallucination")
UNALIASED = re.compile(r"\b(SP|TL|TA)-[0-9]+\b")
JUDGEMENTS = tuple(spec.name for spec in ACTION_SPECS if spec.kind == "judgement")
FAMILIES_WITHOUT_PATHS = tuple(
    name
    for name in dict.fromkeys(str(by_name(a).family) for a in JUDGEMENTS)
    if name != PATHS
)


def first_judgement(snap: Snapshot) -> WorkItem:
    """The first judgement item of the pending work of `snap`."""
    items = [item for item in pending_work(snap, BUDGETS) if item.kind == "judgement"]
    assert items, "the snapshot has no judgement work"
    return items[0]


def judgement(family: str, *keys: QuestionKey) -> WorkItem:
    """The judgement item that asks `keys` in one request of `family`."""
    return WorkItem(kind="judgement", action=None, family=family, children=keys)


def holding(snap: Snapshot, *keys: QuestionKey) -> Snapshot:
    """`snap` with the question of each key its ledger lacks, as the ledger
    generates it. Raises when no action enumerates a key."""
    held = {q.key for q in snap.questions}
    new = tuple(
        q
        for action in dict.fromkeys(key.action for key in keys)
        for q in questions_for(snap, by_name(action))
        if q.key in keys and q.key not in held
    )
    assert held | {q.key for q in new} >= set(keys), "no action enumerates a key"
    return snap.model_copy(update={"questions": (*snap.questions, *new)})


def changed(snap: Snapshot, key: QuestionKey, **fields: object) -> Snapshot:
    """`snap` with `fields` set on the question of `key`, which it must hold."""
    assert any(q.key == key for q in snap.questions), f"no question {key.text()}"
    rows = tuple(
        q.model_copy(update=fields) if q.key == key else q for q in snap.questions
    )
    return snap.model_copy(update={"questions": rows})


def section(user: str, number: int) -> str:
    """The text of the question section `c<number>` of a user prompt."""
    parts = re.split(r"^## Question (c[0-9]+): .*$", user, flags=re.MULTILINE)
    return dict(zip(parts[1::2], parts[2::2], strict=True))[f"c{number}"]


def wire(prepared: PreparedRequest, number: int) -> dict:
    """The reply schema of child `c<number>`."""
    return prepared.reply_schema["properties"]["children"]["properties"][f"c{number}"]


def expected_id(p: PreparedRequest) -> str:
    """The first 16 hex digits of the sha256 of the canonical JSON of the family,
    the keys of the children, the extensions, the attempt and the base revision."""
    parts = {
        "family": p.family,
        "children": [key.text() for key in p.children],
        "extensions": sorted(p.extensions),
        "attempt": p.attempt,
        "base_rev": p.base_rev,
    }
    text = json.dumps(parts, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(text.encode()).hexdigest()[:16]


# What the work items of the shared snapshots hold.


def test_the_structure_fixture_has_judgement_work_and_no_deterministic_work(
    pay_snap_structure,
):
    items = pending_work(pay_snap_structure, BUDGETS)
    assert {item.kind for item in items} == {"judgement"}
    first = first_judgement(pay_snap_structure)
    assert first.family == "define_purpose"
    assert [key.text() for key in first.children] == ["define_scope|doc-use-case|"]


def test_the_missing_context_fixture_asks_for_the_tool_schema_once(
    pay_snap_missing_tool_schema,
):
    snap = pay_snap_missing_tool_schema
    first = first_judgement(snap)
    assert first.family == JUDGE
    assert first.children == (CONTEXT_KEY,)
    (question,) = (q for q in snap.questions if q.key == CONTEXT_KEY)
    assert question.reason == f"{MISSING_CONTEXT}tool_schema"
    assert question.status == "open"
    assert "tool_schema" in offered_extensions(JUDGE, by_name(CONTEXT_KEY.action))


# The request of a first work item: deterministic, harness metadata apart.


def test_harness_metadata_does_not_change_the_request(pay_snap_structure):
    w = first_judgement(pay_snap_structure)
    p = prepare(pay_snap_structure, w)
    bare = p.model_copy(update={"child_info": ()})
    assert (p.rendered().prompt_hash, p.rendered().schema_hash) == (
        bare.rendered().prompt_hash,
        bare.rendered().schema_hash,
    )
    assert p.rendered().alias_labels and p.child_info


def test_the_labels_of_the_aliases_are_no_part_of_the_hashes(pay_snap_structure):
    p = prepare(pay_snap_structure, first_judgement(pay_snap_structure))
    plain = tuple(e.model_copy(update={"label": ""}) for e in p.aliases.entries)
    assert plain != p.aliases.entries
    bare = p.model_copy(update={"aliases": AliasTable(entries=plain)})
    assert bare.rendered().alias_labels != p.rendered().alias_labels
    assert bare.rendered().prompt_hash == p.rendered().prompt_hash
    assert bare.rendered().schema_hash == p.rendered().schema_hash


def test_prepare_is_deterministic(pay_snap_structure):
    work = first_judgement(pay_snap_structure)
    p = prepare(pay_snap_structure, work)
    assert p == prepare(pay_snap_structure, work)
    assert HEX_16.fullmatch(p.request_id)
    assert re.search(r"^1\. ", p.user, re.MULTILINE)
    assert "Procedure" in p.user


def test_prepare_widens_after_missing_context(pay_snap_missing_tool_schema):
    snap = pay_snap_missing_tool_schema
    w = first_judgement(snap)
    p = prepare(snap, w)
    assert p.extensions == frozenset({"tool_schema"})
    plain = prepare(changed(snap, CONTEXT_KEY, reason=None), w)
    assert plain.extensions == frozenset()
    assert TOOL_SCHEMA in p.user
    assert TOOL_SCHEMA not in plain.user
    assert p.prompt_hash != plain.prompt_hash
    assert p.request_id != plain.request_id


# The shape of the request.


@pytest.mark.parametrize("which", [0, -1], ids=["one child", "six children"])
def test_the_reply_schema_keys_follow_the_children(pay_snap_structure, which):
    items = [i for i in pending_work(pay_snap_structure, BUDGETS) if i.family]
    work = items[which]
    assert len(items) == 2
    p = prepare(pay_snap_structure, work)
    names = [f"c{n}" for n in range(1, len(work.children) + 1)]
    assert len(names) == (1 if which == 0 else 6)
    children = p.reply_schema["properties"]["children"]
    assert list(children["properties"]) == names
    assert children["required"] == names
    assert [info.child for info in p.child_info] == names
    assert p.children == work.children
    assert tuple(info.key for info in p.child_info) == work.children
    assert all(re.search(rf"^## Question {n}: ", p.user, re.M) for n in names)


def test_the_request_names_the_family_and_the_revision(pay_snap_structure):
    work = first_judgement(pay_snap_structure)
    p = prepare(pay_snap_structure, work)
    assert p.family == work.family
    assert p.base_rev == pay_snap_structure.rev
    later = pay_snap_structure.model_copy(update={"rev": pay_snap_structure.rev + 3})
    assert prepare(later, work).base_rev == pay_snap_structure.rev + 3


def test_the_request_id_follows_its_formula(pay_snap_structure):
    work = first_judgement(pay_snap_structure)
    p = prepare(pay_snap_structure, work)
    assert p.request_id == expected_id(p)


def test_every_part_of_the_request_id_changes_it(pay_snap_missing_tool_schema):
    snap = pay_snap_missing_tool_schema
    work = first_judgement(snap)
    requests = {
        "base": prepare(snap, work),
        "revision": prepare(snap.model_copy(update={"rev": snap.rev + 1}), work),
        "attempt": prepare(changed(snap, CONTEXT_KEY, attempts=1), work),
        "extensions": prepare(changed(snap, CONTEXT_KEY, reason=None), work),
        "children": prepare(snap, judgement(JUDGE, CONTEXT_KEY, SECOND_KEY)),
    }
    assert len({p.request_id for p in requests.values()}) == len(requests)
    for name, p in requests.items():
        assert p.request_id == expected_id(p), name


def test_the_prompt_hash_digests_the_two_prompts(pay_snap_structure):
    p = prepare(pay_snap_structure, first_judgement(pay_snap_structure))
    text = json.dumps([p.system, p.user], separators=(",", ":"))
    assert p.prompt_hash == hashlib.sha256(text.encode()).hexdigest()
    assert p.system and p.user


def test_the_attempt_is_the_largest_of_the_children(pay_snap_structure):
    snap = pay_snap_structure
    work = pending_work(snap, BUDGETS)[-1]
    assert len(work.children) == 6
    assert prepare(snap, work).attempt == 0
    for key, attempts in zip(work.children, (1, 3, 2), strict=False):
        snap = changed(snap, key, attempts=attempts)
    assert prepare(snap, work).attempt == 3


def test_the_attempt_of_a_single_child_is_its_own(pay_snap_missing_tool_schema):
    snap = changed(pay_snap_missing_tool_schema, CONTEXT_KEY, attempts=2)
    assert prepare(snap, first_judgement(snap)).attempt == 2


def test_a_child_with_a_correction_shows_it_in_its_own_section(
    pay_snap_missing_tool_schema,
):
    text = "The reply named a variable that the view does not show."
    snap = changed(pay_snap_missing_tool_schema, SECOND_KEY, correction=text)
    p = prepare(snap, judgement(JUDGE, CONTEXT_KEY, SECOND_KEY))
    assert f"Correction: {text}" in section(p.user, 2)
    assert "Correction" not in section(p.user, 1)
    assert p.user.count("Correction") == 1
    plain = prepare(snap, judgement(JUDGE, CONTEXT_KEY))
    assert "Correction" not in plain.user


def test_a_question_without_a_correction_renders_none(pay_snap_missing_tool_schema):
    snap = changed(pay_snap_missing_tool_schema, CONTEXT_KEY, correction="")
    assert "Correction" not in prepare(snap, first_judgement(snap)).user


# The kinds of context a child gets.


@pytest.mark.parametrize(
    ("reason", "kinds"),
    [
        ("missing_context:tool_schema", {"tool_schema"}),
        ("missing_context:tool_schema (asked twice)", {"tool_schema"}),
        ("missing_context:loss_statements", {"loss_statements"}),
        ("missing_context:access_evidence", set()),
        ("missing_context:no_such_kind", set()),
        ("missing_context:", set()),
        ("deferred by the pass budget", set()),
        ("tool_schema", set()),
        (None, set()),
    ],
)
def test_the_reason_of_a_question_names_the_kinds_its_view_gets(
    reason, kinds, pay_snap_missing_tool_schema
):
    snap = changed(pay_snap_missing_tool_schema, CONTEXT_KEY, reason=reason)
    p = prepare(snap, judgement(JUDGE, CONTEXT_KEY))
    assert p.extensions == frozenset(kinds)
    assert (TOOL_SCHEMA in p.user) == ("tool_schema" in kinds)
    assert (LOSSES in p.user) == ("loss_statements" in kinds)


def test_a_kind_the_family_cannot_serve_changes_nothing(pay_snap_missing_tool_schema):
    snap = pay_snap_missing_tool_schema
    asked = changed(snap, CONTEXT_KEY, reason=f"{MISSING_CONTEXT}access_evidence")
    one = prepare(asked, judgement(JUDGE, CONTEXT_KEY))
    none = prepare(
        changed(snap, CONTEXT_KEY, reason=None), judgement(JUDGE, CONTEXT_KEY)
    )
    assert (one.system, one.user, one.reply_schema) == (
        none.system,
        none.user,
        none.reply_schema,
    )
    assert one.extensions == frozenset()


def test_each_child_is_widened_with_what_its_own_question_asked_for(
    pay_snap_missing_tool_schema,
):
    snap = changed(
        pay_snap_missing_tool_schema,
        SECOND_KEY,
        reason=f"{MISSING_CONTEXT}loss_statements",
    )
    p = prepare(snap, judgement(JUDGE, CONTEXT_KEY, SECOND_KEY))
    assert p.extensions == frozenset({"loss_statements", "tool_schema"})
    assert json.loads(p.model_dump_json())["extensions"] == [
        "loss_statements",
        "tool_schema",
    ]
    assert TOOL_SCHEMA in section(p.user, 1)
    assert LOSSES not in section(p.user, 1)
    assert LOSSES in section(p.user, 2)


def test_each_child_reports_the_kinds_its_own_view_was_widened_with(
    pay_snap_missing_tool_schema,
):
    snap = changed(
        pay_snap_missing_tool_schema,
        SECOND_KEY,
        reason=f"{MISSING_CONTEXT}loss_statements",
    )
    p = prepare(snap, judgement(JUDGE, CONTEXT_KEY, SECOND_KEY))
    assert [info.widened for info in p.child_info] == [
        ("tool_schema",),
        ("loss_statements",),
    ]
    assert p.rendered().child_info == p.child_info


def test_a_child_whose_question_asked_for_nothing_reports_no_kind(
    pay_snap_missing_tool_schema,
):
    snap = changed(pay_snap_missing_tool_schema, CONTEXT_KEY, reason=None)
    p = prepare(snap, judgement(JUDGE, CONTEXT_KEY, SECOND_KEY))
    assert [info.widened for info in p.child_info] == [(), ()]
    assert TOOL_SCHEMA not in section(p.user, 2)


def test_the_views_of_a_request_follow_the_prompt_helpers(
    pay_snap_missing_tool_schema,
):
    snap = pay_snap_missing_tool_schema
    p = prepare(snap, judgement(JUDGE, CONTEXT_KEY, SECOND_KEY))
    keys = (CONTEXT_KEY, SECOND_KEY)
    wider = frozenset({"tool_schema"})
    refs = merged(
        view_ids(snap, JUDGE, k, wider if k == CONTEXT_KEY else frozenset())
        for k in keys
    )
    aliases = build_alias_table(snap, refs)
    children = tuple(
        (
            k,
            by_name(k.action),
            project(
                snap, JUDGE, k, aliases, wider if k == CONTEXT_KEY else frozenset()
            ),
        )
        for k in keys
    )
    assert p.aliases == aliases
    assert (p.system, p.user) == render_request(family_named(JUDGE), children, aliases)


@pytest.mark.parametrize("name", FAMILIES_WITHOUT_PATHS)
def test_a_request_of_each_family_is_the_one_the_prompt_helpers_build(
    name, pay_snap_prompts
):
    snap = pay_snap_prompts
    keys = (
        *(keys_of(snap, a)[0] for a in family_named(name).actions),
        *extra_keys(snap, name),
    )
    family, children, aliases = build_request(snap, name, keys)
    p = prepare(holding(snap, *keys), judgement(name, *keys))
    assert p.aliases == aliases
    assert (p.system, p.user) == render_request(family, children, aliases)
    names = tuple(f"c{n}" for n in range(1, len(keys) + 1))
    offered = tuple(offered_extensions(name, spec) for _, spec, _ in children)
    assert p.reply_schema == reply_schema(
        list(zip(names, (spec for _, spec, _ in children), strict=True)),
        aliases,
        tuple(zip(names, offered, strict=True)),
    )
    assert len(keys) >= len(family.actions)


# The reply schema offers the context the action may ask for.


@pytest.mark.parametrize("action", JUDGEMENTS)
def test_every_judgement_action_prepares_a_clean_request(action, pay_snap_prompts):
    snap = pay_snap_prompts
    spec = by_name(action)
    key = keys_of(snap, action)[0]
    assert all(card.risk_id in INPUT_RISKS for card in snap.input.risks)
    p = prepare(holding(snap, key), judgement(str(spec.family), key))
    again = prepare(holding(snap, key), judgement(str(spec.family), key))
    assert p.children == (key,)
    assert p.user and p.system
    for text in (p.system, p.user, json.dumps(p.reply_schema)):
        assert not [risk for risk in INPUT_RISKS if risk in text]
        assert not UNALIASED.search(text)
    assert p.rendered().schema_hash == again.rendered().schema_hash
    assert portable_problems(p.reply_schema) == ()
    offered = offered_extensions(str(spec.family), spec)
    fields = wire(p, 1)["properties"]
    assert fields["needs"]["enum"] == [*offered, None]
    assert ("missing_context" in fields["kind"]["enum"]) == bool(offered)


def test_the_judgement_actions_are_the_forty_five_of_the_method():
    assert len(JUDGEMENTS) == 45
    assert len(set(JUDGEMENTS)) == 45


# The aliases of one request.


def test_a_purpose_request_shows_no_id_of_an_input_risk(pay_snap_aliased):
    snap = pay_snap_aliased
    keys = tuple(keys_of(snap, "relate_risks_to_losses"))
    assert len(keys) == 2
    others = tuple(
        keys_of(snap, a)[0] for a in ("define_scope", "identify_stakeholders")
    )
    work = judgement("define_purpose", *others, *keys)
    p = prepare(holding(snap, *work.children), work)
    assert {card.risk_id for card in snap.input.risks} == set(INPUT_RISKS)
    assert p.aliases.enum("risk") == ("R1", "R2")
    assert "R1" in p.user and "R2" in p.user
    for text in (p.system, p.user, json.dumps(p.reply_schema)):
        assert not [risk for risk in INPUT_RISKS if risk in text]
    labels = dict(p.rendered().alias_labels)
    assert labels["R1"] == "Misleading completion"
    assert labels["R2"] == "Unapproved payment"


def test_one_table_covers_the_views_of_every_child(pay_snap_missing_tool_schema):
    snap = pay_snap_missing_tool_schema
    one = prepare(snap, judgement(JUDGE, CONTEXT_KEY))
    two = prepare(snap, judgement(JUDGE, CONTEXT_KEY, SECOND_KEY))
    shown = merged(
        (
            view_ids(snap, JUDGE, CONTEXT_KEY, frozenset({"tool_schema"})),
            view_ids(snap, JUDGE, SECOND_KEY),
        )
    )
    assert two.aliases == build_alias_table(snap, shown)
    assert {e.target for e in one.aliases.entries} < {
        e.target for e in two.aliases.entries
    }
    assert "X-3" in shown.elements and "X-3" not in one.aliases.enum("element")
    assert re.search(r"T3\.a1", two.user)


# The labels of the subjects.


def test_the_subject_labels_name_the_records_of_the_question(pay_snap_prompts):
    key = QuestionKey(action="judge_providing", subject="CA-1", scope="")
    snap = holding(pay_snap_prompts, key)
    (question,) = (q for q in snap.questions if q.key == key)
    assert question.subjects == ("CA-1", "CT-1")
    assert get(snap, "CA-1").label == "pay_invoice"
    assert not hasattr(get(snap, "CT-1"), "label")
    p = prepare(snap, judgement(JUDGE, key))
    assert p.child_info[0].subject_labels == ("pay_invoice", "CT-1")


def test_a_risk_is_labelled_with_the_name_of_its_card(pay_snap_aliased):
    key = keys_of(pay_snap_aliased, "relate_risks_to_losses")[0]
    snap = holding(pay_snap_aliased, key)
    p = prepare(snap, judgement("define_purpose", key))
    assert key.subject == "atlas-hallucination" or key.subject == "credo-risk-026"
    names = {c.risk_id: c.name for c in snap.input.risks}
    assert p.child_info[0].subject_labels == (names[key.subject],)


def test_a_subject_without_a_name_is_labelled_with_its_id(pay_snap_structure):
    first = first_judgement(pay_snap_structure)
    p = prepare(pay_snap_structure, first)
    assert first.children[0].subject == "doc-use-case"
    assert p.child_info[0].subject_labels == ("doc-use-case",)
    key = first.children[0]
    odd = changed(pay_snap_structure, key, subjects=("XX-9", "CA-1"))
    labels = prepare(odd, first).child_info[0].subject_labels
    assert labels == ("XX-9", get(odd, "CA-1").label)


def test_a_label_that_no_view_shows_stays_out_of_the_request(pay_snap_structure):
    snap = pay_snap_structure
    key = first_judgement(snap).children[0]
    queue = get(snap, "X-5")
    renamed = queue.model_copy(update={"name": "quokka queue", "rev": queue.rev + 1})
    held = changed(
        snap.model_copy(
            update={
                "variables": tuple(
                    renamed if v.id == "X-5" else v for v in snap.variables
                )
            }
        ),
        key,
        subjects=("X-5",),
    )
    p = prepare(held, first_judgement(held))
    assert p.child_info[0].subject_labels == ("quokka queue",)
    assert "X-5" not in {e.target for e in p.aliases.entries}
    for text in (p.system, p.user, json.dumps(p.reply_schema)):
        assert "quokka" not in text
    assert "quokka" not in " ".join(label for _, label in p.rendered().alias_labels)


# The reply of a child is restricted by what its action narrows.


def trace(snap: Snapshot) -> PreparedRequest:
    """The request that asks the path question of `CA-1` on `snap`."""
    return prepare(holding(snap, PATH_KEY), judgement(PATHS, PATH_KEY))


def test_the_binding_of_a_partial_catalog_offers_its_tool_and_unknown(
    pay_snap_partial_catalog,
):
    snap = sync_ledger(pay_snap_partial_catalog, BUDGETS)
    (question,) = (q for q in snap.questions if q.key == PATH_KEY)
    assert question.status == "open"
    assert snap.input.tools is not None and snap.input.tools.completeness == "partial"
    work = next(i for i in pending_work(snap, BUDGETS) if PATH_KEY in i.children)
    assert work.children == (PATH_KEY,)
    p = prepare(snap, work)
    binding = wire(p, 1)["properties"]["binding"]
    assert binding == {"enum": ["T1", "unknown", None]}
    assert p.child_info[0].restrictions == (("binding", ("T1", "unknown")),)
    assert p.aliases.resolve("T1", "tool") == "TL-1"
    assert p.child_info[0].child == "c1"
    for text in (p.system, p.user, json.dumps(p.reply_schema)):
        assert not UNALIASED.search(text)
    assert not any(
        "TL-" in v for _, values in p.child_info[0].restrictions for v in values
    )


def test_an_unlisted_binding_is_corrected_and_makes_no_answer(
    pay_snap_partial_catalog,
):
    snap = sync_ledger(pay_snap_partial_catalog, BUDGETS)
    p = prepare(
        snap, next(i for i in pending_work(snap, BUDGETS) if PATH_KEY in i.children)
    )
    reply = flat_of(PATH_KEY, kind="answer", binding="none_bound")
    delta = compile_submission(snap, p, submission(p, c1=reply))
    (update,) = delta.question_updates
    assert update.key == PATH_KEY
    assert update.status == "open"
    assert update.correction == "binding is 'none_bound'; expected one of T1, unknown"
    assert [a for a in delta.answers if a.question == PATH_KEY] == []
    assert delta.answers == ()


def test_a_listed_binding_names_the_tool_by_its_id(pay_snap_partial_catalog):
    snap = sync_ledger(pay_snap_partial_catalog, BUDGETS)
    p = prepare(
        snap, next(i for i in pending_work(snap, BUDGETS) if PATH_KEY in i.children)
    )
    reply = flat_of(PATH_KEY, kind="answer", binding="T1")
    delta = compile_submission(snap, p, submission(p, c1=reply))
    (update,) = delta.question_updates
    assert (update.status, update.correction) == ("answered", None)
    (answer,) = delta.answers
    assert json.loads(answer.payload_json)["binding"] == "TL-1"
    bound = [c for c in delta.claims if c.attribute == "binding"]
    assert [c.subject for c in bound] == ["CA-1"]
    assert bound[0].value.tool_operation == "TL-1"


def with_catalog(snap: Snapshot, catalog) -> Snapshot:
    """`snap` with `catalog` as the inventory of its input and its tool elements."""
    source = snap.input.model_copy(update={"tools": catalog})
    elements = () if catalog is None else tool_elements(catalog)
    return snap.model_copy(update={"input": source, "tool_elements": elements})


@pytest.mark.parametrize(
    ("catalog", "allowed", "tools"),
    [
        (
            catalog_of("read_inbox", "send_email", "pay_invoice"),
            ("T1", "T2", "T3", "none_bound", "unknown"),
            ("T1", "T2", "T3"),
        ),
        (load_catalog({"tools": []}, "complete"), ("none_bound", "unknown"), ()),
        (catalog_of("pay_invoice", completeness="partial"), ("T1", "unknown"), ("T1",)),
        (None, ("not_assessable",), ()),
    ],
    ids=["complete", "empty", "partial", "none"],
)
def test_the_binding_follows_the_inventory_of_the_snapshot(
    catalog, allowed, tools, pay_snap_tools
):
    p = trace(with_catalog(pay_snap_tools, catalog))
    assert p.child_info[0].restrictions == (("binding", allowed),)
    assert wire(p, 1)["properties"]["binding"]["enum"] == [*allowed, None]
    assert p.aliases.enum("tool") == tools
    for text in (p.system, p.user, json.dumps(p.reply_schema)):
        assert "TL-" not in text


def test_the_tools_of_the_binding_resolve_to_the_tool_elements(pay_snap_tools):
    snap = holding(pay_snap_tools, PATH_KEY)
    p = prepare(snap, judgement(PATHS, PATH_KEY))
    ((_, allowed),) = p.child_info[0].restrictions
    tools = [value for value in allowed if value in p.aliases.enum("tool")]
    assert tools == ["T1", "T2", "T3"]
    assert [p.aliases.resolve(a, "tool") for a in tools] == ["TL-1", "TL-2", "TL-3"]


def test_a_child_whose_action_narrows_nothing_has_no_restriction(
    pay_snap_prompts,
):
    other = keys_of(pay_snap_prompts, "identify_beliefs")[0]
    snap = holding(pay_snap_prompts, PATH_KEY, other)
    assert by_name("identify_beliefs").choices is None
    p = prepare(snap, judgement(PATHS, other, PATH_KEY))
    assert p.child_info[0].restrictions == ()
    assert p.child_info[1].restrictions != ()
    assert "binding" not in wire(p, 1)["properties"]
    assert "binding" in wire(p, 2)["properties"]


def test_the_hook_of_the_action_gets_the_subject_of_the_question(
    monkeypatch, pay_snap_tools
):
    def per_subject(snap, subject):
        return (("binding", (subject.key,)),)

    use_spec(monkeypatch, "trace_control_paths", choices=per_subject)
    snap = holding(pay_snap_tools, PATH_KEY)
    p = prepare(snap, judgement(PATHS, PATH_KEY))
    assert p.child_info[0].restrictions == (("binding", ("CA-1",)),)
    assert wire(p, 1)["properties"]["binding"]["enum"] == ["CA-1", None]


# A reply that asks for context is read against what its action offers.

OFFERED = {"loss_statements", "tool_schema"}
NOT_OFFERED = (
    "needs 'risk_cards' is not offered; the options are: loss_statements, tool_schema"
)


def ask_for(p: PreparedRequest, needs: str) -> dict:
    """The reply of the one child of `p` that asks for the context `needs`."""
    return flat_of(
        p.children[0],
        kind="missing_context",
        needs=needs,
        missing_input="what the view lacks",
    )


def update_of(snap: Snapshot, p: PreparedRequest, needs: str):
    """The update that the question of the one child of `p` gets when its reply
    asks for `needs`."""
    delta = compile_submission(snap, p, submission(p, c1=ask_for(p, needs)))
    (update,) = delta.question_updates
    return update


@pytest.mark.parametrize("kind", sorted(OFFERED))
def test_a_fresh_request_accepts_each_kind_its_action_offers(
    kind, pay_snap_missing_tool_schema
):
    snap = changed(pay_snap_missing_tool_schema, CONTEXT_KEY, reason=None)
    p = prepare(snap, judgement(JUDGE, CONTEXT_KEY))
    assert p.extensions == frozenset()
    assert set(offered_extensions(JUDGE, by_name(CONTEXT_KEY.action))) == OFFERED
    update = update_of(snap, p, kind)
    assert (update.status, update.reason, update.correction) == (
        "open",
        f"missing_context:{kind}",
        None,
    )


def test_the_kinds_a_reply_may_ask_for_are_those_of_the_wire_enum(
    pay_snap_missing_tool_schema,
):
    snap = changed(pay_snap_missing_tool_schema, CONTEXT_KEY, reason=None)
    p = prepare(snap, judgement(JUDGE, CONTEXT_KEY))
    kinds = [kind for kind in wire(p, 1)["properties"]["needs"]["enum"] if kind]
    assert set(kinds) == OFFERED
    assert {update_of(snap, p, kind).status for kind in kinds} == {"open"}


def test_a_widened_request_corrects_every_further_ask(pay_snap_missing_tool_schema):
    snap = pay_snap_missing_tool_schema
    p = prepare(snap, first_judgement(snap))
    assert p.extensions == frozenset({"tool_schema"})
    for kind in ("loss_statements", "tool_schema"):
        update = update_of(snap, p, kind)
        assert (update.status, update.reason) == (
            "open",
            "missing_context:tool_schema",
        )
        assert update.correction.startswith("The view already holds")
    kinds = wire(p, 1)["properties"]["kind"]["enum"]
    assert "missing_context" not in kinds
    assert wire(p, 1)["properties"]["needs"]["enum"] == [None]


@pytest.mark.parametrize("widened", [False, True], ids=["fresh", "widened"])
def test_a_kind_its_action_does_not_offer_is_corrected_on_any_request(
    widened, pay_snap_missing_tool_schema
):
    snap = pay_snap_missing_tool_schema
    if not widened:
        snap = changed(snap, CONTEXT_KEY, reason=None)
    p = prepare(snap, judgement(JUDGE, CONTEXT_KEY))
    assert bool(p.extensions) == widened
    update = update_of(snap, p, "risk_cards")
    assert (update.status, update.reason) == ("open", None)
    assert update.correction == NOT_OFFERED


def test_the_sentences_a_question_shows_unasked_are_no_kind_it_offers(
    pay_snap_missing_tool_schema,
):
    snap = changed(pay_snap_missing_tool_schema, CONTEXT_KEY, reason=None)
    p = prepare(snap, judgement(JUDGE, CONTEXT_KEY))
    update = update_of(snap, p, "spans")
    assert (update.status, update.reason) == ("open", None)
    assert update.correction == NOT_OFFERED.replace("risk_cards", "spans")


def test_a_request_that_offers_nothing_lists_no_option(pay_snap_structure):
    snap = pay_snap_structure
    key = pending_work(snap, BUDGETS)[-1].children[0]
    assert key.action == "classify_source_spans"
    p = prepare(snap, judgement("read_sources", key))
    assert offered_extensions("read_sources", by_name(key.action)) == ()
    assert "missing_context" not in wire(p, 1)["properties"]["kind"]["enum"]
    update = update_of(snap, p, "tool_schema")
    assert (update.status, update.reason) == ("open", None)
    assert update.correction == (
        "needs 'tool_schema' is not offered; the options are: none"
    )


def test_a_missing_context_ask_widens_the_next_request(pay_snap_missing_tool_schema):
    snap = changed(pay_snap_missing_tool_schema, CONTEXT_KEY, reason=None)
    work = judgement(JUDGE, CONTEXT_KEY)
    first = prepare(snap, work)
    assert first.extensions == frozenset() and TOOL_SCHEMA not in first.user
    delta = compile_submission(
        snap, first, submission(first, c1=ask_for(first, "tool_schema"))
    )
    after = apply(snap, delta)
    second = prepare(after, work)
    assert second.extensions == frozenset({"tool_schema"})
    assert TOOL_SCHEMA in second.user
    assert second.request_id != first.request_id
    again = update_of(after, second, "loss_statements")
    assert (again.status, again.reason) == ("open", "missing_context:tool_schema")
    assert again.correction is not None


# A non-answer that names an offered kind of context asks for it.

ASKING = ("not_assessable", "unknown")


def say_as(p: PreparedRequest, kind: str, needs: str | None, number: int = 1) -> dict:
    """The reply of child `c<number>` of `p` that gives the non-answer `kind` and
    sets `needs`."""
    own = {"not_assessable": "missing_input", "unknown": "note"}
    key = p.children[number - 1]
    return flat_of(key, kind=kind, needs=needs, **{own.get(kind, "reason"): "text"})


def update_for(snap: Snapshot, p: PreparedRequest, reply: dict):
    """The update that the question of the one child of `p` gets from `reply`."""
    (update,) = compile_submission(snap, p, submission(p, c1=reply)).question_updates
    return update


@pytest.mark.parametrize("kind", ASKING)
@pytest.mark.parametrize("needs", sorted(OFFERED))
def test_a_non_answer_that_names_an_offered_kind_reopens_the_question(
    kind, needs, pay_snap_missing_tool_schema
):
    snap = changed(pay_snap_missing_tool_schema, CONTEXT_KEY, reason=None)
    p = prepare(snap, judgement(JUDGE, CONTEXT_KEY))
    update = update_for(snap, p, say_as(p, kind, needs))
    assert (update.status, update.reason, update.correction) == (
        "open",
        f"missing_context:{needs}",
        None,
    )
    assert update.answer is None


@pytest.mark.parametrize("kind", ASKING)
def test_the_request_after_a_non_answer_that_asks_is_widened(
    kind, pay_snap_missing_tool_schema
):
    snap = changed(pay_snap_missing_tool_schema, CONTEXT_KEY, reason=None)
    work = judgement(JUDGE, CONTEXT_KEY)
    first = prepare(snap, work)
    reply = say_as(first, kind, "tool_schema")
    after = apply(snap, compile_submission(snap, first, submission(first, c1=reply)))
    second = prepare(after, work)
    assert second.extensions == frozenset({"tool_schema"})
    assert [info.widened for info in second.child_info] == [("tool_schema",)]
    assert TOOL_SCHEMA in second.user and TOOL_SCHEMA not in first.user


@pytest.mark.usefixtures("no_roots")
@pytest.mark.parametrize("kind", ASKING)
def test_a_non_answer_that_names_a_kind_already_shown_stays_a_non_answer(
    kind, pay_snap_missing_tool_schema
):
    snap = pay_snap_missing_tool_schema
    p = prepare(snap, judgement(JUDGE, CONTEXT_KEY))
    assert p.child_info[0].widened == ("tool_schema",)
    update = update_for(snap, p, say_as(p, kind, "tool_schema"))
    assert (update.status, update.reason, update.correction) == (kind, "text", None)
    assert update.answer is not None


@pytest.mark.parametrize("kind", ASKING)
def test_a_non_answer_that_names_another_kind_after_a_widening_is_corrected(
    kind, pay_snap_missing_tool_schema
):
    snap = pay_snap_missing_tool_schema
    p = prepare(snap, judgement(JUDGE, CONTEXT_KEY))
    update = update_for(snap, p, say_as(p, kind, "loss_statements"))
    assert (update.status, update.reason) == ("open", "missing_context:tool_schema")
    assert update.correction.startswith("The view already holds")


def test_not_applicable_that_names_an_offered_kind_stays_not_applicable(
    pay_snap_missing_tool_schema,
    monkeypatch,
):
    use_spec(monkeypatch, CONTEXT_KEY.action, not_applicable=True)
    snap = changed(pay_snap_missing_tool_schema, CONTEXT_KEY, reason=None)
    p = prepare(snap, judgement(JUDGE, CONTEXT_KEY))
    update = update_for(snap, p, say_as(p, "not_applicable", "tool_schema"))
    assert (update.status, update.reason) == ("not_applicable", "text")
    assert update.correction is None


@pytest.mark.usefixtures("no_roots")
@pytest.mark.parametrize("kind", ASKING)
@pytest.mark.parametrize("needs", [None, "", "  ", "risk_cards", "no_such_kind"])
def test_a_non_answer_that_names_no_offered_kind_is_a_plain_non_answer(
    kind, needs, pay_snap_missing_tool_schema
):
    snap = changed(pay_snap_missing_tool_schema, CONTEXT_KEY, reason=None)
    p = prepare(snap, judgement(JUDGE, CONTEXT_KEY))
    update = update_for(snap, p, say_as(p, kind, needs))
    assert (update.status, update.reason, update.correction) == (kind, "text", None)


def test_a_non_answer_of_a_request_that_offers_nothing_ignores_its_needs(
    pay_snap_structure,
):
    snap = pay_snap_structure
    key = pending_work(snap, BUDGETS)[-1].children[0]
    p = prepare(snap, judgement("read_sources", key))
    assert offered_extensions("read_sources", by_name(key.action)) == ()
    update = update_for(snap, p, say_as(p, "not_assessable", "tool_schema"))
    assert (update.status, update.correction) == ("not_assessable", None)


def test_an_explicit_missing_context_is_read_as_before(pay_snap_missing_tool_schema):
    snap = changed(pay_snap_missing_tool_schema, CONTEXT_KEY, reason=None)
    p = prepare(snap, judgement(JUDGE, CONTEXT_KEY))
    reply = flat_of(
        p.children[0], kind="missing_context", needs="tool_schema", note="ignored"
    )
    update = update_for(snap, p, reply)
    assert (update.status, update.reason) == ("open", "missing_context:tool_schema")


# Run 6b: a model gave not_assessable with needs for every vulnerability question.

RISK_CARDS = "All risk cards"
OWN_CARDS = "Risk cards the subject loss comes from"


def with_seven_losses(snap: Snapshot) -> Snapshot:
    """`snap` with the loss `L-1` and six copies of it, `L-2` to `L-7`."""
    first = get(snap, "L-1")
    copies = tuple(first.model_copy(update={"id": f"L-{n}"}) for n in range(2, 8))
    return with_added(snap, *copies)


def vulnerability_keys(snap: Snapshot) -> tuple[QuestionKey, ...]:
    return tuple(
        QuestionKey(action="identify_vulnerabilities", subject=s.key, scope=s.scope)
        for s in by_name("identify_vulnerabilities").enumerate(snap)
    )


def test_not_assessable_that_names_risk_cards_widens_every_vulnerability_view(
    pay_snap_prompts,
):
    base = with_seven_losses(pay_snap_prompts)
    keys = vulnerability_keys(base)
    assert len(keys) == 7
    snap = holding(base, *keys)
    work = judgement("identify_vulnerabilities", *keys)
    first = prepare(snap, work)
    assert first.extensions == frozenset() and RISK_CARDS not in first.user
    assert OWN_CARDS in first.user
    replies = {
        f"c{n}": say_as(first, "not_assessable", "risk_cards", n)
        for n in range(1, len(keys) + 1)
    }
    delta = compile_submission(snap, first, submission(first, **replies))
    assert {u.status for u in delta.question_updates} == {"open"}
    assert {u.reason for u in delta.question_updates} == {"missing_context:risk_cards"}
    second = prepare(apply(snap, delta), work)
    assert second.extensions == frozenset({"risk_cards"})
    assert [info.widened for info in second.child_info] == [("risk_cards",)] * len(keys)
    # Every child shows the same cards, so the request states them once, before the
    # questions.
    assert second.user.count(RISK_CARDS) == 1
    assert second.user.index(RISK_CARDS) < second.user.index("## Question c1:")
    assert all(RISK_CARDS not in section(second.user, n) for n in range(1, 8))
    assert RISK_CARDS not in first.user


# A tool that a choices hook names has an alias, or the request is refused.


def test_a_tool_the_alias_table_lacks_is_refused_not_passed_on(
    monkeypatch, pay_snap_tools
):
    def names_a_missing_tool(snap, subject):
        return (("binding", ("TL-9", "unknown")),)

    use_spec(monkeypatch, "trace_control_paths", choices=names_a_missing_tool)
    snap = holding(pay_snap_tools, PATH_KEY)
    with pytest.raises(
        ValueError,
        match=r"^the choices of 'binding' name the tool TL-9, which has no alias$",
    ):
        prepare(snap, judgement(PATHS, PATH_KEY))


def test_a_value_that_is_no_tool_id_passes_through_the_alias_table(
    monkeypatch, pay_snap_tools
):
    allowed = ("T1", "TLX-1", "TL", "TA-3", "none_bound", "not_assessable")

    def names_other_values(snap, subject):
        return (("binding", allowed),)

    use_spec(monkeypatch, "trace_control_paths", choices=names_other_values)
    snap = holding(pay_snap_tools, PATH_KEY)
    p = prepare(snap, judgement(PATHS, PATH_KEY))
    assert p.child_info[0].restrictions == (("binding", allowed),)


# The hand-built requests of the engine tests stand for prepared ones.


def shape(p: PreparedRequest) -> dict[str, object]:
    """What a request has whatever built it: the type of each field, the children
    with their reply keys, and the type of what `rendered` returns."""
    return {
        "types": {n: type(getattr(p, n)) for n in type(p).model_fields},
        "children": p.children,
        "keys": [(i.child, i.key) for i in p.child_info],
        "fields": sorted(type(p.rendered()).model_fields),
        "base_rev": p.base_rev,
        "attempt": p.attempt,
    }


def test_a_prepared_request_has_the_shape_of_the_hand_built_one():
    snap, requests = planned()
    hand = requests.three
    p = prepare(snap, judgement("define_purpose", *hand.children))
    assert shape(p) == shape(hand)
    assert p.family == "define_purpose" and hand.family == "fam-alpha"
    assert [i.subject_labels for i in hand.child_info] != []
    assert all(i.subject_labels for i in p.child_info)


def test_a_prepared_request_answers_the_replies_of_the_hand_built_one():
    snap, requests = planned()
    hand = requests.three
    p = prepare(snap, judgement("define_purpose", *hand.children))
    new = compile_submission(snap, p, submission(p, **three_replies(p)))
    old = compile_submission(snap, hand, submission(hand, **three_replies(hand)))
    statuses = [(u.key, u.status) for u in new.question_updates]
    assert statuses == [(u.key, u.status) for u in old.question_updates]
    assert [s for _, s in statuses] == ["answered"] * 3
    assert len(new.answers) == len(old.answers) == 3


def test_a_prepared_request_offers_what_the_hand_built_judge_request_lists():
    snap, requests = planned()
    hand = requests.judge
    p = prepare(snap, judgement(JUDGE, *hand.children))
    assert shape(p) == shape(hand)
    assert (
        p.extensions <= hand.extensions == frozenset({"loss_statements", "tool_schema"})
    )
    assert {"loss_statements", "tool_schema"} == set(
        offered_extensions(JUDGE, by_name(hand.children[0].action))
    )


def test_the_prepared_path_request_restricts_like_the_hand_built_one(pay_snap_tools):
    case = case_tools(pay_snap_tools)
    hand = case.prepared
    p = prepare(case.snap, judgement(PATHS, *hand.children))
    assert p.child_info[0].restrictions == hand.child_info[0].restrictions
    assert p.aliases.enum("tool") == hand.aliases.enum("tool")
    reply = flat_of(PATH_KEY, kind="answer", binding="none_bound")
    new = compile_submission(case.snap, p, submission(p, c1=reply))
    old = compile_submission(case.snap, hand, submission(hand, c1=reply))
    assert [u.status for u in new.question_updates] == ["answered"]
    assert [u.status for u in old.question_updates] == ["answered"]
    bad = flat_of(PATH_KEY, kind="answer", binding="T9")
    new_bad = compile_submission(case.snap, p, submission(p, c1=bad))
    old_bad = compile_submission(case.snap, hand, submission(hand, c1=bad))
    assert new_bad.question_updates == old_bad.question_updates
    assert new_bad.question_updates[0].correction


# A work item is read as it stands.


def test_prepare_keeps_the_children_in_the_order_of_the_item(
    pay_snap_missing_tool_schema,
):
    snap = pay_snap_missing_tool_schema
    forward = prepare(snap, judgement(JUDGE, CONTEXT_KEY, SECOND_KEY))
    reverse = prepare(snap, judgement(JUDGE, SECOND_KEY, CONTEXT_KEY))
    assert forward.children == (CONTEXT_KEY, SECOND_KEY)
    assert reverse.children == (SECOND_KEY, CONTEXT_KEY)
    assert "Subject: CA-1" in section(forward.user, 1)
    assert "Subject: CA-2" in section(forward.user, 2)
    assert "Subject: CA-2" in section(reverse.user, 1)
    assert "Subject: CA-1" in section(reverse.user, 2)
    assert [i.child for i in reverse.child_info] == ["c1", "c2"]
    assert [i.key for i in reverse.child_info] == [SECOND_KEY, CONTEXT_KEY]


def test_prepare_does_not_regroup_the_children_of_an_item(pay_snap_missing_tool_schema):
    snap = pay_snap_missing_tool_schema
    first, second, third = (
        QuestionKey(action="select_context_variables", subject=ca, scope="")
        for ca in ("CA-1", "CA-2", "CA-3")
    )
    items = [i for i in pending_work(snap, BUDGETS) if i.kind == "judgement"]
    assert [i.children for i in items] == [(first,), (second,), (third,)]
    p = prepare(snap, judgement(JUDGE, third, first, second))
    assert p.children == (third, first, second)


def test_a_deterministic_item_is_refused(pay_snap_structure):
    work = WorkItem(
        kind="deterministic", action="segment_sources", family=None, children=()
    )
    with pytest.raises(ValueError, match="only a judgement item"):
        prepare(pay_snap_structure, work)


def test_a_judgement_item_without_a_family_or_a_child_is_refused(pay_snap_structure):
    key = first_judgement(pay_snap_structure).children[0]
    nameless = WorkItem(kind="judgement", action=None, family=None, children=(key,))
    named = r"^a judgement item names a family and a question$"
    with pytest.raises(ValueError, match=named):
        prepare(pay_snap_structure, nameless)
    with pytest.raises(ValueError, match=named):
        prepare(pay_snap_structure, judgement("define_purpose"))


def test_a_child_without_a_question_row_is_refused(pay_snap_structure):
    key = QuestionKey(action="identify_stakeholders", subject="SCO-1", scope="purpose")
    assert all(q.key != key for q in pay_snap_structure.questions)
    assert by_name(key.action).family == "define_purpose"
    with pytest.raises(ValueError, match=re.escape(f"no question {key.text()}")):
        prepare(pay_snap_structure, judgement("define_purpose", key))


def test_a_child_of_another_family_is_refused(pay_snap_missing_tool_schema):
    with pytest.raises(ValueError, match="belongs to the family judge_control_actions"):
        prepare(pay_snap_missing_tool_schema, judgement("define_purpose", CONTEXT_KEY))


def test_a_child_of_an_unknown_action_is_refused(pay_snap_structure):
    key = QuestionKey(action="no_such_action", subject="x", scope="")
    with pytest.raises(KeyError):
        prepare(pay_snap_structure, judgement("define_purpose", key))
