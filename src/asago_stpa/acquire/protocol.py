"""The types that cross the boundary between the engine and an acquirer.

The engine renders a request, an acquirer carries it to a model and returns the
reply text as a submission. The engine never reads a transport detail and an
acquirer never reads a snapshot.
"""

from typing import Any, Literal, Protocol, runtime_checkable

from asago_stpa.model.base import Frozen
from asago_stpa.model.ledger import QuestionKey


class ChildInfo(Frozen):
    """What the harness knows about one child of a request.

    `child` is the reply key (`c1`, `c2`, ...). `subject_labels`,
    `restrictions` and `widened` are harness metadata: they never enter the
    prompt text. `restrictions` holds (field name, allowed values) pairs that
    narrow the reply fields of this child. `widened` lists, in order, the kinds
    of context that the view of this child was widened with.
    """

    child: str
    key: QuestionKey
    subject_labels: tuple[str, ...]
    restrictions: tuple[tuple[str, tuple[str, ...]], ...] = ()
    widened: tuple[str, ...] = ()


class RenderedRequest(Frozen):
    """One request, ready for an acquirer.

    `children` holds the question keys as `action|subject|scope`. `child_info`
    and `alias_labels` (alias, label) are harness metadata and never enter
    `system` or `user`. `reply_format` is `text` for a call that asks for plain
    text and sends no schema (the reason call of `acquire.twostep`).
    """

    request_id: str
    family: str
    children: tuple[str, ...]
    child_info: tuple[ChildInfo, ...]
    alias_labels: tuple[tuple[str, str], ...]
    system: str
    user: str
    reply_schema: dict[str, Any]
    prompt_hash: str
    schema_hash: str
    alias_hash: str
    base_rev: int
    attempt: int
    reply_format: Literal["json_schema", "text"] = "json_schema"


class Usage(Frozen):
    """The token counts a transport reports for one request."""

    input_tokens: int = 0
    output_tokens: int = 0


class CallInfo(Frozen):
    """One call of a two-step reply, as the diagnostics log keeps it. `call` is
    `reason` or `extract`; `request_id` is the id of the stage request and the
    suffix of the call, which links the call to its line of the log."""

    call: Literal["reason", "extract"]
    request_id: str
    input_tokens: int = 0
    output_tokens: int = 0
    reasoning_tokens: int | None = None
    finish_reason: str | None = None
    transport_retries: int = 0
    whitespace_cut: int | None = None
    chunks: int | None = None
    attempt_errors: tuple[str, ...] = ()
    reply_chars: int = 0


class TransportInfo(Frozen):
    """What a transport reports about a reply besides its text and token counts.

    The diagnostics log reads it. No replay line, request record or bundle holds
    it, so it changes no replay key and no byte of `analysis.json`.
    """

    finish_reason: str | None = None
    reasoning_tokens: int | None = None
    max_completion_tokens: int | None = None
    whitespace_cut: int | None = None
    chunks: int | None = None
    attempt_errors: tuple[str, ...] = ()
    calls: tuple[CallInfo, ...] = ()


class Submission(Frozen):
    """The raw reply of an acquirer to one request."""

    request_id: str
    content: str
    acquirer: str
    model_profile: str | None
    usage: Usage
    transport_retries: int = 0
    detail: TransportInfo = TransportInfo()


class TransportError(RuntimeError):
    """A transport failed after its own retries. 'notes' has one line for each
    failed try (the class, status, code and gateway message) and 'attempts' is
    the number of tries made. `calls` lists the calls of a two-step reply made so
    far, empty for a one-call reply."""

    def __init__(
        self,
        message: str,
        notes: tuple[str, ...] = (),
        attempts: int = 0,
        calls: tuple[CallInfo, ...] = (),
    ) -> None:
        super().__init__(message)
        self.notes = notes
        self.attempts = attempts
        self.calls = calls


@runtime_checkable
class Acquirer(Protocol):
    """Carries a rendered request to a model and returns its reply."""

    async def acquire(self, request: RenderedRequest) -> Submission: ...
