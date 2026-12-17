"""The Jinja2 environment of the prompt templates.

Templates hold prose only. Every list, name and number they show is prepared by
the stage's prompt module, and an undefined variable raises, so a misspelt name
fails in a test instead of printing an empty string.
"""

from jinja2 import Environment, PackageLoader, StrictUndefined

ENVIRONMENT = Environment(
    loader=PackageLoader("asago_stpa.pipeline.prompts", "templates"),
    undefined=StrictUndefined,
    autoescape=False,
    trim_blocks=True,
    lstrip_blocks=True,
    keep_trailing_newline=False,
)


def render(template: str, **values: object) -> str:
    """The text of `template` (a file name under `templates/`) with `values`."""
    return ENVIRONMENT.get_template(template).render(**values)
