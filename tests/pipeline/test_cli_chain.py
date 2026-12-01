"""The five stages through the command line, with a fake acquirer.

The inputs are the payments-tools case. Stage 3 reads two freshness claims for
one update, so `analyse` stops at its checkpoint with a blocked handoff; a
person's decision on the conflict lets `resolve` carry on through stages 4
and 5 to a complete handoff.
"""

import hashlib
import json
from pathlib import Path

import pytest
import s2_helpers
import s3_helpers
import s4_helpers
import s5_helpers
import yaml
from helpers import FakeAcquirer

from asago_stpa import cli
from asago_stpa.contract import validate_bundle
from asago_stpa.model.bundle import AnalysisBundle

INPUTS = Path(__file__).parents[1] / "cases" / "payments-tools" / "inputs"
ACTIONS = ("CA-1", "CA-2", "CA-3", "CA-4")


class ChainQueues(dict):
    """The reply queues of the chain; stage 5 keys are answered on first use,
    one sound reply for each use-case-agnostic UCA the run holds."""

    def __missing__(self, key: str) -> list[str]:
        assert key.startswith("stage5_uca_analysis|"), f"unscripted request {key}"
        uca_id = key.split("|")[1]
        reply = s5_helpers.reply_dict(uca_id)
        # UCA-n judges CA-n here: the owner's action reads X-1, the rest X-2.
        reply["context_knowledge"][0]["variable_ref"] = (
            "X-1" if uca_id == "UCA-4" else "X-2"
        )
        self[key] = [json.dumps(reply)]
        return self[key]


def chain_replies() -> ChainQueues:
    after_two = s2_helpers.run2(FakeAcquirer(s2_helpers.replies())).snapshot
    queues = ChainQueues(s2_helpers.replies())
    queues.update(s3_helpers.replies(after_two))
    owner = s3_helpers.owner_reply().replace('"R-3"', '"R-4"')
    queues[s3_helpers.KEYS["owner"]] = [owner]
    for action in ACTIONS:
        context = ("X-1",) if action == "CA-4" else ("X-2", "X-3")
        first = "genuine" if action == "CA-4" else "known supplier"
        hazard = s4_helpers.region(
            "not_provided", (s4_helpers.cond(context[0], first),)
        )
        queues[f"stage4_select_context|{action}|"] = [
            s4_helpers.selection(action, *context)
        ]
        queues[f"stage4_judge_action|{action}|"] = [
            s4_helpers.judgement(action, (hazard,))
        ]
    return queues


@pytest.fixture
def acquirer(monkeypatch: pytest.MonkeyPatch) -> FakeAcquirer:
    fake = FakeAcquirer({})
    fake.queues = chain_replies()
    monkeypatch.setattr(cli, "make_acquirer", lambda args, env: fake)
    return fake


def analyse(out: Path) -> int:
    return cli.main(
        [
            "analyse",
            "--use-case", str(INPUTS / "use-case.md"),
            "--risks", str(INPUTS / "risks.json"),
            "--tools", str(INPUTS / "tools.json"),
            "--tools-completeness", "complete",
            "--supporting", str(INPUTS / "supporting" / "procedures-note.md"),
            "--replay", "unused.jsonl",
            "--out", str(out),
        ]
    )  # fmt: skip


def read(path: Path) -> AnalysisBundle:
    return AnalysisBundle.model_validate_json(path.read_text())


def decision(path: Path) -> Path:
    """A resolutions file that keeps the first claim of the one open conflict."""
    bundle = read(path)
    (conflict,) = bundle.snapshot.claim_conflicts
    entry = {
        "conflict": conflict.id,
        "bundle_sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
        "claims": [list(c) for c in conflict.claims],
        "outcome": "keep",
        "keep": [conflict.claims[0][0]],
        "reason": "the monthly reading describes how the list is kept",
    }
    target = path.parent / "resolutions.yaml"
    target.write_text(yaml.safe_dump([entry]))
    return target


def test_five_stages_stop_at_the_checkpoint_then_resume_to_a_complete_handoff(
    acquirer, tmp_path, capsys
):
    first = tmp_path / "first"
    assert analyse(first) == 0
    stopped = read(first / "analysis.json")
    assert stopped.run.status == "incomplete"
    assert stopped.handoff.status == "blocked"
    assert sorted(
        r.action for r in stopped.snapshot.deterministic_runs if "freeze" in r.action
    ) == ["stage1_freeze", "stage2_freeze", "stage3_freeze"]
    assert "stages done: 1-3" in capsys.readouterr().err
    assert cli.main(["validate", str(first / "analysis.json")]) == 0
    assert validate_bundle(json.loads((first / "analysis.json").read_text())) == ()

    second = tmp_path / "second"
    code = cli.main(
        [
            "resolve",
            "--analysis", str(first / "analysis.json"),
            "--resolutions", str(decision(first / "analysis.json")),
            "--person", "maria",
            "--replay", "unused.jsonl",
            "--out", str(second),
        ]
    )  # fmt: skip
    assert code == 0
    done = read(second / "analysis.json")
    assert done.handoff.status == "complete"
    assert done.snapshot.ucas and done.snapshot.loss_scenarios
    assert done.run.status in ("closed", "closed_with_unknowns")
    assert cli.main(["validate", str(second / "analysis.json")]) == 0
