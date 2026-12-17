"""Reads of an immutable object that several callers repeat on the same object."""

from collections import deque
from collections.abc import Callable
from functools import wraps
from typing import Any

# Few objects are read at once: the base snapshot and the trial the engine steps.
KEPT = 4


def per_object[S, T](read: Callable[[S], T]) -> Callable[[S], T]:
    """`read`, remembering its value for the last few objects it saw.

    The value must depend on the object alone, and the object must not change: a
    frozen snapshot holds tuples and frozen sets only. The memory holds the
    object itself, so an identity match is never a recycled address. The wrapped
    function stays at `__wrapped__`.
    """
    held: deque[tuple[S, Any]] = deque(maxlen=KEPT)

    @wraps(read)
    def cached(obj: S) -> T:
        for kept, value in tuple(held):
            if kept is obj:
                return value
        value = read(obj)
        held.append((obj, value))
        return value

    return cached
