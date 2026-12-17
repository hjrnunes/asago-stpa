"""No step takes the first of the allocations: the last allocation of a
responsibility decides, so a read that wants its holder asks `controller_of`."""

import ast
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / "src" / "asago_stpa"


def _first_of(node: ast.AST) -> bool:
    """Whether the node takes the first item: a call of `next` or an index 0."""
    if isinstance(node, ast.Call):
        return isinstance(node.func, ast.Name) and node.func.id == "next"
    return (
        isinstance(node, ast.Subscript)
        and isinstance(node.slice, ast.Constant)
        and node.slice.value == 0
    )


def _reads_allocations(node: ast.AST) -> bool:
    return any(
        isinstance(n, ast.Attribute) and n.attr == "allocations" for n in ast.walk(node)
    )


def first_allocation_reads(source: str) -> list[str]:
    """The functions in the source that read `allocations` and take a first item."""
    functions = (
        n
        for n in ast.walk(ast.parse(source))
        if isinstance(n, ast.FunctionDef | ast.AsyncFunctionDef)
    )
    return sorted(
        f.name
        for f in functions
        if _reads_allocations(f) and any(_first_of(n) for n in ast.walk(f))
    )


def test_no_function_of_the_package_takes_the_first_allocation():
    found = {
        f"{path.relative_to(SRC)}:{name}"
        for path in SRC.rglob("*.py")
        for name in first_allocation_reads(path.read_text())
    }
    assert found == set()


def test_the_lint_reports_a_first_item_taken_from_the_allocations():
    taken = """
def a(snap):
    return next(x for x in snap.allocations)

def b(snap):
    return sorted(snap.allocations)[0]

def c(snap):
    return [x for x in snap.allocations][-1]

def d(snap):
    return next(iter(snap.losses))
"""
    assert first_allocation_reads(taken) == ["a", "b"]
