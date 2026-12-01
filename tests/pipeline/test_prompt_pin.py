"""The bundle pins the prompt text: modules and templates both."""

import shutil

from asago_stpa.pipeline import prompts


def pins():
    return dict(prompts.template_hashes())


def test_the_pin_lists_modules_and_templates_sorted_by_path():
    paths = [path for path, _ in prompts.template_hashes()]
    assert paths == sorted(paths)
    assert "pipeline/prompts/s1.py" in paths
    assert "pipeline/prompts/templates/_partials/span_rule.j2" in paths
    assert "pipeline/prompts/__init__.py" not in paths


def test_editing_a_template_changes_the_pin(tmp_path, monkeypatch):
    copy = tmp_path / "prompts"
    shutil.copytree(
        prompts.PROMPT_DIR, copy, ignore=shutil.ignore_patterns("__pycache__")
    )
    monkeypatch.setattr(prompts, "PROMPT_DIR", copy)
    before = pins()
    partial = copy / "templates" / "_partials" / "span_rule.j2"
    partial.write_text(partial.read_text() + " ")
    after = pins()
    changed = {k for k in before if before[k] != after[k]}
    assert changed == {"pipeline/prompts/templates/_partials/span_rule.j2"}


def test_adding_a_template_adds_a_pin(tmp_path, monkeypatch):
    copy = tmp_path / "prompts"
    shutil.copytree(
        prompts.PROMPT_DIR, copy, ignore=shutil.ignore_patterns("__pycache__")
    )
    monkeypatch.setattr(prompts, "PROMPT_DIR", copy)
    before = pins()
    (copy / "templates" / "extra.j2").write_text("x")
    assert set(pins()) - set(before) == {"pipeline/prompts/templates/extra.j2"}
