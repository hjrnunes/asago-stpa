from pathlib import Path

from asago_stpa.pipeline.obligations import (
    FAMILY_OBLIGATIONS,
    OBLIGATIONS,
    obligations_for,
)


def test_every_named_obligation_is_in_the_table():
    known = {o.name for o in OBLIGATIONS}
    for family, names in FAMILY_OBLIGATIONS.items():
        assert set(names) <= known, family
        assert len(set(names)) == len(names), family


def test_no_obligation_belongs_to_two_families():
    names = [n for ns in FAMILY_OBLIGATIONS.values() for n in ns]
    assert len(set(names)) == len(names)


def test_an_unknown_family_answers_nothing():
    assert obligations_for("no_such_family") == ()


def test_every_family_is_one_that_a_stage_asks():
    stages = Path(__file__).parents[2] / "src/asago_stpa/pipeline/stages"
    source = "".join(f.read_text() for f in stages.glob("*.py"))
    for family in FAMILY_OBLIGATIONS:
        assert f'"{family}"' in source, family
