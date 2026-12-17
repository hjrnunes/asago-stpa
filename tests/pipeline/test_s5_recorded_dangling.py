"""The recorded reply that crashed a live run: requirements cite scenarios it lacks.

A Klarna run with a reasoning model answered one UCA with a single scenario, s1,
and requirements r2 to r4 that cite s2, s3 and s4. Trimming the requirements raised
KeyError on the first of them. The reply is kept as the model wrote it.
"""

from pathlib import Path

from asago_stpa.pipeline.schemas.s5 import Stage5UcaOutput
from asago_stpa.pipeline.validators.s5 import drop_dangling, trim_requirements

RECORDED = Path(__file__).parent / "data" / "s5_klarna_dangling.json"


def reply() -> Stage5UcaOutput:
    return Stage5UcaOutput.model_validate_json(RECORDED.read_text())


def test_the_recorded_reply_cites_scenarios_it_does_not_have():
    out = reply()
    known = {s.temp_id for s in out.loss_scenarios}
    cited = {ref for r in out.requirements for ref in r.loss_scenario_refs}
    assert known == {"s1"}
    assert {"s2", "s3", "s4"} <= cited - known


def test_trimming_the_recorded_reply_does_not_crash():
    out = reply()
    trimmed, _ = trim_requirements(out)
    assert {r.temp_id for r in trimmed.requirements} <= {
        r.temp_id for r in out.requirements
    }


def test_the_last_attempt_drops_the_unknown_refs_of_the_recorded_reply():
    out = reply()
    kept, notes = drop_dangling(out)
    known = {s.temp_id for s in kept.loss_scenarios}
    assert notes
    assert all(set(r.loss_scenario_refs) <= known for r in kept.requirements)
    assert all(r.loss_scenario_refs for r in kept.requirements)
    assert len(kept.requirements) < len(out.requirements)
