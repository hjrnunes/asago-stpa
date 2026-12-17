"""Lints over the source tree.

Each lint is a function over a directory, so a test can show that it reports a
broken tree as well as passing the real one.
"""

import ast
import re
from pathlib import Path

from asago_stpa.model.findings import RULES

SRC = Path(__file__).resolve().parents[2] / "src" / "asago_stpa"

REGISTERED = frozenset(rule.name for rule in RULES)
RULE_PREFIXES = frozenset(name.split(".")[0] for name in REGISTERED)

# A string such as `risks.json` has the shape of a rule name but names a file.
FILE_SUFFIXES = frozenset(
    {"json", "jsonl", "yaml", "yml", "toml", "md", "py", "j2", "txt"}
)


def _rule_literals(tree: ast.AST) -> list[str]:
    """The rule names a module spells out, in source order: the string given as
    `rule=` and any string that has the shape of a rule name under a registered
    family."""
    shaped = re.compile(rf"^({'|'.join(sorted(RULE_PREFIXES))})\.([a-z_]+)$")
    found = set()
    for node in ast.walk(tree):
        named = isinstance(node, ast.keyword) and node.arg == "rule"
        value = node.value if isinstance(node, ast.keyword) else node
        if not (isinstance(value, ast.Constant) and isinstance(value.value, str)):
            continue
        match = shaped.match(value.value)
        if (named and node.arg == "rule") or (
            match and match.group(2) not in FILE_SUFFIXES
        ):
            found.add((value.lineno, value.col_offset, value.value))
    return [text for _, _, text in sorted(found)]


def unregistered_rules(root: Path, names: frozenset[str]) -> list[tuple[str, str]]:
    """The rule literals under `root` that `names` does not hold, with the file."""
    return [
        (path.name, rule)
        for path in sorted(root.rglob("*.py"))
        for rule in _rule_literals(ast.parse(path.read_text(), filename=str(path)))
        if rule not in names
    ]


def while_loops(root: Path) -> list[tuple[str, int]]:
    """The file and line of every `while` statement under `root`."""
    return [
        (str(path.relative_to(root)), node.lineno)
        for path in sorted(root.rglob("*.py"))
        for node in ast.walk(ast.parse(path.read_text(), filename=str(path)))
        if isinstance(node, ast.While)
    ]


def test_every_finding_rule_literal_is_registered():
    assert unregistered_rules(SRC, REGISTERED) == []


def test_the_rule_lint_sees_the_literals_of_the_stages():
    spelled = {
        rule
        for path in SRC.rglob("*.py")
        for rule in _rule_literals(ast.parse(path.read_text()))
    }
    assert {"reply.ref_label_stripped", "reply.spans_record_ids"} <= spelled
    assert len(spelled) >= 20


def test_the_rule_lint_reports_an_unregistered_literal(tmp_path: Path):
    (tmp_path / "bad.py").write_text(
        'RULE = "claims.made_up"\nF = dict(rule="anything.else")\n'
    )
    (tmp_path / "ok.py").write_text(
        'RULE = "claims.conflicting"\nFILE = "risks.json"\n'
    )
    assert unregistered_rules(tmp_path, REGISTERED) == [
        ("bad.py", "claims.made_up"),
        ("bad.py", "anything.else"),
    ]


def test_the_source_tree_has_no_while_loop():
    assert while_loops(SRC) == []


def test_the_loop_lint_reports_a_while_statement(tmp_path: Path):
    (tmp_path / "loop.py").write_text("x = 1\nwhile x:\n    x = 0\n")
    (tmp_path / "fine.py").write_text("for _ in range(2):\n    pass\n")
    assert while_loops(tmp_path) == [("loop.py", 2)]
