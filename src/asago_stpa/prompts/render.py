"""Rendering of one model request into a system prompt and a user prompt.

The system prompt holds the role and the rules, then one section for each term
that the questions use. The user prompt holds one section for each question: the
text of its question template, its procedure, its sources, its stop condition,
a correction when one exists and the view the question reads.

A template shows an alias for every risk, sentence and tool, never the id the
input gave it. The views already hold aliases; the renderer aliases the subject
and the scope of each key, which are the only ids it writes itself.

A view field that every question of a request shows with the same value is stated
once, in a shared section before the questions, when the family lists the field
in `SHARED_FIELDS`. The aliases belong to the request, so one alias names the
same item in the shared section and in every question.
"""

import hashlib
import re
from collections.abc import Collection, Mapping, Sequence
from typing import NamedTuple

import jinja2
from pydantic import BaseModel

from asago_stpa.aliasing import AliasTable
from asago_stpa.method.families import Family
from asago_stpa.method.spec import ActionSpec
from asago_stpa.model.ledger import QuestionKey
from asago_stpa.prompts.shared_text import Layout, lay_out
from asago_stpa.prompts.shared_text import render as render_layout
from asago_stpa.views.project import EXTENSIONS
from asago_stpa.vocabulary.load import Term, term

# Where the templates sit, relative to the package. An `ActionSpec` names its
# question template by a path that starts here.
TEMPLATE_DIR = "prompts/templates"

# One id or word of a subject or a scope. `+`, `=`, `:` and `,` separate them.
_TOKEN = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]*")

# The ids of spans and tools that a request must show under an alias.
_UNALIASED = re.compile(r"\b(?:SP|TL|TA)-[0-9]+\b")


class Section(NamedTuple):
    """One question of a request, as the templates read it.

    `label` is the key the reply answers the question under: `c1` for the first
    question, `c2` for the second.
    """

    label: str
    key: QuestionKey
    spec: ActionSpec
    view: BaseModel
    subject: str
    scope: str
    correction: str | None
    template: str


# The view fields of each family that a request states once instead of with each
# question, when all its questions show the same value. A field that varies with
# the question (its subject, the records of its subject) stays out.
SHARED_FIELDS: tuple[tuple[str, tuple[str, ...]], ...] = (
    (
        "define_purpose",
        (
            "scope",
            "stakeholders",
            "values",
            "losses",
            "spans",
            "risk_cards",
            "supporting_sources",
        ),
    ),
    (
        "identify_vulnerabilities",
        ("scope", "losses", "vulnerabilities", "risk_cards"),
    ),
    ("identify_variables", ("variables", "spans")),
    (
        "profile_controllers",
        (
            "controller",
            "responsibilities",
            "actions",
            "beliefs",
            "updates",
            "variables",
            "entities",
            "flows",
            "spans",
        ),
    ),
)


def _loader() -> jinja2.PackageLoader:
    return jinja2.PackageLoader("asago_stpa.prompts", "templates")


def environment() -> jinja2.Environment:
    """The Jinja2 environment of the packaged templates.

    A name that a template uses and the caller leaves out raises an error.
    """
    env = jinja2.Environment(
        loader=_loader(),
        undefined=jinja2.StrictUndefined,
        autoescape=False,
        keep_trailing_newline=True,
        trim_blocks=True,
        lstrip_blocks=True,
    )
    env.filters["context_text"] = context_text
    return env


# The text of a value.


def _is_group(value: object) -> bool:
    return isinstance(value, tuple | list)


def _blank(value: object) -> bool:
    return value is None or (isinstance(value, str | tuple | list) and not value)


def _nested(value: object) -> str:
    """A value inside a model: a group on one line, a model in parentheses."""
    if _is_group(value):
        return ", ".join(_nested(member) for member in value)  # type: ignore[attr-defined]
    if isinstance(value, BaseModel):
        return f"({_inline(value)})"
    return _inline(value)


def _inline(value: object) -> str:
    """A model as `name: value` pairs without the blank ones; any other value
    as `str` gives it. A string passes as given."""
    if isinstance(value, BaseModel):
        pairs = ((name, getattr(value, name)) for name in type(value).model_fields)
        return "; ".join(f"{n}: {_nested(v)}" for n, v in pairs if not _blank(v))
    return "" if value is None else str(value)


def context_text(value: object) -> str:
    """The text a template shows for a view field.

    None and an empty group give nothing. A group gives one bullet for each
    member, a model its filled fields as `name: value` pairs and a nested model
    its pairs in parentheses. A string, such as the JSON of a claim, passes as
    given. The same function serves the templates and the tests, so a field that
    a template prints is a field the tests find.
    """
    if _is_group(value):
        return "\n".join(f"- {_inline(member)}" for member in value)  # type: ignore[attr-defined]
    return _inline(value)


# The sections.


def _targets(aliases: AliasTable) -> dict[str, str]:
    """The alias of each target. When two namespaces hold one target, the
    earlier entry wins."""
    return {e.target: e.alias for e in reversed(aliases.entries)}


def _aliased(text: str, targets: Mapping[str, str]) -> str:
    """`text` with each id that has an alias replaced by it.

    Raises `ValueError` when a span or tool id is left, because the request would
    show an id that the input gave.
    """
    shown = _TOKEN.sub(lambda m: targets.get(m.group(), m.group()), text)
    left = _UNALIASED.search(shown)
    if left:
        raise ValueError(f"{left.group()} has no alias in this request")
    return shown


def _question_template(spec: ActionSpec) -> str:
    if spec.question is None:
        raise ValueError(f"{spec.name} has no question to render")
    return spec.question.removeprefix(f"{TEMPLATE_DIR}/")


def _section(
    number: int,
    child: tuple[QuestionKey, ActionSpec, BaseModel],
    targets: Mapping[str, str],
    corrections: Mapping[QuestionKey, str],
) -> Section:
    key, spec, view = child
    return Section(
        label=f"c{number}",
        key=key,
        spec=spec,
        view=view,
        subject=_aliased(key.subject, targets),
        scope=_aliased(key.scope, targets),
        correction=corrections.get(key),
        template=_question_template(spec),
    )


def _entries(specs: Sequence[ActionSpec]) -> tuple[Term, ...]:
    """The vocabulary entry of each concept the specs name, once, in the order of
    first use."""
    return tuple(
        term(name) for name in dict.fromkeys(c for s in specs for c in s.concepts)
    )


# Every judgement spec's allowed_extensions equals its family row of EXTENSIONS, so
# the intersection below drops nothing today. It guards against a future spec
# that names a kind its family view cannot add.
def has_view(family_name: str) -> bool:
    """Whether `family_name` is a request family, whose view can add kinds."""
    return family_name in dict(EXTENSIONS)


def offered_extensions(family_name: str, spec: ActionSpec) -> tuple[str, ...]:
    """The kinds of context that a model may ask for when it answers `spec`: the
    kinds `spec` names that the view of the family can add, in the order of the
    spec.

    A request that adds a kind its view lacks fails in `project`, so a model must
    never be offered one. Pass the same kinds to the reply schema as its `needs`
    choices (the `extensions` of `wire_schema`) and offer them in the system
    prompt. Then the kinds that are offered, the kinds a reply may name and the
    kinds a request can serve are one set.

    Raises `ValueError` for a family that has no view.
    """
    views = dict(EXTENSIONS)
    if family_name not in views:
        raise ValueError(f"{family_name} is not a request family")
    return tuple(kind for kind in spec.allowed_extensions if kind in views[family_name])


def remaining_extensions(
    family_name: str, spec: ActionSpec, widened: Collection[str]
) -> tuple[str, ...]:
    """The kinds of context that a question may still ask for: none once its view
    was widened with one, because a question asks once. A second ask, of that kind
    or of another, is a reply the engine corrects."""
    return () if widened else offered_extensions(family_name, spec)


def _extensions(
    family_name: str,
    children: Sequence[tuple[QuestionKey, ActionSpec, BaseModel]],
    widened: Mapping[QuestionKey, Collection[str]],
) -> tuple[str, ...]:
    """The kinds of context that some question may still ask for, once each, in
    the order of first use."""
    offered = (
        remaining_extensions(family_name, spec, widened.get(key, ()))
        for key, spec, _ in children
    )
    return tuple(dict.fromkeys(kind for group in offered for kind in group))


def _common(sections: Sequence[Section], name: str) -> bool:
    """Whether every question shows the same filled value of the view field."""
    values = [getattr(s.view, name) for s in sections]
    return bool(values[0]) and all(value == values[0] for value in values)


def shared_fields(family_name: str, sections: Sequence[Section]) -> frozenset[str]:
    """The view fields of the family that the request states once: those in
    `SHARED_FIELDS` that all its questions show with one filled value. A request
    of one question shares nothing."""
    if len(sections) < 2:
        return frozenset()
    listed = dict(SHARED_FIELDS).get(family_name, ())
    return frozenset(name for name in listed if _common(sections, name))


# The families whose request states the text its questions share once. Each of
# its questions repeats the question text, procedure and view fields of its
# siblings, and a request holds the questions of one seed or one unsafe control
# action.
DEDUPED = frozenset(
    (
        "explain_controller_causes",
        "explain_information_causes",
        "explain_path_and_process_causes",
        "assemble_scenarios",
    )
)


def _layout(
    env: jinja2.Environment, family: Family, sections: Sequence[Section]
) -> Layout | None:
    """The request with the text its questions share taken out, or None for a
    request of one question."""
    if len(sections) < 2:
        return None
    template = env.get_template(f"families/{family.name}.j2")
    texts = [
        template.render(family=family, children=[s], shared=frozenset())
        for s in sections
    ]
    return lay_out(
        texts, [s.spec.name for s in sections], [s.spec.title for s in sections]
    )


def render_request(
    family: Family,
    children: Sequence[tuple[QuestionKey, ActionSpec, BaseModel]],
    aliases: AliasTable,
    corrections: Mapping[QuestionKey, str] | None = None,
    widened: Mapping[QuestionKey, Collection[str]] | None = None,
) -> tuple[str, str]:
    """The system prompt and the user prompt of one request.

    The questions are numbered `c1`, `c2`, ... in the order of `children`, the
    keys that the reply schema uses. `corrections` maps a question key to the
    correction its question carries; a key that no child has is ignored.
    `widened` maps a question key to the kinds its view was widened with. The
    system prompt offers the kinds of `remaining_extensions` of the questions,
    once each, and drops the offer when no question has a kind left.
    The fields of `shared_fields` stand once in a shared section before the
    questions, and the system prompt says so only then. It offers the non-answer
    not_applicable only when some question may end so (`ActionSpec.not_applicable`).

    Raises `ValueError` for an id of the input that `aliases` lacks and for an
    action without a question, and `jinja2.TemplateNotFound` for a family
    without a template.
    """
    env = environment()
    targets, fixes = _targets(aliases), corrections or {}
    sections = [_section(n, c, targets, fixes) for n, c in enumerate(children, 1)]
    specs = [spec for _, spec, _ in children]
    shared = shared_fields(family.name, sections)
    layout = _layout(env, family, sections) if family.name in DEDUPED else None
    if layout is None:
        user = env.get_template(f"families/{family.name}.j2").render(
            family=family, children=sections, shared=shared
        )
    else:
        user = render_layout(layout)
    system = env.get_template("base.j2").render(
        entries=_entries(specs),
        extensions=_extensions(family.name, children, widened or {}),
        shared=bool(layout.shared_view) if layout else bool(shared),
        shared_text=bool(layout and layout.shared_frame),
        not_applicable=any(spec.not_applicable for spec in specs),
    )
    return system, user


def template_hashes() -> tuple[tuple[str, str], ...]:
    """The path and the sha256 of every template file, sorted by path.

    A path reads as an `ActionSpec.question` does: relative to the package. A
    hash covers the bytes of the file.
    """
    env, loader = environment(), _loader()
    names = (n for n in loader.list_templates() if n.endswith(".j2"))
    return tuple(
        sorted(
            (
                f"{TEMPLATE_DIR}/{name}",
                hashlib.sha256(loader.get_source(env, name)[0].encode()).hexdigest(),
            )
            for name in names
        )
    )
