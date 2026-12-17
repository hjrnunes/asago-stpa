"""Errors for invariants that a correct run never breaks."""


class InvariantError(RuntimeError):
    """A loop reached a bound that a correct run never reaches.

    The message names the loop and the bound.
    """
