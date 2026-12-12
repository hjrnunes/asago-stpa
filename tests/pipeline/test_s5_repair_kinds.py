"""Every repair rule the stage 5 validators can emit has a finding kind."""

from s5_helpers import frozen_snapshot

from asago_stpa.model.findings import RULES
from asago_stpa.model.snapshot import get
from asago_stpa.pipeline.stages import s5_scenarios
from asago_stpa.pipeline.validators import s5 as validators


def _rule_constants() -> dict[str, str]:
    return {
        name: value
        for name, value in vars(validators).items()
        if name.endswith("_RULE") and isinstance(value, str)
    }


def test_every_validator_rule_has_a_repair_kind_matching_the_registry():
    kinds = {spec.name: spec.kind for spec in RULES}
    rules = _rule_constants()
    assert validators.DIRECT_ATTACK_RULE in rules.values()
    for name, rule in rules.items():
        assert rule in s5_scenarios._REPAIR_KINDS, name
        assert s5_scenarios._REPAIR_KINDS[rule][0] == kinds[rule], name


def test_a_direct_attack_repair_is_recorded_as_a_coverage_gap_warning():
    snap = frozen_snapshot(1)
    uca = get(snap, "UCA-1")
    out = s5_scenarios._repairs(
        snap, uca, ((validators.DIRECT_ATTACK_RULE, "no direct attack"),)
    )
    (finding,) = [
        f for f in out.findings if f.rule == "scenarios.direct_attack_unmodelled"
    ]
    assert finding.kind == "coverage_gap" and finding.severity == "warning"
    assert finding.subjects == ("UCA-1",)
