"""A request states the text its questions share once, and no question loses a fact.

Each recorded case holds real requests of the scenario step. The test renders
each request with the shared text taken out and the way it was before, and
compares the blocks that each question reads: its own and the shared ones that
apply to it.
"""

import json
import re
from pathlib import Path

import pytest

from asago_stpa import core
from asago_stpa.model.snapshot import Snapshot
from asago_stpa.prompts import render
from asago_stpa.prompts.shared_text import lay_out, split

CASES = Path(__file__).resolve().parents[1] / "cases"
NAMES = ("payments-tools", "payments-sparse", "klarna-degraded")
VIEW_MARK = "View:"
NOTE = "The shared context above is part of this view."


def blocks(text: str) -> list[str]:
    return [b for b in re.split(r"\n\s*\n", text.strip("\n")) if b.strip()]


def requests(name: str) -> tuple[Snapshot, list]:
    data = json.loads((CASES / name / "analysis.json").read_text())
    snap = Snapshot.model_validate(data["snapshot"])
    held = [
        q for q in snap.questions if core.by_name(q.key.action).family in render.DEDUPED
    ]
    return snap, list(core.batches(snap, held, 25))


def old_facts(user: str) -> dict[str, set[str]]:
    """The blocks of each question when each prints all its own text."""
    found = {}
    for chunk in re.split(r"(?m)^(?=## Question c)", user)[1:]:
        head, *rest = blocks(chunk)
        label = re.match(r"## Question (c\d+):", head).group(1)
        found[label] = {b for b in rest if b != VIEW_MARK}
    return found


def new_facts(user: str) -> dict[str, set[str]]:
    """The blocks each question reads in the new text: its own and the shared
    ones that name it."""
    context: set[str] = set()
    shared: list[tuple[list[str], set[str]]] = []
    own = {}
    for chunk in re.split(r"(?m)^(?=## )", user):
        if not chunk.strip():
            continue
        head, *rest = blocks(chunk)
        if head == "## Shared context":
            context = set(rest[1:])
        elif head.startswith("## Shared text of questions"):
            labels = re.findall(r"c\d+", head.split(":", 1)[0])
            shared.append((labels, set(rest)))
        else:
            label = re.match(r"## Question (c\d+):", head).group(1)
            own[label] = {b for b in rest if b not in (VIEW_MARK, NOTE)}
    return {
        label: part
        | context
        | {b for labels, bs in shared if label in labels for b in bs}
        for label, part in own.items()
    }


@pytest.mark.parametrize("name", NAMES)
def test_every_question_keeps_every_block_it_had(name, monkeypatch):
    snap, items = requests(name)
    assert any(len(item.children) > 1 for item in items)
    for item in items:
        monkeypatch.setattr(render, "DEDUPED", frozenset())
        monkeypatch.setattr(render, "SHARED_FIELDS", ())
        before = core.prepare(snap, item).user
        monkeypatch.undo()
        after = core.prepare(snap, item).user
        assert new_facts(after) == old_facts(before)
        if len(item.children) > 1:
            assert len(after) < len(before)


def test_a_request_of_one_question_is_unchanged():
    texts = [
        "## Question c1: T\n\nSubject: S\n\nbody text of the template\n\nView:\n\nfield"
    ]
    layout = lay_out(texts, ["a"], ["T"])
    assert layout.shared_view == () and layout.shared_frame == ()
    assert layout.children[0] == split(texts[0])


def test_the_subject_and_correction_stay_with_their_question():
    texts = [
        "## Question c1: T\n\nSubject: SD-1\n\nshared template text\n\n"
        "Correction: fix c1\n\nView:\n\nsame field text\n\nown1 field",
        "## Question c2: T\n\nSubject: SD-1\n\nshared template text\n\n"
        "Correction: fix c2\n\nView:\n\nsame field text\n\nown2 field",
    ]
    layout = lay_out(texts, ["a", "a"], ["T", "T"])
    assert layout.shared_view == ("same field text",)
    assert layout.shared_frame[0][2] == ("shared template text",)
    assert [p.head for p in layout.children] == [("Subject: SD-1",)] * 2
    assert [p.correction for p in layout.children] == [
        ("Correction: fix c1",),
        ("Correction: fix c2",),
    ]
