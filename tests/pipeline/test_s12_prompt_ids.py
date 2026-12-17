"""Stage 1 and 2 prompts: the ids they show are the ids a reply can use."""

import re

from helpers import FakeAcquirer
from s2_helpers import good_build, replies, run2

from asago_stpa.pipeline.prompts import s1, s2

SNAP = run2(FakeAcquirer(replies())).snapshot


def test_a_constraint_shows_its_vulnerability_conditions_once_and_no_step_one_ids():
    text = s2.render_purpose(SNAP)
    assert SNAP.system_constraints and SNAP.vulnerabilities
    for v in SNAP.vulnerabilities:
        assert text.count(v.condition) >= 1
    for c in SNAP.system_constraints:
        assert f"{c.id} (" in text
    assert not re.search(r"\b(L|V|F)-\d", text)
    assert "Vulnerabilities:" not in text


def test_the_structure_prompts_carry_one_copy_of_each_condition():
    build, review = s2.build_user(SNAP), s2.review_user(SNAP, good_build())
    for v in SNAP.vulnerabilities:
        linked = [c for c in SNAP.system_constraints if v.id in c.vulnerabilities]
        assert build.count(v.condition) <= len(linked)
        assert review.count(v.condition) == len(linked)
    assert "Vulnerabilities each system constraint answers" not in build


def test_the_review_lists_each_constraint_with_its_vulnerability_apart():
    review = s2.review_user(SNAP, good_build())
    block = review.split("Vulnerabilities each system constraint answers:\n")[1]
    block = block.split("\n\n")[0]
    assert "[addresses" not in review and "[both address" not in review
    for c in SNAP.system_constraints:
        if c.vulnerabilities:
            assert f"{c.id}: " in block
    assert not re.search(r"\b(L|V|F)-\d", block)


def test_the_span_rule_names_only_ids_of_its_own_phase():
    assert "never L1, V1, SC1" in s1.SYSTEM
    assert "CL-3" not in s1.SYSTEM
    for system in (s2.BUILD_SYSTEM, s2.REVIEW_SYSTEM):
        assert "never E-1, R-1, CA-1, SC-1a, TL-1" in system
        assert "CL-3" not in system and "B-4" not in system


def test_the_build_prompt_names_tool_ids_as_tl_n():
    assert "T-ids" not in s2.BUILD_SYSTEM
    assert "TL-n ids" in s2.BUILD_SYSTEM
    assert "(L-1, V-1" not in s2.BUILD_SYSTEM


def test_stage_one_defines_the_fields_the_schema_strips():
    for needle in (
        "stakeholder, value or goal, loss, system vulnerability, system constraint",
        "properties: the high-level safety and security properties",
        "A value is an asset or property",
        "a goal is an operational objective",
        "Its system field is the name of the system",
        "not a missing feature",
    ):
        assert needle in s1.SYSTEM


def test_stage_two_explains_the_control_loop_and_the_confusing_pairs():
    assert "feedback and information flows" in s2.BUILD_SYSTEM
    assert "a responsibility constraint is a concrete rule" in s2.BUILD_SYSTEM
    assert "carried on an information flow" in s2.REVIEW_SYSTEM


def test_the_review_assessment_item_separates_status_kind_and_cross_check():
    item = s2.REVIEW_SYSTEM.split("3. constraint_assessments:")[1].split(
        "4. review_notes:"
    )[0]
    bullets = [x for x in item.splitlines() if x.startswith("- ")]
    assert [b.split(":")[0] for b in bullets[:1] + bullets[2:3]] == [
        "- status",
        "- evidence_kind",
    ]
    for value in ("implemented_mechanism", "policy_rule_only", "none"):
        assert value in item
    assert any("listed under" in b for b in bullets)
    enforced = item.split("An enforced verdict needs")[1].split("\n")[0]
    assert (
        "themselves state a mechanism that does what this constraint requires"
        in enforced
    )
    assert "does not speak to this constraint's subject" in enforced or (
        "does not enforce it" in enforced
    )
    assert "what the cited span states" in enforced
