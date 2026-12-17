import pytest
from helpers import snapshot

from asago_stpa.model.base import QuestionDeps
from asago_stpa.model.ledger import DeterministicRun
from asago_stpa.model.purpose import Loss
from asago_stpa.model.snapshot import TABLES, with_added
from asago_stpa.model.structure import InformationItem
from asago_stpa.pipeline.freeze import (
    APPEND_ONLY,
    STAGE_TABLES,
    FreezeViolation,
    check_frozen,
    frozen_digest,
    tables_of,
)


def test_every_table_has_exactly_one_owner():
    owned = [name for _, names in STAGE_TABLES for name in names]
    assert len(owned) == len(set(owned))
    expected = {name for name, _ in TABLES}
    assert set(owned) | set(APPEND_ONLY) - {"questions", "requests"} == expected
    assert not set(owned) & set(APPEND_ONLY)


def test_tables_of_an_unknown_stage_is_empty():
    assert tables_of(9) == ()
    assert "losses" in tables_of(1)


def _loss() -> Loss:
    return Loss(id="L-1", statement="s", from_values=(), from_risks=())


def test_a_stage_may_change_its_own_tables():
    before = snapshot()
    check_frozen(before, with_added(before, _loss()), 1)


def test_a_stage_may_not_change_a_table_of_another_stage():
    before = snapshot()
    with pytest.raises(FreezeViolation, match="stage 2 changed losses"):
        check_frozen(before, with_added(before, _loss()), 2)


def test_a_stage_may_not_fill_a_later_table():
    before = snapshot()
    item = InformationItem(id="II-1", label="x", describes=())
    with pytest.raises(FreezeViolation, match="information_items"):
        check_frozen(before, with_added(before, item), 1)


def _run(number: int) -> DeterministicRun:
    return DeterministicRun(
        id=f"DR-{number}",
        action="a",
        subject="",
        deps=QuestionDeps(),
        input_digest="d",
        outcome="no_output",
        outputs=(),
        findings=(),
    )


def test_an_append_only_table_may_grow():
    before = snapshot().model_copy(update={"deterministic_runs": (_run(1),)})
    after = before.model_copy(update={"deterministic_runs": (_run(1), _run(2))})
    check_frozen(before, after, 3)


def test_an_append_only_table_that_loses_a_record_is_a_violation():
    before = snapshot().model_copy(update={"deterministic_runs": (_run(1),)})
    after = before.model_copy(update={"deterministic_runs": ()})
    with pytest.raises(FreezeViolation, match="deterministic_runs"):
        check_frozen(before, after, 3)


def test_an_append_only_table_that_rewrites_a_record_is_a_violation():
    before = snapshot().model_copy(update={"deterministic_runs": (_run(1),)})
    after = before.model_copy(update={"deterministic_runs": (_run(2),)})
    with pytest.raises(FreezeViolation, match="deterministic_runs"):
        check_frozen(before, after, 3)


def test_frozen_digest_pins_the_tables_of_the_stage():
    snap = snapshot()
    other = with_added(snap, _loss())
    assert frozen_digest(snap, 1) != frozen_digest(other, 1)
    assert frozen_digest(snap, 2) == frozen_digest(other, 2)
