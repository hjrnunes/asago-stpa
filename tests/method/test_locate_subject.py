"""`locate` against the full enumeration of the knowledge check.

An action may build the one subject a key names instead of all its subjects.
That must give the very subject the enumeration gives under the key, with the
same dependencies, on the snapshot it is asked about.
"""

import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st
from rerun_helpers import checked

from asago_stpa.core import _subject_of
from asago_stpa.method.registry import by_name
from asago_stpa.model.ledger import QuestionKey

CHAIN_CHECKS = (
    "derive_ucas",
    "check_unassessed_cells",
    "check_control_conflicts",
    "render_ucas_and_constraints",
)
KNOWLEDGE_CHECK = "check_context_knowledge"
SPEC = by_name(KNOWLEDGE_CHECK)


@pytest.fixture
def pay_chained(pay_snapshot_judged):
    """The judged snapshot after the checks that give its unsafe control actions."""
    snap = pay_snapshot_judged
    for name in CHAIN_CHECKS:
        snap = checked(snap, name)
    return snap


@pytest.fixture
def pay_checked(pay_chained):
    """The same, after the knowledge check itself, so findings are held."""
    return checked(pay_chained, KNOWLEDGE_CHECK)


@pytest.fixture(params=["judged", "chained", "checked"])
def snapshot(request, pay_snapshot_judged, pay_chained, pay_checked):
    return {
        "judged": pay_snapshot_judged,
        "chained": pay_chained,
        "checked": pay_checked,
    }[request.param]


def test_every_key_of_the_enumeration_builds_the_same_subject_alone(snapshot):
    assert SPEC.locate is not None
    for subject in SPEC.enumerate(snapshot):
        assert SPEC.locate(snapshot, subject.key) == subject


def test_the_chained_snapshot_holds_pairs_to_locate(pay_chained):
    assert SPEC.enumerate(pay_chained)


def test_a_key_the_enumeration_lacks_locates_nothing(snapshot):
    assert SPEC.locate is not None
    assert SPEC.locate(snapshot, "UCA-99|X-99") is None
    assert SPEC.locate(snapshot, "") is None


@settings(
    max_examples=100,
    deadline=None,
    suppress_health_check=[HealthCheck.function_scoped_fixture],
)
@given(data=st.data())
def test_a_key_chosen_at_random_locates_what_the_enumeration_names_under_it(
    pay_chained, data
):
    subjects = SPEC.enumerate(pay_chained)
    key = data.draw(
        st.one_of(
            st.sampled_from([s.key for s in subjects]),
            st.text(max_size=12),
        )
    )
    expected = next((s for s in subjects if s.key == key), None)
    assert SPEC.locate is not None
    assert SPEC.locate(pay_chained, key) == expected


def test_the_run_finds_each_subject_as_the_enumeration_does(snapshot):
    for subject in SPEC.enumerate(snapshot):
        asked = QuestionKey(
            action=KNOWLEDGE_CHECK, subject=subject.key, scope=subject.scope
        )
        assert _subject_of(snapshot, SPEC, asked) == subject


def test_a_scope_the_subject_lacks_is_no_subject_even_when_the_key_is_found(
    pay_chained,
):
    (first, *_) = SPEC.enumerate(pay_chained)
    asked = QuestionKey(action=KNOWLEDGE_CHECK, subject=first.key, scope="other")
    with pytest.raises(ValueError, match="is no subject of"):
        _subject_of(pay_chained, SPEC, asked)
