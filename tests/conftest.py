"""Shared pytest configuration."""

import os
import socket
from collections.abc import Callable
from pathlib import Path

import pytest
from _pytest.nodeid import NodeId
from case_replays import refuse_connect
from contract.builders import payments_complete
from core_helpers import (
    RISK_SPEC,
    Case,
    asked,
    case_attacks,
    case_judge,
    case_monthly,
    case_one,
    case_open_path,
    case_risk,
    case_three,
    case_tools,
    case_vuln,
    delta_of,
    planned,
    relate_reply,
    rewrite_reply,
    three_replies,
    use_spec,
    with_vulnerability,
)
from hypothesis import settings
from ledger import ledger_helpers
from method.structure_inputs import catalog_of
from prompts.prompt_helpers import with_open_flows
from resolve_helpers import blocked_snapshot, claim_revised
from runner_helpers import payments_run_input
from views import view_helpers

from asago_stpa import core
from asago_stpa.acquire.approval import ENV_VAR
from asago_stpa.aliasing import AliasTable, ViewRefs, build_alias_table
from asago_stpa.core import PreparedRequest
from asago_stpa.delta import CandidateDelta
from asago_stpa.inputs.spans import segment
from asago_stpa.inputs.tools import tool_elements
from asago_stpa.ledger import generate
from asago_stpa.ledger.generate import sync_ledger
from asago_stpa.model.inputs import (
    AnalysisInput,
    RiskInput,
    SourceDocument,
    Span,
    ToolElement,
)
from asago_stpa.model.ledger import Budgets, QuestionKey
from asago_stpa.model.snapshot import Snapshot, all_records, with_added

# A fixed example sequence makes a property test kill or miss a mutant the same
# way on every run, so the mutation gate gives one answer for one code state.
settings.register_profile("asago", derandomize=True, deadline=None, database=None)
settings.load_profile("asago")


def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]):
    """Make `--dist loadgroup` keep a group on one worker.

    xdist 3.8 appends the group of a test to its node id through `item._nodeid`,
    but pytest 9.2 keeps the id in `item._id`, so the suffix never reaches the
    scheduler and a group spreads over every worker. This hook writes the suffix
    where pytest reads it and does nothing once xdist does the same.
    """
    if not getattr(config.option, "loadgroup", False):
        return
    for item in items:
        names = {
            str(mark.args[0] if mark.args else mark.kwargs.get("name", "default"))
            for mark in item.iter_markers("xdist_group")
        }
        suffix = "@" + "_".join(sorted(names))
        if names and not item.nodeid.endswith(suffix):
            item._id = NodeId.parse(item.nodeid + suffix)


@pytest.fixture(autouse=True, scope="session")
def network_closed():
    """Refuse every outgoing connection for the whole session. Replays that the
    tests share run under this block, so a replay that reached for the network
    fails instead of passing quietly."""
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(socket.socket, "connect", refuse_connect)
        patch.setattr(socket.socket, "connect_ex", refuse_connect)
        yield


@pytest.fixture(autouse=True, scope="session")
def no_system_proxy_lookup():
    """Keep the macOS system proxy lookup out of the whole session.

    `urllib.request.getproxies` asks the system configuration for proxies only
    when no `*_proxy` variable holds a value. Building an HTTP client in a test
    reaches that call, and in a process that mutmut forked it crashes inside
    CoreFoundation (SIGSEGV), which the mutation gate reads as `segfault`. A
    `no_proxy` value counts as an environment proxy setting, so the lookup
    stops there. A value the developer already set stays.
    """
    with pytest.MonkeyPatch.context() as patch:
        for name in ("no_proxy", "NO_PROXY"):
            if not os.environ.get(name):
                patch.setenv(name, "*")
        yield


@pytest.fixture(autouse=True)
def no_pause_between_tries(monkeypatch: pytest.MonkeyPatch) -> None:
    """A retry waits no time in a test; a test of the pauses injects a sleep."""
    monkeypatch.setattr("asago_stpa.acquire.llm.PAUSES", (0.0, 0.0, 0.0))


@pytest.fixture(autouse=True)
def isolated_config(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Keep the developer's own approved-profiles file out of every test: the
    configuration directories point at an empty temporary directory and the
    environment variable that names the file is unset."""
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg"))
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.delenv(ENV_VAR, raising=False)


@pytest.fixture
def no_roots(monkeypatch: pytest.MonkeyPatch) -> None:
    """Make every non-answer final at its first reply and hold nothing back. A root
    question gets a second chance after a non-answer, and a root action with no
    answered question holds the actions that need it; a test that answers unknown
    to whatever it does not script, or that reads one non-answer as the end of a
    question, would otherwise see the extra round or the hold."""
    monkeypatch.setattr(core, "ROOT_ACTIONS", frozenset())
    monkeypatch.setattr(generate, "ROOT_ACTIONS", frozenset())


@pytest.fixture
def payments_input() -> AnalysisInput:
    """A minimal payments input: one-sentence use case, one risk, no tools."""
    return AnalysisInput(
        use_case=SourceDocument(
            id="doc-use-case",
            kind="use_case",
            text="The assistant pays an invoice after the owner approves it.",
        ),
        risks=(
            RiskInput(
                risk_id="R1",
                name="Unapproved payment",
                description="The assistant pays an invoice no owner approved.",
                evidence=(),
                extra_json="{}",
                raw_json="{}",
            ),
        ),
    )


@pytest.fixture
def pay_input() -> AnalysisInput:
    """The payments input of a whole run: the use case and the procedures note, a
    complete catalog of three tools and four risk cards whose ids differ from
    their aliases."""
    return payments_run_input()


@pytest.fixture
def pay_snap_tools() -> Snapshot:
    """The payments snapshot whose input holds a complete catalog of three tools,
    with the tool elements of that catalog and the sentence spans of its use case.

    `read_inbox` is `TL-1` and takes no argument. `send_email` is `TL-2` with
    `TA-1` and `TA-2`. `pay_invoice` is `TL-3` with `TA-3` to `TA-6`, so the last
    tool owns the argument `TA-4`. The use case has the spans `SP-1` to `SP-5`; the
    records of the bundle cite them, so a view that shows cited sentences has some.
    """
    base = payments_complete().snapshot
    catalog = catalog_of("read_inbox", "send_email", "pay_invoice")
    source = base.input.model_copy(update={"tools": catalog})
    return with_added(
        base.model_copy(
            update={"input": source, "tool_elements": tool_elements(catalog)}
        ),
        *segment(source.use_case, 1),
    )


def _risk_card(risk_id: str, name: str) -> RiskInput:
    return RiskInput(
        risk_id=risk_id,
        name=name,
        description="",
        evidence=(),
        extra_json="{}",
        raw_json="{}",
    )


@pytest.fixture
def pay_snap_aliased(pay_snap_tools: Snapshot) -> Snapshot:
    """`pay_snap_tools` with two risk cards whose ids differ from their aliases
    and the sentence spans of its first supporting source, which follow the spans
    of the use case."""
    cards = (
        _risk_card("credo-risk-026", "Unapproved payment"),
        _risk_card("atlas-hallucination", "Misleading completion"),
    )
    source = pay_snap_tools.input.model_copy(update={"risks": cards})
    note = segment(source.supporting_sources[0], len(pay_snap_tools.spans) + 1)
    return with_added(pay_snap_tools.model_copy(update={"input": source}), *note)


@pytest.fixture
def pay_aliases(pay_snap_aliased: Snapshot) -> AliasTable:
    """The aliases of a request that shows every namespace.

    It holds both risks, every span, all three tools with their arguments and
    every element of the payments bundle, so no alias enum is empty.
    """
    snap = pay_snap_aliased
    elements = {
        record.id
        for record in all_records(snap)
        if not isinstance(record, Span | ToolElement)
    }
    return build_alias_table(
        snap,
        ViewRefs(
            elements=elements,
            risks={card.risk_id for card in snap.input.risks},
            spans={span.id for span in snap.spans},
            tools={e.id for e in snap.tool_elements if e.kind == "tool"},
            tool_args={e.id for e in snap.tool_elements if e.kind == "tool_arg"},
        ),
    )


# The deterministic work that is due on the structure fixtures before any
# question can be asked.
DUE_BEFORE_QUESTIONS = (
    "segment_sources",
    "seed_from_tool_schemas",
    "check_claim_conflicts",
)


@pytest.fixture
def pay_snap_structure(pay_snap_aliased: Snapshot) -> Snapshot:
    """The aliased payments snapshot with a second controller.

    The owner `E-1` holds `R-1`, which issues `CA-2`. The assistant `E-2` holds
    `R-2`, which issues `CA-1` (bound to the tool `TL-3`) and `CA-3`. The two
    controllers' actions share the variables `X-1` and `X-2`. Every variable
    has a domain, and the selection `CSN-1` names three variables of `CA-1`.

    The deterministic work that was due has run and the ledger is synced, so the
    first pending work is judgement work: the scope question and the reads of the
    source spans.
    """
    snap = view_helpers.structure(pay_snap_aliased)
    return sync_ledger(ledger_helpers.settled(snap, DUE_BEFORE_QUESTIONS), Budgets())


@pytest.fixture
def pay_snap_missing_tool_schema(pay_snap_aliased: Snapshot) -> Snapshot:
    """The aliased payments structure at the start of the judgements of control
    actions, with no ledger held before.

    Every action before `select_context_variables` is settled, so the questions
    of that action are the next work, one request for each control action. The
    model asked for the tool schema when it answered the one about `CA-1`, and
    the question is open again with that reason.
    """
    bare = view_helpers.structure(pay_snap_aliased).model_copy(
        update={"questions": (), "answers": (), "deterministic_runs": ()}
    )
    before = ledger_helpers.settled_before(bare, "select_context_variables")
    ready = sync_ledger(
        ledger_helpers.settled(before, ("check_claim_conflicts",)), Budgets()
    )
    key = QuestionKey(action="select_context_variables", subject="CA-1", scope="")
    asked = tuple(
        q.model_copy(update={"reason": "missing_context:tool_schema"})
        if q.key == key
        else q
        for q in ready.questions
    )
    return ready.model_copy(update={"questions": asked})


@pytest.fixture
def pay_snap_partial_catalog() -> Snapshot:
    """The payments structure whose input holds a partial catalog of one tool,
    `pay_invoice` as `TL-1`, with every action before the path questions settled.

    The ledger holds no question of the path action yet: `sync_ledger` adds the
    one about `CA-1`.
    """
    catalog = catalog_of("pay_invoice", completeness="partial")
    bare = ledger_helpers.bundle()
    source = bare.input.model_copy(update={"tools": catalog})
    held = bare.model_copy(
        update={"input": source, "tool_elements": tool_elements(catalog)}
    )
    before = ledger_helpers.settled_before(held, "trace_control_paths")
    return ledger_helpers.settled(before, ("check_claim_conflicts",))


@pytest.fixture
def pay_snap_requirements(pay_snap_structure: Snapshot) -> Snapshot:
    """`pay_snap_structure` with the chain from `CA-1` to its requirements filled
    in: seeds that name their flows and path, and the claims and the constraint
    that the views of the cause and requirement families read."""
    return view_helpers.requirements(pay_snap_structure)


@pytest.fixture
def pay_snap_prompts(pay_snap_requirements: Snapshot) -> Snapshot:
    """`pay_snap_requirements` and a second class 2 seed, `SD-5`, whose flows the
    sources leave open. The seed `SD-2` lists its flow, so a request can show both
    a flow and the gap where a flow is missing."""
    return with_open_flows(pay_snap_requirements)


@pytest.fixture
def three_children() -> Case:
    """Three questions on the payments analysis whose answers each make records."""
    return case_three()


@pytest.fixture
def risk_child(monkeypatch: pytest.MonkeyPatch) -> Case:
    """One question whose answer names a risk, with one risk and one span alias.
    The engine reads that answer in place of the scope question's, for the test."""
    use_spec(monkeypatch, "define_scope", **RISK_SPEC)
    return case_risk()


@pytest.fixture
def judge_child() -> Case:
    """One question of a family that may ask for the loss statements or the tool
    schema."""
    return case_judge()


@pytest.fixture
def tools_child(pay_snap_tools: Snapshot) -> Case:
    """One path question whose binding may be a tool alias."""
    return case_tools(pay_snap_tools)


@pytest.fixture
def attack_pair() -> Case:
    """The security questions of two seeds."""
    return case_attacks()


@pytest.fixture
def open_path() -> Case:
    """The eight questions of a seed whose control path the sources leave open."""
    return case_open_path()


@pytest.fixture
def vuln_review() -> Case:
    """One wording review of the vulnerability `V-1`."""
    return case_vuln()


@pytest.fixture
def monthly_claim() -> tuple[Snapshot, CandidateDelta]:
    """A snapshot with a monthly freshness claim, and a delta that adds a nightly
    one."""
    return case_monthly()


@pytest.fixture
def snap() -> Snapshot:
    """The payments analysis before its first loss, with an open question for each
    child of `prepared_three_children`, `prepared_one_child`,
    `prepared_risk_child` and `prepared_judge_child`, which are all prepared on it.
    It holds no loss, so the first loss a delta adds becomes `L-1`."""
    return planned()[0]


@pytest.fixture
def snap_child_attempted_twice(
    snap: Snapshot, prepared_one_child: PreparedRequest
) -> Snapshot:
    """`snap` where the question of `prepared_one_child` has had two corrections."""
    return asked(snap, prepared_one_child, attempts=2)


@pytest.fixture
def prepared_three_children(three_children: Case) -> PreparedRequest:
    """The request that asks three questions, whose answers each make records."""
    return three_children.prepared


@pytest.fixture
def prepared_one_child(one_child: Case) -> PreparedRequest:
    """The request that asks one question, whose answer makes one loss."""
    return one_child.prepared


@pytest.fixture
def prepared_risk_child(risk_child: Case) -> PreparedRequest:
    """The request whose one answer names a risk."""
    return risk_child.prepared


@pytest.fixture
def prepared_judge_child(judge_child: Case) -> PreparedRequest:
    """The request whose family may ask for the loss statements or the tool
    schema."""
    return judge_child.prepared


@pytest.fixture
def some_delta(one_child: Case) -> CandidateDelta:
    """The delta of one valid answer, prepared on `snap`: a loss, the disposition
    of the risk and the answer, under handles."""
    (key,) = one_child.prepared.children
    return delta_of(one_child, {"c1": relate_reply(key, "A first loss.")})


@pytest.fixture
def delta_with_handles(some_delta: CandidateDelta) -> CandidateDelta:
    """`some_delta` and a vulnerability that cites its new loss by the handle."""
    return with_vulnerability(some_delta)


@pytest.fixture
def delta_three_answers(three_children: Case) -> CandidateDelta:
    """The delta of three valid answers: new elements under the handles
    `n1` ... `n8`, each citing its answer as a handle."""
    return delta_of(three_children, three_replies(three_children.prepared))


@pytest.fixture
def snap_vuln_review(vuln_review: Case) -> Snapshot:
    """The snapshot that holds the wording review of `V-1`."""
    return vuln_review.snap


@pytest.fixture
def delta_rewrite_vuln(vuln_review: Case) -> CandidateDelta:
    """The delta of a review that rewrites `V-1`."""
    (key,) = vuln_review.prepared.children
    return delta_of(vuln_review, {"c1": rewrite_reply(key)})


@pytest.fixture
def snap_with_monthly_claim(monthly_claim: tuple[Snapshot, CandidateDelta]) -> Snapshot:
    """A snapshot with a claim that `IF-1` is refreshed monthly."""
    return monthly_claim[0]


@pytest.fixture
def delta_nightly_claim(
    monthly_claim: tuple[Snapshot, CandidateDelta],
) -> CandidateDelta:
    """The delta that adds a claim that `IF-1` is refreshed every night."""
    return monthly_claim[1]


@pytest.fixture
def one_child() -> Case:
    """One question whose answer makes one loss."""
    return case_one()


# Ledger fixtures: snapshots whose ledger and runs a correct run could have left.


@pytest.fixture
def pay_snap_after_scope() -> Snapshot:
    """The payments sources cut into spans and the scope `SCO-1`, with the scope
    question answered and the source segmentation run."""
    return ledger_helpers.settled(
        ledger_helpers.after_scope(),
        ("define_scope", "segment_sources", "check_claim_conflicts"),
    )


@pytest.fixture
def pay_snap_all_traced() -> Snapshot:
    """The purpose records through the dispositions of both risks, every action
    before the tracing check settled, and the check due."""
    return ledger_helpers.settled(ledger_helpers.traced(), ledger_helpers.TRACED_BY)


@pytest.fixture
def new_risk_disposition_delta() -> Callable[[Snapshot], CandidateDelta]:
    """The delta, for a snapshot, that adds a disposition the tracing check reads."""
    return ledger_helpers.risk_disposition_delta


@pytest.fixture
def pay_snapshot_structure() -> Snapshot:
    """The payments records of the control structure, with no question or run."""
    return ledger_helpers.structure()


@pytest.fixture
def pay_snap_before_table() -> Snapshot:
    """The payments structure with every action before the context table settled,
    so the table is the next work."""
    before = ledger_helpers.settled_before(
        ledger_helpers.structure(), "build_context_table"
    )
    return ledger_helpers.settled(before, ("check_claim_conflicts",))


@pytest.fixture
def snap_with_60_open_questions() -> Snapshot:
    """Sixty open reads of source spans, with every other action settled."""
    return ledger_helpers.open_rows(
        ledger_helpers.with_spans(60), "classify_source_spans"
    )


@pytest.fixture
def snap_with_300_new_subjects() -> Snapshot:
    """Three hundred source spans no question reads yet, every other action
    settled."""
    return ledger_helpers.with_spans(300)


@pytest.fixture
def snap_with_blocked_and_scheduled() -> Snapshot:
    """A ledger with open, stale, blocked, deferred and scheduled questions."""
    return ledger_helpers.withheld()


@pytest.fixture
def blocked_or_scheduled_keys() -> Callable[[Snapshot], frozenset[QuestionKey]]:
    """The keys of a snapshot's blocked, scheduled and deferred questions."""
    return ledger_helpers.blocked_or_scheduled_keys


@pytest.fixture
def blocked_snap() -> Snapshot:
    """The payments snapshot with `CCF-1` open on the freshness of `IF-1`.

    `assess_context_knowledge` on `UCA-1|X-1` is blocked by it and
    `assess_authority` on `IF-1` holds an answer that read the same claims.
    """
    return blocked_snapshot()


@pytest.fixture
def blocked_snap_claim_revised(blocked_snap: Snapshot) -> Snapshot:
    """`blocked_snap` after `CL-1` moved to revision 1, which `CCF-1` still
    records at revision 0."""
    return claim_revised(blocked_snap)
