"""Helpers every stage validator uses: normalisation, token Jaccard, clustering,
flattening, word counts and the check of cited spans."""

import re
from collections.abc import Callable, Collection, Iterable, Sequence

_PUNCTUATION = re.compile(r"[^\w\s]")
_SPACES = re.compile(r"\s+")
ARTICLES = ("the", "a", "an")
# A name holds at most this many leading articles, so the loop is bounded.
ARTICLE_BOUND = 4
# A reason that justifies a verdict holds at least this many words.
MIN_REASON_WORDS = 4


def normalise(text: str) -> str:
    """Lowercase, punctuation removed, whitespace collapsed."""
    return _SPACES.sub(" ", _PUNCTUATION.sub(" ", text.lower())).strip()


def blank_problems(
    label: str, pairs: Iterable[tuple[str, str | None]]
) -> tuple[str, ...]:
    """One problem when any (id, text) pair has empty or white-space text."""
    empty = tuple(item for item, text in pairs if not (text or "").strip())
    return (f"{label}: is empty for {', '.join(empty)}",) if empty else ()


def tokens(text: str) -> frozenset[str]:
    """The set of words of the normalised text."""
    return frozenset(normalise(text).split())


def jaccard(left: str, right: str) -> float:
    """The token Jaccard similarity of two texts; two empty texts are equal."""
    a, b = tokens(left), tokens(right)
    if not a and not b:
        return 1.0
    return len(a & b) / len(a | b)


def strip_articles(name: str) -> str:
    """`name` without leading articles, so `The the assistant` is `assistant`.
    A name that is only articles stays as it is."""
    words = name.strip().split()
    for _ in range(ARTICLE_BOUND):
        if len(words) > 1 and words[0].lower() in ARTICLES:
            words = words[1:]
    return " ".join(words)


def cluster[T](
    items: Sequence[T], text_of: Callable[[T], str], threshold: float
) -> tuple[tuple[int, ...], ...]:
    """Group the positions of `items` whose texts are alike.

    An item joins the first group whose first member has a Jaccard similarity of
    at least `threshold` with it, else it opens a group. Groups and members come
    in input order, so the result depends on the order of `items` only: sort them
    into canonical order first.
    """
    groups: list[list[int]] = []
    for place, item in enumerate(items):
        text = text_of(item)
        for group in groups:
            if jaccard(text_of(items[group[0]]), text) >= threshold:
                group.append(place)
                break
        else:
            groups.append([place])
    return tuple(tuple(g) for g in groups)


def flatten[T](groups: Iterable[Iterable[T]]) -> tuple[T, ...]:
    """The values of every group, in order."""
    return tuple(value for group in groups for value in group)


def union_ordered(*groups: Iterable[str]) -> tuple[str, ...]:
    """The distinct values of `groups`, in order of first appearance."""
    return tuple(dict.fromkeys(flatten(groups)))


def unknown_refs(used: Iterable[str], known: Collection[str]) -> tuple[str, ...]:
    """The sorted distinct values of `used` that `known` does not hold."""
    return tuple(sorted({u for u in used if u not in known}))


def has_min_words(text: str | None, minimum: int = MIN_REASON_WORDS) -> bool:
    """Whether `text` holds at least `minimum` words; a missing text holds none."""
    return len((text or "").split()) >= minimum


def check_spans(
    where: str, spans: Iterable[str], known: Collection[str]
) -> tuple[str, ...]:
    """One problem naming the cited spans that `known` does not hold, or none."""
    unknown = unknown_refs(spans, known)
    return (f"{where}: unknown spans {', '.join(unknown)}",) if unknown else ()


def leading_id(ref: str, known: Collection[str]) -> str:
    """The leading id of a labelled ref ("X-1 approval") when `known` holds it, else
    `ref` as it is."""
    words = ref.split(None, 1)
    return words[0] if len(words) == 2 and words[0] in known else ref


def repeated(values: Iterable[str]) -> tuple[str, ...]:
    """The sorted values that appear more than once."""
    seen: set[str] = set()
    again: set[str] = set()
    for value in values:
        (again if value in seen else seen).add(value)
    return tuple(sorted(again))
