"""The stage interface: what a stage receives, what it returns, how it is registered.

A stage is one async function from a frozen snapshot to a new snapshot. It reads
only records of earlier stages and the input, asks the model through
`asago_stpa.pipeline.calls`, and returns the snapshot with its own tables
filled. The runner (`dag.py`) owns ordering, the freeze rule, request
accounting and budgets; a stage never touches them.
"""

import asyncio
import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field

from pydantic import Field

from asago_stpa.acquire.protocol import Acquirer, RenderedRequest, Submission
from asago_stpa.logic.claim_state import open_conflicts
from asago_stpa.model.base import Frozen
from asago_stpa.model.ledger import Budgets, RequestRecord
from asago_stpa.model.snapshot import Snapshot

LOG = logging.getLogger("asago_stpa.budget")
# The share of the token cap at which the run warns, once.
TOKEN_WARN_SHARE = 0.8


class Limits(Frozen):
    """The bounds the stages apply. A stage reads them from the context so a
    test or a profile can change one without editing the stage."""

    concurrency: int = Field(default=4, ge=1, le=8)
    stage4_votes: int = Field(default=3, ge=1, le=5)
    max_losses: int = 12
    max_vulnerabilities: int = 12
    max_constraints: int = 24
    max_variables: int = 12
    max_context_vars: int = 5
    max_table_rows: int = 64
    dedup_jaccard: float = 0.90
    factor_jaccard: float = 0.85


def has_open_conflicts(snap: Snapshot) -> bool:
    """The stage 3 checkpoint: stop while a claim conflict is open."""
    return bool(open_conflicts(snap))


class StageBlocked(RuntimeError):
    """A stage cannot produce its output even after its retries, such as a root
    gate that stays empty. The run stops `incomplete` with the reason on an
    open question; no later stage runs."""


DEFAULT_LIMITS = Limits()


@dataclass
class Meter:
    """The request and token account of one run, shared by every call.

    A call reserves a request before it goes out, so the request cap is exact
    under concurrency. Tokens are known only after a reply, so the token cap can
    be passed by the calls in flight. `exhausted` and `aborted` tell the runner
    to stop after the stage; the calls themselves never raise across tasks.
    """

    budgets: Budgets
    requests: int = 0
    tokens: int = 0
    exhausted: bool = False
    token_warned: bool = False
    aborted: str | None = None
    transport_failed: bool = False
    records: dict[str, RequestRecord] = field(default_factory=dict)

    def reserve(self) -> bool:
        """Take one request from the budget; False, with `exhausted` set, when
        the request or token cap leaves no room."""
        if self.aborted is not None:
            return False
        if (
            self.requests >= self.budgets.max_requests
            or self.tokens >= self.budgets.max_tokens
        ):
            self.exhausted = True
            return False
        self.requests += 1
        return True

    def settle(self, record: RequestRecord) -> None:
        self.tokens += record.input_tokens + record.output_tokens
        self.records[record.request_id] = record
        self.warn_near_token_cap()

    def warn_near_token_cap(self) -> None:
        """Log once per run when the tokens used reach 80% of the cap."""
        cap = self.budgets.max_tokens
        if self.token_warned or self.tokens < cap * TOKEN_WARN_SHARE:
            return
        self.token_warned = True
        LOG.warning(
            "token budget: %d of %d tokens used (%d%%); the run stops at the cap",
            self.tokens,
            cap,
            self.tokens * 100 // cap,
        )

    def abort(self, message: str, *, transport: bool = False) -> None:
        """Stop the run; the first message stays. `transport` says the acquirer
        failed on the wire, not on a replay miss."""
        if self.aborted is None:
            self.aborted = message
            self.transport_failed = transport


@dataclass(frozen=True)
class RequestNote:
    """What an observer learns about one finished model request."""

    request: RenderedRequest
    outcome: str
    submission: Submission | None
    error: str | None = None
    problems: tuple[str, ...] = ()
    failure: Exception | None = None


Observer = Callable[[RequestNote], None]


@dataclass(frozen=True)
class StageContext:
    """Everything a stage may use besides the snapshot."""

    acquirer: Acquirer
    meter: Meter
    semaphore: asyncio.Semaphore
    limits: Limits = DEFAULT_LIMITS
    observer: Observer | None = None


StageFn = Callable[[Snapshot, StageContext], Awaitable[Snapshot]]
Checkpoint = Callable[[Snapshot], bool]


@dataclass(frozen=True)
class StageSpec:
    """One stage as the runner sees it.

    `number` is 1 to 5 (stage 0, the input seeding, is the initial snapshot).
    `checkpoint`, when set, is asked on the frozen snapshot after the stage;
    True stops the run cleanly there (stage 3: open claim conflicts).
    """

    number: int
    name: str
    run: StageFn
    checkpoint: Checkpoint | None = None
