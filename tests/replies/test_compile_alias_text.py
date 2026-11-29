"""The correction of a wrong alias names the field, what it takes and what the
reply put there."""

import pytest
from ledger import ledger_helpers as h
from reply_helpers import CitesRisk, answer_of

from asago_stpa.aliasing import AliasEntry, AliasError, AliasTable
from asago_stpa.logic.checks import _dangling
from asago_stpa.method.registry import by_name
from asago_stpa.model.base import RefField
from asago_stpa.model.snapshot import get, with_replaced
from asago_stpa.replies.compile import _merged, resolve_child, restore_branch

CITES = answer_of(CitesRisk)


def _entry(alias: str, namespace: str, target: str | None = None) -> AliasEntry:
    return AliasEntry(
        alias=alias, namespace=namespace, target=target or alias, label=""
    )


@pytest.fixture
def table() -> AliasTable:
    """A request that shows twelve sentences, three risks and some elements."""
    return AliasTable(
        entries=(
            *(_entry(f"R{n}", "risk", f"risk-{n}") for n in (1, 2, 3)),
            *(_entry(f"S{n}", "span", f"SP-{n}") for n in range(1, 13)),
            *(_entry(x, "element") for x in ("SC-1a", "SC-1b", "X-3", "X-7", "X-9")),
            *(_entry(x, "element") for x in ("L-1", "V-1")),
        )
    )


@pytest.fixture
def no_variables(table) -> AliasTable:
    """The request of the step that creates the first variables."""
    kept = tuple(e for e in table.entries if not e.alias.startswith("X-"))
    return AliasTable(entries=kept)


def _problem(answer, payload, table) -> str:
    with pytest.raises(AliasError) as error:
        resolve_child(answer, restore_branch(payload, answer), table)
    return str(error.value)


def test_a_sentence_id_in_a_field_of_variable_ids(table):
    answer = by_name("identify_vulnerability_variables").answer
    payload = {"kind": "answer", "existing": ["S1", "S2", "S3"], "variables": []}
    assert _problem(answer, payload, table) == (
        "answer.existing holds 'S1', which is a sentence id, and 2 more; "
        "it takes variable ids such as X-3, X-7, X-9"
    )


def test_a_constraint_id_in_a_field_of_sentence_ids(table):
    answer = by_name("identify_responsibility_constraints").answer
    payload = {
        "kind": "answer",
        "constraints": [{"statement": "s", "spans": ["SC-1a"]}],
    }
    assert _problem(answer, payload, table) == (
        "answer.constraints.0.spans holds 'SC-1a', which is a system constraint id; "
        "it takes sentence ids such as S1, S2, S3"
    )


def test_an_id_the_request_does_not_hold(table):
    payload = {"kind": "answer", "risk": "R1", "summary": "", "spans": ["ip"]}
    assert _problem(CITES, payload, table) == (
        "answer.spans holds 'ip', which is not an id of this request; "
        "it takes sentence ids such as S1, S2, S3"
    )


def test_a_risk_id_in_a_field_of_sentence_ids(table):
    payload = {"kind": "answer", "risk": "R1", "summary": "", "spans": ["R2"]}
    assert _problem(CITES, payload, table).startswith(
        "answer.spans holds 'R2', which is a risk id; it takes sentence ids"
    )


def test_each_field_with_a_bad_alias_has_its_own_clause(table):
    payload = {"kind": "answer", "risk": "S1", "summary": "", "spans": ["R1"]}
    assert _problem(CITES, payload, table) == (
        "answer.risk holds 'S1', which is a sentence id; "
        "it takes risk ids such as R1, R2, R3; "
        "answer.spans holds 'R1', which is a risk id; "
        "it takes sentence ids such as S1, S2, S3"
    )


def test_the_error_still_describes_the_first_bad_alias(table):
    payload = {"kind": "answer", "risk": "S1", "summary": "", "spans": ["R1"]}
    with pytest.raises(AliasError) as error:
        resolve_child(CITES, payload, table)
    assert (error.value.alias, error.value.expected, error.value.actual) == (
        "S1",
        "risk",
        "span",
    )


def test_a_handle_is_still_accepted_in_an_element_field(table):
    answer = by_name("identify_vulnerability_variables").answer
    payload = {"kind": "answer", "existing": ["X-3", "n1"], "variables": []}
    assert resolve_child(answer, restore_branch(payload, answer), table)


def test_the_first_failing_reply_of_the_vulnerability_variables_request(no_variables):
    payload = {
        "kind": "answer",
        "existing": [f"S{n}" for n in range(1, 13)],
        "variables": [
            {
                "handle": "n1",
                "name": "owner_approval_received",
                "domain": ["received", "not_received"],
                "spans": ["S1", "S7", "S8"],
            }
        ],
        "reason": "The listed variables cover the states the constraint references.",
        "note": None,
        "missing_input": None,
        "needs": None,
    }
    answer = by_name("identify_vulnerability_variables").answer
    assert _problem(answer, payload, no_variables) == (
        "answer.existing holds 'S1', which is a sentence id, and 11 more; "
        "it takes variable ids, and this request holds none; write [] there"
    )


def test_the_first_failing_reply_of_the_responsibility_constraints_request(table):
    payload = {
        "kind": "answer",
        "constraints": [
            {"statement": "The assistant must verify.", "spans": ["SC-1a", "SC-1b"]}
        ],
        "reason": "System constraints SC-1a and SC-1b require verification.",
        "note": None,
        "missing_input": None,
        "needs": None,
    }
    answer = by_name("identify_responsibility_constraints").answer
    assert _problem(answer, payload, table) == (
        "answer.constraints.0.spans holds 'SC-1a', which is a system constraint id, "
        "and 1 more; it takes sentence ids such as S1, S2, S3"
    )


def _dangling_messages(about: tuple[str, ...]) -> tuple[str, ...]:
    snap = h.bundle()
    holder = get(snap, "V-1")
    changed = holder.model_copy(update={"rev": holder.rev + 1, "about": about})
    return tuple(f.message for f in _dangling(with_replaced(snap, changed)))


def test_a_loss_id_in_about_says_what_about_takes():
    assert _dangling_messages(("L-1",)) == (
        "V-1.about[] names L-1, which does not resolve; "
        "L-1 is a loss id, and about[] takes variable ids",
    )


def test_an_id_no_table_holds_in_about_says_so():
    assert _dangling_messages(("X-999",)) == (
        "V-1.about[] names X-999, which does not resolve; "
        "X-999 is not held, and about[] takes variable ids",
    )


def test_a_scalar_field_that_holds_no_id_does_not_ask_for_a_list(no_variables):
    payload = {"kind": "answer", "risk": "R1", "summary": "", "spans": []}
    bare = AliasTable(
        entries=tuple(e for e in no_variables.entries if e.namespace != "risk")
    )
    assert _problem(CITES, payload, bare) == (
        "answer.risk holds 'R1', which is not an id of this request; "
        "it takes risk ids, and this request holds none"
    )


def _ref(path: str, namespace: str, *prefixes: str) -> RefField:
    return RefField(path=path, namespace=namespace, prefixes=prefixes)


def test_rules_of_one_field_take_the_prefixes_of_each() -> None:
    merged = _merged((_ref("a", "element", "X"), _ref("a", "element", "V", "X")))
    assert merged == (_ref("a", "element", "X", "V"),)


def test_a_rule_with_no_prefix_takes_any_beside_one_with_prefixes() -> None:
    assert _merged((_ref("a", "element", "X"), _ref("a", "element"))) == (
        _ref("a", "element"),
    )
    assert _merged((_ref("a", "element"), _ref("a", "element", "X"))) == (
        _ref("a", "element"),
    )


def test_rules_of_other_paths_or_namespaces_stay_apart() -> None:
    refs = (_ref("a", "element", "X"), _ref("b", "element", "X"), _ref("a", "span"))
    assert _merged(refs) == refs
