"""Lints over the method registry and the source tree.

Each lint is a function over data, so a test can show that it reports a broken
value as well as passing the real registry.
"""

import ast
import importlib.util
import re
from collections.abc import Iterable, Sequence
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from pydantic import ValidationError

from asago_stpa.method.registry import ACTION_SPECS
from asago_stpa.method.spec import ActionSpec
from asago_stpa.model.findings import RULES

ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / "src" / "asago_stpa"

NON_ANSWERS = ("not_applicable", "unknown", "not_assessable")
# The fields each non-answer needs besides its kind.
NON_ANSWER_FIELDS: dict[str, dict[str, str]] = {
    "not_applicable": {"reason": "r"},
    "unknown": {"note": "n"},
    "not_assessable": {"missing_input": "m"},
}


def _load_ownership() -> Any:
    """The ownership tables of the method tests, loaded by path because
    `tests/method` is not on the import path of this directory."""
    path = ROOT / "tests" / "method" / "ownership.py"
    spec = importlib.util.spec_from_file_location("method_ownership", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


OWNERSHIP = _load_ownership()
OWNERSHIP_CREATES: dict[str, frozenset[str]] = OWNERSHIP.OWNERSHIP_CREATES
OWNERSHIP_REVISES: dict[str, frozenset[str]] = OWNERSHIP.OWNERSHIP_REVISES

REGISTERED = frozenset(rule.name for rule in RULES)
RULE_PREFIXES = frozenset(name.split(".")[0] for name in REGISTERED)


def uncited(specs: Iterable[ActionSpec]) -> list[str]:
    """Names of the actions that cite nothing and are not labelled `ours`, or
    whose citation has an empty source or locator."""
    return [
        spec.name
        for spec in specs
        if not (spec.sources or spec.label == "ours")
        or any(not (c.source.strip() and c.locator.strip()) for c in spec.sources)
    ]


def without_procedure(specs: Iterable[ActionSpec]) -> list[str]:
    """Names of the actions whose procedure is empty or holds a blank step."""
    return [
        spec.name
        for spec in specs
        if not spec.procedure or any(not step.strip() for step in spec.procedure)
    ]


def refused_non_answers(
    specs: Iterable[Any], kinds: Sequence[str] = NON_ANSWERS
) -> list[tuple[str, str]]:
    """Pairs of (action, kind) where the action's answer does not read a payload
    of that non-answer kind as that kind."""
    refused = []
    for spec in specs:
        for kind in kinds:
            payload = {"kind": kind, **NON_ANSWER_FIELDS.get(kind, {})}
            try:
                member = spec.answer.validate(payload)
            except ValidationError:
                refused.append((spec.name, kind))
                continue
            if member.kind != kind:
                refused.append((spec.name, kind))
    return refused


def ownership_mismatches(
    specs: Iterable[ActionSpec],
    creates: dict[str, frozenset[str]],
    revises: dict[str, frozenset[str]],
) -> list[tuple[str, str]]:
    """Pairs of (action, column) where the spec and the table disagree; an action
    with no row disagrees."""
    found = []
    for spec in specs:
        if set(spec.creates) != creates.get(spec.name):
            found.append((spec.name, "creates"))
        if set(spec.revises) != revises.get(spec.name):
            found.append((spec.name, "revises"))
    return found


# A string such as `risks.json` has the shape of a rule name but names a file.
FILE_SUFFIXES = frozenset(
    {"json", "jsonl", "yaml", "yml", "toml", "md", "py", "j2", "txt"}
)


def _literals(tree: ast.AST) -> list[str]:
    """The rule names a module spells out, in source order: the string given as
    `rule=` and any string that has the shape of a rule name under a registered
    family."""
    shaped = re.compile(rf"^({'|'.join(sorted(RULE_PREFIXES))})\.([a-z_]+)$")
    found = []
    for node in ast.walk(tree):
        if isinstance(node, ast.keyword) and node.arg == "rule":
            node = node.value
            named = True
        else:
            named = False
        if not (isinstance(node, ast.Constant) and isinstance(node.value, str)):
            continue
        match = shaped.match(node.value)
        if named or (match and match.group(2) not in FILE_SUFFIXES):
            found.append((node.lineno, node.col_offset, node.value))
    return [value for _, _, value in sorted(set(found))]


def rule_literals(root: Path) -> list[tuple[Path, str]]:
    """Every rule name literal under `root`, with the file that holds it."""
    found = []
    for path in sorted(root.rglob("*.py")):
        tree = ast.parse(path.read_text(), filename=str(path))
        found.extend((path, rule) for rule in _literals(tree))
    return found


def unregistered_rules(root: Path, names: frozenset[str]) -> list[tuple[Path, str]]:
    """The rule literals under `root` that `names` does not hold."""
    return [(path, rule) for path, rule in rule_literals(root) if rule not in names]


def judgement_specs() -> list[ActionSpec]:
    return [spec for spec in ACTION_SPECS if spec.kind == "judgement"]


def test_every_spec_cites_a_source_or_is_ours():
    assert len(ACTION_SPECS) > 0
    assert uncited(ACTION_SPECS) == []


def test_the_citation_lint_reports_an_uncited_and_a_blank_citation():
    spec = ACTION_SPECS[0]
    bare = spec.model_copy(update={"label": "transcription", "sources": ()})
    blank = spec.model_copy(
        update={"sources": (spec.sources[0].model_copy(update={"locator": " "}),)}
    )
    ours = spec.model_copy(update={"label": "ours", "sources": ()})
    assert spec.sources
    assert uncited([bare, blank, ours, spec]) == [spec.name, spec.name]


def test_every_judgement_answer_admits_three_non_answers():
    held = judgement_specs()
    assert held
    assert refused_non_answers(held) == []


def test_the_non_answer_lint_reports_a_kind_an_answer_cannot_read():
    held = judgement_specs()
    assert refused_non_answers(held, ("unknown", "definitely_not_a_kind")) == [
        (spec.name, "definitely_not_a_kind") for spec in held
    ]
    wrong = SimpleNamespace(
        name="x", answer=SimpleNamespace(validate=lambda _: SimpleNamespace(kind="a"))
    )
    assert refused_non_answers([wrong]) == [("x", kind) for kind in NON_ANSWERS]


def test_every_spec_has_a_procedure():
    assert without_procedure(ACTION_SPECS) == []


def test_the_procedure_lint_reports_an_empty_procedure_and_a_blank_step():
    spec = ACTION_SPECS[0]
    empty = spec.model_copy(update={"procedure": ()})
    blank = spec.model_copy(update={"procedure": (*spec.procedure, "  ")})
    assert without_procedure([empty, spec, blank]) == [spec.name, spec.name]


def test_creates_and_revises_match_ownership():
    assert (
        ownership_mismatches(ACTION_SPECS, OWNERSHIP_CREATES, OWNERSHIP_REVISES) == []
    )
    for spec in ACTION_SPECS:
        assert set(spec.creates) == OWNERSHIP_CREATES[spec.name]
        assert set(spec.revises) == OWNERSHIP_REVISES[spec.name]


def test_the_ownership_lint_reports_a_changed_column_and_a_missing_row():
    spec = next(s for s in ACTION_SPECS if s.creates and s.revises)
    created = spec.model_copy(update={"creates": (*spec.creates, "Bogus")})
    revised = spec.model_copy(update={"revises": (*spec.revises, "Bogus")})
    creates = {spec.name: frozenset(spec.creates)}
    revises = {spec.name: frozenset(spec.revises)}
    assert ownership_mismatches([spec], creates, revises) == []
    assert ownership_mismatches([created], creates, revises) == [(spec.name, "creates")]
    assert ownership_mismatches([revised], creates, revises) == [(spec.name, "revises")]
    assert ownership_mismatches([spec], {}, {}) == [
        (spec.name, "creates"),
        (spec.name, "revises"),
    ]


def test_every_finding_rule_literal_is_registered():
    found = rule_literals(SRC)
    assert {rule for _, rule in found} >= {
        "purpose.wording_review",
        "inputs.risk_incomplete",
    }
    for path, rule in found:
        assert rule in REGISTERED, (path, rule)


def test_the_rule_lint_reports_an_unregistered_literal(tmp_path: Path):
    (tmp_path / "bad.py").write_text(
        'x = dict(\n    rule="bogus.not_registered",\n)\n'
        'y = "uca.not_a_rule"\n'
        'ok = dict(rule="uca.control_conflict", other="unrelated.text")\n'
        '"""A docstring that says uca.not_a_rule in passing."""\n'
    )
    assert unregistered_rules(tmp_path, REGISTERED) == [
        (tmp_path / "bad.py", "bogus.not_registered"),
        (tmp_path / "bad.py", "uca.not_a_rule"),
    ]
