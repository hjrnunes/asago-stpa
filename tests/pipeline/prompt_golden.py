"""The prompts a stage writes for the snapshots of recorded cases, as digests.

`prompts_of(snap)` calls every prompt builder on `snap` and returns the text
under a stable key. `tests/pipeline/data/prompt_golden/<case>.json` holds the
sha256 and the length of each text. A migration that must not change a byte
(a Python string to a template) keeps the digests; a content change
regenerates them with `scripts/prompt_golden.py write` and the commit says so.
`scripts/prompt_golden.py dump DIR` writes the full texts, so two checkouts
can be compared with `diff -r`.

Register a new builder in `prompts_of` so its output is pinned too.
"""

import hashlib
import json
from collections.abc import Callable
from pathlib import Path

from helpers import scoped
from s2_helpers import good_build

from asago_stpa.model.snapshot import Snapshot
from asago_stpa.pipeline.prompts import common, s1, s2, s3, s4, s5
from asago_stpa.pipeline.stage import DEFAULT_LIMITS
from asago_stpa.pipeline.stages.s4_facts import actions_of, candidates, event_ids
from asago_stpa.pipeline.validators.s3 import controllers_of
from asago_stpa.pipeline.validators.s5 import slice_of

DATA = Path(__file__).parent / "data"
SNAPSHOTS = DATA / "prompt_snapshots"
GOLDEN = DATA / "prompt_golden"


def load(case: str) -> Snapshot:
    snap = Snapshot.model_validate_json((SNAPSHOTS / f"{case}.json").read_text())
    return scoped(snap)


def cases() -> tuple[str, ...]:
    return tuple(sorted(p.stem for p in SNAPSHOTS.glob("*.json")))


def _shared(snap: Snapshot) -> dict[str, str]:
    return {
        "common.spans": common.render_spans(snap),
        "common.risks": common.render_risks(snap),
        "common.tools": common.render_tools(snap),
    }


def _stage_one(snap: Snapshot) -> dict[str, str]:
    return {
        "s1.system": s1.SYSTEM,
        "s1.user": s1.user(snap),
        "s1.scope_correction": s1.scope_correction("BASE", "PREVIOUS", ("a", "b")),
    }


def _stage_two(snap: Snapshot) -> dict[str, str]:
    build = good_build()
    return {
        "s2.build_system": s2.BUILD_SYSTEM,
        "s2.review_system": s2.REVIEW_SYSTEM,
        "s2.scope_head": s2.scope_head(snap),
        "s2.render_purpose": s2.render_purpose(snap),
        "s2.build_user": s2.build_user(snap),
        "s2.fix_user": s2.fix_user("BASE", "PREVIOUS", ("a", "b")),
        "s2.render_structure": s2.render_structure(build),
        "s2.review_user": s2.review_user(snap, build),
    }


def _stage_three(snap: Snapshot) -> dict[str, str]:
    texts: dict[str, str] = {}
    controllers = controllers_of(snap)
    for controller in controllers:
        system, user = s3.process_model_prompt(snap, controller, DEFAULT_LIMITS)
        texts[f"s3.process_model[{controller}].system"] = system
        texts[f"s3.process_model[{controller}].user"] = user
        system, user = s3.dynamics_prompt(snap, controller)
        texts[f"s3.dynamics[{controller}].system"] = system
        texts[f"s3.dynamics[{controller}].user"] = user
    system, user = s3.coordination_prompt(snap, controllers)
    texts["s3.coordination.system"] = system
    texts["s3.coordination.user"] = user
    return texts


def _stage_four(snap: Snapshot) -> dict[str, str]:
    texts: dict[str, str] = {}
    limits = DEFAULT_LIMITS
    events = event_ids(snap)
    for action in actions_of(snap):
        pool = candidates(snap, action)
        system, user = s4.select_messages(
            snap, action, pool, limits.max_context_vars, limits.max_table_rows
        )
        texts[f"s4.select[{action.id}].system"] = system
        texts[f"s4.select[{action.id}].user"] = user
        system, user = s4.judge_messages(snap, action, pool, events)
        texts[f"s4.judge[{action.id}].system"] = system
        texts[f"s4.judge[{action.id}].user"] = user
    return texts


def _stage_five(snap: Snapshot) -> dict[str, str]:
    texts = {"s5.system": s5.SYSTEM}
    for uca in snap.ucas:
        texts[f"s5.user[{uca.id}]"] = s5.user_prompt(snap, slice_of(snap, uca.id))
    return texts


BUILDERS: tuple[Callable[[Snapshot], dict[str, str]], ...] = (
    _shared,
    _stage_one,
    _stage_two,
    _stage_three,
    _stage_four,
    _stage_five,
)


def prompts_of(snap: Snapshot) -> dict[str, str]:
    texts: dict[str, str] = {}
    for build in BUILDERS:
        texts.update(build(snap))
    return texts


def digest(text: str) -> dict[str, object]:
    return {"sha256": hashlib.sha256(text.encode()).hexdigest(), "chars": len(text)}


def digests_of(snap: Snapshot) -> dict[str, dict[str, object]]:
    return {key: digest(text) for key, text in sorted(prompts_of(snap).items())}


def golden(case: str) -> dict[str, dict[str, object]]:
    return json.loads((GOLDEN / f"{case}.json").read_text())


def write_golden() -> None:
    GOLDEN.mkdir(exist_ok=True)
    for case in cases():
        text = json.dumps(digests_of(load(case)), indent=0, sort_keys=True)
        (GOLDEN / f"{case}.json").write_text(text + "\n")


def dump(target: Path) -> None:
    """Write every prompt text as `target/<case>/<key>.txt`."""
    for case in cases():
        folder = target / case
        folder.mkdir(parents=True, exist_ok=True)
        for key, text in prompts_of(load(case)).items():
            (folder / f"{key}.txt").write_text(text)
