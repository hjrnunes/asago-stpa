"""What the question of a structure action promises about the edits it allows.

The review question names the records and fields an edit may change, so the model
does not ask for an edit that the check refuses.
"""

from typing import get_args

from asago_stpa.method.structure_review import REVISABLE, EditableField
from asago_stpa.prompts.render import render_request


def test_the_review_question_names_every_kind_and_field_an_edit_may_change(
    family_request,
):
    _, text = render_request(*family_request("review_control_structure"))
    for kind in REVISABLE:
        assert kind.__name__ in text
    for field in get_args(EditableField):
        assert f"`{field}`" in text
