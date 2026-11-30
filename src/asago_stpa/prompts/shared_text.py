"""The text that the questions of one request share, stated once.

A question of the scenario step repeats the text of its siblings: its question
template, procedure, sources and stop condition when they ask the same action,
and the fields of its view that its siblings show with the same value. A request
that holds a block of text in every question of its group states the block once,
and each question keeps the blocks that are its own.

A block is a run of lines between blank lines. A question keeps its subject,
scope and correction whatever its siblings hold, so a question reads its own
subject and its own correction under its own heading.
"""

import re
from collections.abc import Sequence
from typing import NamedTuple

# The blocks that belong to one question whatever its siblings hold.
_OWN_PREFIXES = ("Subject:", "Correction:")
_LABEL = re.compile(r"Question (c[0-9]+):")
_VIEW_MARK = "View:"
_SHARED_VIEW_NOTE = "The shared context above is part of this view."
_SHARED_VIEW_HEAD = (
    "## Shared context\n\n"
    "The views of all the questions below hold the records and sentences that "
    "follow. They are stated once here; read them as part of the view of each "
    "question."
)


class Parts(NamedTuple):
    """One question split into the text before its view and the view."""

    heading: str
    head: tuple[str, ...]
    frame: tuple[str, ...]
    correction: tuple[str, ...]
    view: tuple[str, ...]


class Layout(NamedTuple):
    """A request with its shared text taken out.

    `shared_view` holds the blocks every question shows. `shared_frame` holds,
    for each action that two or more questions ask, the questions and the blocks
    of their text that they share. `children` holds what is left of each
    question, in order.
    """

    shared_view: tuple[str, ...]
    shared_frame: tuple[tuple[tuple[str, ...], str, tuple[str, ...]], ...]
    children: tuple[Parts, ...]


def _blocks(text: str) -> tuple[str, ...]:
    return tuple(b for b in re.split(r"\n\s*\n", text.strip("\n")) if b.strip())


def split(text: str) -> Parts:
    """The parts of one rendered question: the line of its heading, its subject
    and scope, the other blocks before its view, its correction and the blocks of
    its view."""
    blocks = _blocks(text)
    heading, rest = blocks[0], blocks[1:]
    at = rest.index(_VIEW_MARK)
    before, view = rest[:at], rest[at + 1 :]
    head = tuple(b for b in before if b.startswith("Subject:"))
    correction = tuple(b for b in before if b.startswith("Correction:"))
    frame = tuple(b for b in before if not b.startswith(_OWN_PREFIXES))
    return Parts(heading, head, frame, correction, view)


def _common(groups: Sequence[tuple[str, ...]]) -> tuple[str, ...]:
    """The blocks of the first group that every group holds."""
    others = [set(group) for group in groups[1:]]
    return tuple(b for b in groups[0] if all(b in other for other in others))


def _without(blocks: tuple[str, ...], taken: tuple[str, ...]) -> tuple[str, ...]:
    return tuple(b for b in blocks if b not in taken)


def _shared_frame(
    parts: Sequence[Parts], actions: Sequence[str], titles: Sequence[str]
) -> tuple[tuple[tuple[str, ...], str, tuple[str, ...]], ...]:
    """For each action that two or more questions ask, the blocks of their text
    that all of them hold."""
    found = []
    for action in dict.fromkeys(actions):
        members = [i for i, a in enumerate(actions) if a == action]
        common = _common([parts[i].frame for i in members]) if len(members) > 1 else ()
        if common:
            headings = tuple(parts[i].heading for i in members)
            found.append((headings, titles[members[0]], common))
    return tuple(found)


def _own(
    part: Parts,
    shared_view: tuple[str, ...],
    shared_frame: tuple[tuple[tuple[str, ...], str, tuple[str, ...]], ...],
) -> Parts:
    """The blocks of a question that no shared section states."""
    taken = tuple(
        block
        for headings, _, blocks in shared_frame
        if part.heading in headings
        for block in blocks
    )
    return part._replace(
        frame=_without(part.frame, taken), view=_without(part.view, shared_view)
    )


def lay_out(
    texts: Sequence[str], actions: Sequence[str], titles: Sequence[str]
) -> Layout:
    """`texts` as the questions render alone, `actions` the action each asks and
    `titles` its title. A request of one question shares nothing."""
    parts = [split(t) for t in texts]
    if len(parts) < 2:
        return Layout((), (), tuple(parts))
    shared_view = _common([p.view for p in parts])
    shared_frame = _shared_frame(parts, actions, titles)
    return Layout(
        shared_view,
        shared_frame,
        tuple(_own(p, shared_view, shared_frame) for p in parts),
    )


def _text(*groups: Sequence[str]) -> str:
    return "\n\n".join(block for group in groups for block in group)


def render(layout: Layout) -> str:
    """The text of the request: the shared context, the shared text of each
    action, then each question with what is its own."""
    out: list[str] = []
    if layout.shared_view:
        out.append(_text((_SHARED_VIEW_HEAD,), layout.shared_view))
    for headings, title, blocks in layout.shared_frame:
        labels = ", ".join(_LABEL.search(h).group(1) for h in headings)  # type: ignore[union-attr]
        out.append(_text((f"## Shared text of questions {labels}: {title}",), blocks))
    for part in layout.children:
        note = (_SHARED_VIEW_NOTE,) if layout.shared_view else ()
        out.append(
            _text(
                (part.heading,),
                part.head,
                part.frame,
                part.correction,
                (_VIEW_MARK,),
                note,
                part.view,
            )
        )
    return "\n\n".join(out) + "\n"
