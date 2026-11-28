"""Answer types: the non-answers, request-local handles and the answer schema.

Every judgement action answers with its own content model or with one of
four typed non-answers. The `kind` field tells them apart.
"""

from typing import Annotated, Any, Literal, TypeVar

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter, field_validator

from asago_stpa.model.base import Frozen, RefField, reference_fields


class NotApplicable(Frozen):
    kind: Literal["not_applicable"]
    reason: str


class Unknown(Frozen):
    kind: Literal["unknown"]
    note: str


class NotAssessable(Frozen):
    kind: Literal["not_assessable"]
    missing_input: str


class MissingContext(Frozen):
    kind: Literal["missing_context"]
    needs: str
    missing_input: str = ""


NonAnswer = NotApplicable | Unknown | NotAssessable

# A handle names an element the same reply creates: `n1`, `n2`, ...
Handle = Annotated[str, Field(pattern=r"^n[1-9][0-9]*$")]

_Id = TypeVar("_Id")

# `HandleOr[LossId]` is a reference field that may also name a new element. The
# reference walk still finds the id alias inside the union.
HandleOr = _Id | Handle


class AnswerSchema(Frozen):
    """The reply type of one judgement action.

    `content` is the action's own answer model. Its `kind` field is
    `Literal["answer"]`. The schema accepts that model or any of the four
    typed non-answers, and no other payload.
    """

    model_config = ConfigDict(arbitrary_types_allowed=True)

    content: type[BaseModel]

    @field_validator("content")
    @classmethod
    def _content_is_an_answer(cls, content: type[BaseModel]) -> type[BaseModel]:
        kind = content.model_fields.get("kind")
        if kind is None or kind.annotation != Literal["answer"]:
            raise ValueError(f"{content.__name__} needs kind: Literal['answer']")
        return content

    def adapter(self) -> TypeAdapter[Any]:
        """The discriminated union of the content model and the non-answers."""
        union = self.content | NotApplicable | Unknown | NotAssessable | MissingContext
        return TypeAdapter(Annotated[union, Field(discriminator="kind")])

    def validate(self, payload: dict[str, Any]) -> BaseModel:
        """The typed member `payload` names, or a `ValidationError`."""
        return self.adapter().validate_python(payload)

    def references(self) -> tuple[RefField, ...]:
        """The id positions of the content model, which alias resolution fills."""
        return reference_fields(self.content)

    def json_schema(self) -> dict[str, Any]:
        """The JSON Schema of the union."""
        return self.adapter().json_schema()
