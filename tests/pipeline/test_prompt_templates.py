"""The prompt templates: they render under StrictUndefined, and they ship.

A stage adds a template and registers a fixture view for it in `VIEWS`; the
tests render every template found under `templates/` with its view and fail
for a template with no view, a view with no template, or a name the view
lacks.
"""

import importlib.resources as resources
import shutil
import subprocess
import zipfile
from pathlib import Path
from types import SimpleNamespace

import pytest
from jinja2 import UndefinedError, meta

from asago_stpa.pipeline.prompts.render import ENVIRONMENT, render

PARTIAL = "_partials/span_rule.j2"

# Template name -> a view that renders it.
VIEWS: dict[str, dict[str, object]] = {
    PARTIAL: {"allowed": "SP-n ids", "forbidden": ("E-1", "R-1")},
    "s3_coordination_system.j2": {},
    "s3_coordination_user.j2": dict.fromkeys(
        (
            "allocations",
            "candidates",
            "control_flows",
            "controllers",
            "models",
            "spans",
        ),
        "x",
    ),
    "s3_process_model_system.j2": {"max_variables": 8},
    "s3_process_model_user.j2": dict.fromkeys(
        (
            "actions",
            "controller",
            "environment",
            "flows",
            "hazards",
            "responsibilities",
            "spans",
        ),
        "x",
    ),
    "s1_purpose_system.j2": {"batched": False},
    "s1_purpose_user.j2": {
        "batched": False,
        "spans": "SP-1 (d): x",
        "risks": "RA1: r",
        "tools": "t",
    },
    "s1_dispositions_system.j2": {},
    "s1_dispositions_user.j2": {
        "purpose": "p",
        "spans": "SP-1 (d): x",
        "losses": "L1: l",
        "excluded": "none",
        "risks": "RA1: r",
    },
    "s1_scope_correction_user.j2": {"base": "B", "previous": "P", "listed": "- a"},
    "s2_build_system.j2": {},
    "s2_build_user.j2": {"purpose": "p", "spans": "s", "tools": "t"},
    "s2_fix_user.j2": {"base": "B", "previous": "P", "listed": "- a"},
    "s2_review_system.j2": {},
    "s2_review_user.j2": {
        "links": "SC-1a: c",
        "purpose": "p",
        "structure": "r",
        "spans": "s",
        "tools": "t",
    },
    "s2_scope_system.j2": {"vocabulary": "play: a\nobserve: b"},
    "s2_scope_user.j2": dict.fromkeys(
        (
            "purpose",
            "entities",
            "responsibilities",
            "actions",
            "probed",
            "flows",
            "spans",
        ),
        "x",
    ),
    "s4_select_system.j2": {
        "max_vars": 5,
        "max_rows": 64,
        "fit": 3,
        "fit_rows": 27,
        "over": 4,
        "over_rows": 81,
    },
    "s4_judge_system.j2": {
        "types": "provided, not_provided",
        "continuous": False,
        "no_columns": False,
    },
    "s3_dynamics_system.j2": {},
    "s3_dynamics_user.j2": {
        "controller": "E-2 assistant (llm_agent)",
        "variables": "X-1: approval; values: approved, not approved",
        "actions": "CA-1: pay_invoice (issued under R-1)",
        "environment": "No other entity acts on this controller.",
        "items": "II-1: a message (from E-1)",
        "entities": "E-1: user (human, outside the boundary)",
        "spans": "SP-1 (doc): a sentence.",
    },
    "s4_select_user.j2": {
        "action_block": "A",
        "vulnerabilities": "V",
        "domains": "D",
        "action_id": "CA-1",
    },
    "s4_judge_user.j2": {
        "action_block": "A",
        "supervisory_gates": "none",
        "vulnerabilities": "V",
        "functions": "F",
        "rows": 4,
        "domains": "D",
        "orders": "X-1 a: lo < hi (risk)",
        "impossible": "X-1 a is hi; X-2 b is no",
        "no_columns": False,
        "event_groups": (("Other control actions (CA-*):", "CA-2: send"),),
        "sources": "S",
        "action_id": "CA-1",
    },
    "s5_risk_system.j2": {},
    "s5_risk_user.j2": {
        "uca": SimpleNamespace(id="UCA-1", type="provided", statement="does it"),
        "action": SimpleNamespace(id="CA-1", label="act"),
        "factors": ["FAC-1 [x] at E-1: a cause. Risks to judge: R1"],
        "risks": ["R1: a risk. A card."],
    },
    "s5_uca_system.j2": {
        "vocabulary": "play: a\nobserve: b",
        "observables": "  - state: post_run_state",
    },
    "s5_uca_user.j2": {
        "uca": SimpleNamespace(id="UCA-1", type="provided", statement="does it"),
        "action": SimpleNamespace(id="CA-1", label="act"),
        "cube": "X-1 (state) in ['a']",
        "constraint": "none",
        "vulns": ["V-1: a condition"],
        "seeds": ["controller_decision (the UCA occurs)"],
        "duties": [],
        "beliefs": [],
        "flows": [],
        "untrusted_direct": ["IF-2: a user message (E-1 -> E-2)"],
        "untrusted_indirect": ["IF-1: a message (E-3 -> E-1)"],
        "leaks": ["IF-3: II-2 a note (confidential) -> CA-1"],
        "causal_chains": [
            "CA-2 write (under_test) writes X-1 (state) = a, before CA-1"
        ],
        "claims": [],
        "loci": ["E-1 assistant"],
        "sentences": ["SP-1 (doc): a sentence."],
    },
}


def shipped() -> list[str]:
    root = resources.files("asago_stpa.pipeline.prompts") / "templates"
    found: list[str] = []
    stack = [("", root)]
    while stack:
        prefix, folder = stack.pop()
        for item in folder.iterdir():
            if item.is_dir():
                stack.append((f"{prefix}{item.name}/", item))
            elif item.name.endswith(".j2"):
                found.append(f"{prefix}{item.name}")
    return sorted(found)


def test_every_template_has_a_view_and_every_view_a_template():
    assert sorted(VIEWS) == shipped()


@pytest.mark.parametrize("name", shipped())
def test_a_template_renders_with_its_view_and_names_nothing_else(name):
    source = ENVIRONMENT.loader.get_source(ENVIRONMENT, name)[0]
    needed = meta.find_undeclared_variables(ENVIRONMENT.parse(source))
    assert needed <= set(VIEWS[name]), f"view lacks {sorted(needed - set(VIEWS[name]))}"
    assert render(name, **VIEWS[name]).strip()


def test_a_missing_name_fails_instead_of_rendering_empty():
    with pytest.raises(UndefinedError):
        render(PARTIAL, allowed="SP-n ids")


def test_the_span_rule_names_the_ids_it_allows_and_forbids():
    text = render(PARTIAL, allowed="SP-n ids", forbidden=("E-1", "R-1"))
    assert text == "A spans field accepts SP-n ids only; never E-1, R-1."
    bare = render(PARTIAL, allowed="SP-n ids", forbidden=())
    assert bare == "A spans field accepts SP-n ids only."


def test_the_environment_trims_blocks_and_drops_the_final_newline():
    loop = ENVIRONMENT.from_string("{% for x in xs %}\n{{ x }}\n{% endfor %}\n")
    assert loop.render(xs=("a", "b")) == "a\nb\n"
    assert ENVIRONMENT.from_string("text\n").render() == "text"


@pytest.mark.skipif(shutil.which("uv") is None, reason="uv is not installed")
def test_the_built_wheel_holds_every_template(tmp_path):
    root = Path(__file__).resolve().parents[2]
    done = subprocess.run(
        ["uv", "build", "--wheel", "--out-dir", str(tmp_path), "--offline"],
        cwd=root,
        capture_output=True,
        text=True,
    )
    if done.returncode:
        pytest.skip(f"the wheel did not build here: {done.stderr[-200:]}")
    (wheel,) = tmp_path.glob("*.whl")
    names = set(zipfile.ZipFile(wheel).namelist())
    base = "asago_stpa/pipeline/prompts/templates/"
    assert {base + name for name in shipped()} <= names
