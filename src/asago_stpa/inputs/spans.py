"""Sentence segmentation of source documents into cited spans.

The segmenter finds split points by iterating regex matches, never by
advancing an index by hand. A split point pairs the end of one cited unit
with the start of the next; sweeping the points in order yields trimmed,
non-overlapping units that cover every non-whitespace character once.
"""

import re

from asago_stpa.model.inputs import SourceDocument, Span

# A sentence end: `.`, `!` or `?`, then whitespace, then an uppercase letter,
# a digit or `$`. A dot inside a number (`$4.00`) never matches, because a
# digit follows it with no whitespace between.
_SENTENCE_END = re.compile(r"(?P<mark>[.!?])(?P<gap>\s+)(?P<next>[\d$A-Z])")
# A run of blank lines: at least two newlines with only spaces or tabs
# between them.
_BLANK_LINE = re.compile(r"\n(?:[ \t]*\n)+")
# A line of text, without its newline.
_LINE = re.compile(r"[^\n]+")
# The start of a list item: `-`, `*` or `1.`, then whitespace.
_ITEM_START = re.compile(r"([-*]|[0-9]+\.)\s")
# A run of whitespace, used to find the next non-whitespace character.
_WS_RUN = re.compile(r"\s*")

_ABBREVIATIONS = ("e.g.", "i.e.", "etc.", "U.S.", "vs.", "Mr.", "Ms.", "Dr.", "No.")


def _is_abbreviation(text: str, mark_end: int) -> bool:
    """Whether the unit ending at `mark_end` ends with a known abbreviation."""
    return any(text[:mark_end].endswith(abbr) for abbr in _ABBREVIATIONS)


def _inside(position: int, blocks: tuple[tuple[int, int], ...]) -> bool:
    """Whether `position` falls inside one of the `blocks` ranges."""
    return any(start <= position < end for start, end in blocks)


def _block_ranges(text: str) -> tuple[tuple[int, int], ...]:
    """The trimmed (start, end) of every list-item or table-row line."""
    ranges: list[tuple[int, int]] = []
    for match in _LINE.finditer(text):
        line = match.group()
        stripped = line.strip()
        if not stripped:
            continue
        start = match.start() + (len(line) - len(line.lstrip()))
        end = match.start() + len(line.rstrip())
        if _ITEM_START.match(stripped) is not None or stripped.startswith("|"):
            ranges.append((start, end))
    return tuple(ranges)


def _first_content(text: str, position: int) -> int | None:
    """The first non-whitespace offset at or after `position`, else None."""
    end = _WS_RUN.match(text, position).end()
    return None if end == len(text) else end


def _sentence_splits(
    text: str, blocks: tuple[tuple[int, int], ...]
) -> frozenset[tuple[int, int]]:
    """Split pairs from sentence ends, as (unit end, next unit start)."""
    found: set[tuple[int, int]] = set()
    for match in _SENTENCE_END.finditer(text):
        mark_end = match.end("mark")
        if _inside(mark_end - 1, blocks) or _is_abbreviation(text, mark_end):
            continue
        found.add((mark_end, match.start("next")))
    return frozenset(found)


def _block_splits(
    text: str, blocks: tuple[tuple[int, int], ...]
) -> frozenset[tuple[int, int]]:
    """Split pairs around list items and table rows, one unit per line."""
    found: set[tuple[int, int]] = set()
    for start, end in blocks:
        found.add((len(text[:start].rstrip()), start))
        after = _first_content(text, end)
        if after is not None:
            found.add((end, after))
    return frozenset(found)


def _blank_splits(text: str) -> frozenset[tuple[int, int]]:
    """Split pairs at blank lines, which separate paragraphs."""
    found: set[tuple[int, int]] = set()
    for match in _BLANK_LINE.finditer(text):
        after = _first_content(text, match.end())
        if after is not None:
            found.add((len(text[: match.start()].rstrip()), after))
    return frozenset(found)


def _splits(text: str) -> frozenset[tuple[int, int]]:
    """Every split pair in `text`, from all three rule families."""
    blocks = _block_ranges(text)
    return (
        _sentence_splits(text, blocks)
        | _block_splits(text, blocks)
        | _blank_splits(text)
    )


def _boundaries(text: str) -> tuple[tuple[int, int], ...]:
    """The trimmed (start, end) of every cited unit, in order.

    The units hold every non-whitespace character of `text` exactly once and
    never overlap.
    """
    units: list[tuple[int, int]] = []
    begin = len(text) - len(text.lstrip())
    for end, start in sorted(_splits(text)):
        if end > begin:
            units.append((begin, end))
        begin = max(begin, start)
    tail = len(text.rstrip())
    if begin < tail:
        units.append((begin, tail))
    return tuple(units)


def segment(doc: SourceDocument, first_id: int) -> tuple[Span, ...]:
    """Split `doc` into sentence spans, numbered `SP-<n>` from `first_id`.

    `start` and `end` are character offsets into `doc.text`, and
    `doc.text[start:end]` equals the span's text.
    """
    text = doc.text
    return tuple(
        Span(
            id=f"SP-{number}",
            document=doc.id,
            start=start,
            end=end,
            text=text[start:end],
        )
        for number, (start, end) in enumerate(_boundaries(text), start=first_id)
    )
