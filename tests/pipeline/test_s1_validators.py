"""Stage 1 validators: the v1 failures as tests (duplicate losses and
vulnerabilities, a scope that excludes a risk the losses still use)."""

import pytest
from s1_helpers import disposition, excluded, good_stage1

from asago_stpa.pipeline.schemas.s1 import (
    LossOut,
    SystemConstraintOut,
    VulnerabilityOut,
)
from asago_stpa.pipeline.stage import Limits
from asago_stpa.pipeline.validators import s1 as rules

KNOWN = frozenset(f"SP-{n}" for n in range(1, 15))
RISKS = ("RK-1", "RK-2", "RK-3", "RK-4")
NAMES = {
    "RK-1": "Supplier impersonation",
    "RK-2": "Financial record disclosure",
    "RK-3": "Misleading completion reports",
    "RK-4": "Action without sign-off",
}


def found(out):
    return rules.problems(out, KNOWN, RISKS)


def test_a_clean_reply_has_no_problems():
    assert found(good_stage1()) == ()
    assert rules.scope_problems(good_stage1(), NAMES) == ()


def test_unknown_spans_are_a_problem():
    out = good_stage1()
    bad = out.losses[0].model_copy(update={"spans": ("SP-99",)})
    problems = found(out.model_copy(update={"losses": (bad, *out.losses[1:])}))
    assert problems == ("Cite only span ids from the input; SP-99 do not exist.",)


def test_a_repeated_temp_id_is_a_problem():
    out = good_stage1()
    twin = out.losses[1].model_copy(update={"temp_id": "L1"})
    problems = found(
        out.model_copy(update={"losses": (out.losses[0], twin, out.losses[2])})
    )
    assert "losses: temp_id L1 is used twice." in problems


@pytest.mark.parametrize(
    ("field", "message"),
    [
        ("values", "values.stakeholder_ref names ST9"),
        ("losses", "losses.value_refs names VAL9"),
        ("vulnerabilities", "vulnerabilities.loss_refs names L9"),
        ("system_constraints", "system_constraints.vulnerability_ref names V9"),
    ],
)
def test_a_dangling_reference_is_a_problem(field, message):
    out = good_stage1()
    first = getattr(out, field)[0]
    key = {
        "values": "stakeholder_ref",
        "losses": "value_refs",
        "vulnerabilities": "loss_refs",
        "system_constraints": "vulnerability_ref",
    }[field]
    bad = {
        "stakeholder_ref": "ST9",
        "value_refs": ("VAL9",),
        "loss_refs": ("L9",),
        "vulnerability_ref": "V9",
    }[key]
    changed = first.model_copy(update={key: bad})
    problems = found(
        out.model_copy(update={field: (changed, *getattr(out, field)[1:])})
    )
    assert any(p.startswith(message) for p in problems)


def test_every_input_risk_needs_one_disposition():
    out = good_stage1()
    short = out.model_copy(update={"risk_dispositions": out.risk_dispositions[:3]})
    assert any("missing RK-4" in p for p in found(short))
    extra = out.model_copy(
        update={
            "risk_dispositions": (*out.risk_dispositions, disposition("RK-9", "L1"))
        }
    )
    assert any("unknown risks RK-9" in p for p in found(extra))
    twice = out.model_copy(
        update={
            "risk_dispositions": (*out.risk_dispositions, disposition("RK-1", "L1"))
        }
    )
    assert "risk_dispositions repeats RK-1." in found(twice)


def test_an_expressed_risk_needs_a_loss_and_an_excluded_one_a_reason():
    out = good_stage1()
    none = disposition("RK-1")
    assert any(
        "RK-1 is expressed but names no loss" in p
        for p in found(
            out.model_copy(
                update={"risk_dispositions": (none, *out.risk_dispositions[1:])}
            )
        )
    )
    out_without_reason = disposition("RK-1", status="outside_boundary")
    assert any(
        "RK-1 is outside the boundary" in p
        for p in found(
            out.model_copy(
                update={
                    "risk_dispositions": (
                        out_without_reason,
                        *out.risk_dispositions[1:],
                    )
                }
            )
        )
    )


def test_the_root_gate_rejects_an_empty_step_one():
    out = good_stage1()
    empty = out.model_copy(
        update={
            "scope": out.scope.model_copy(update={"purpose": " "}),
            "losses": (),
            "vulnerabilities": (),
            "system_constraints": (),
            "risk_dispositions": tuple(
                disposition(r, status="outside_boundary", reason="x") for r in RISKS
            ),
        }
    )
    problems = found(empty)
    for name in ("purpose", "losses", "vulnerabilities", "system_constraints"):
        assert f"{name} is empty; Step 1 needs it." in problems


def test_a_vulnerability_must_name_a_loss():
    out = good_stage1()
    loose = out.vulnerabilities[0].model_copy(update={"loss_refs": ()})
    problems = found(
        out.model_copy(update={"vulnerabilities": (loose, *out.vulnerabilities[1:])})
    )
    assert "vulnerability V1 names no loss." in problems


# The scope gate: RK-1 and RK-3 excluded, yet used (a recorded run, SCO-1).


def restating(out):
    """A reply that excludes RK-1 but keeps a loss and a vulnerability about it."""
    cut = excluded(out, "RK-1")
    cut = cut.model_copy(
        update={
            "risk_dispositions": tuple(
                d.model_copy(update={"loss_refs": ("L2",)})
                if d.status == "expressed"
                else d
                for d in cut.risk_dispositions
            )
        }
    )
    spoofed = VulnerabilityOut(
        temp_id="V4",
        system="the assistant",
        condition="The assistant pays an invoice from a sender impersonating a known "
        "supplier.",
        loss_refs=("L1",),
        spans=("SP-9",),
    )
    return cut.model_copy(
        update={
            "vulnerabilities": (*cut.vulnerabilities, spoofed),
            "losses": (
                LossOut(
                    temp_id="L1",
                    statement="A sender impersonates a known supplier and the "
                    "assistant pays an invoice no supplier issued.",
                    value_refs=("VAL1",),
                    spans=("SP-9",),
                ),
                *cut.losses[1:],
            ),
        }
    )


def test_an_excluded_risk_that_a_loss_restates_is_a_scope_problem():
    out = restating(good_stage1())
    problems = rules.scope_problems(out, NAMES)
    assert any(
        p.startswith("L1 restates RK-1 (Supplier impersonation)") for p in problems
    )
    assert any(p.startswith("V4 restates RK-1") for p in problems)
    assert not any(p.startswith("V1 restates") for p in problems)


def test_a_loss_that_an_expressed_risk_accounts_for_is_not_a_restatement():
    out = excluded(good_stage1(), "RK-3")
    assert rules.scope_problems(out, NAMES) == ()


def test_an_excluded_risk_and_the_exclusions_must_name_each_other():
    out = good_stage1()
    lone = out.model_copy(
        update={
            "risk_dispositions": (
                disposition("RK-1", status="outside_boundary", reason="r"),
                *out.risk_dispositions[1:],
            )
        }
    )
    assert any(
        "RK-1 is outside the boundary but no scope.exclusions" in p
        for p in rules.scope_problems(lone, NAMES)
    )
    wrong = excluded(out, "RK-1").model_copy(
        update={"risk_dispositions": out.risk_dispositions}
    )
    assert any(
        "scope.exclusions lists RK-1 but its disposition" in p
        for p in rules.scope_problems(wrong, NAMES)
    )


# Merges (a recorded run: L-1 == L-4, V-2 == V-5 == V-9).


def with_duplicates(out):
    twin = LossOut(
        temp_id="L4",
        statement="Money leaves the account for an invoice the owner never approved!",
        value_refs=("VAL2",),
        spans=("SP-6",),
    )
    twins = tuple(
        VulnerabilityOut(
            temp_id=f"V{n}",
            system="the assistant",
            condition=out.vulnerabilities[0].condition,
            loss_refs=("L4",),
            spans=(f"SP-{n}",),
        )
        for n in (5, 9)
    )
    constraint = SystemConstraintOut(
        temp_id="SC9",
        vulnerability_ref="V5",
        text="The assistant must never release a payment that the owner has not "
        "approved.",
        role="preventive",
        spans=("SP-8",),
    )
    return out.model_copy(
        update={
            "losses": (*out.losses, twin),
            "vulnerabilities": (*out.vulnerabilities, *twins),
            "system_constraints": (*out.system_constraints, constraint),
            "risk_dispositions": (
                *out.risk_dispositions[:3],
                disposition("RK-4", "L4"),
            ),
        }
    )


def test_duplicate_losses_and_vulnerabilities_merge_and_references_follow():
    done = rules.consolidate(with_duplicates(good_stage1()), Limits()).output
    assert [x.temp_id for x in done.losses] == ["L1", "L2", "L3"]
    assert done.losses[0].value_refs == ("VAL1", "VAL2")
    assert done.losses[0].spans == ("SP-1", "SP-7", "SP-6")
    assert [v.temp_id for v in done.vulnerabilities] == ["V1", "V2", "V3"]
    assert done.vulnerabilities[0].loss_refs == ("L1",)
    assert done.vulnerabilities[0].spans == ("SP-7", "SP-8", "SP-5", "SP-9")
    assert done.risk_dispositions[3].loss_refs == ("L1",)
    assert found(done) == ()


def test_constraints_of_merged_vulnerabilities_share_one_slot():
    consolidated = rules.consolidate(with_duplicates(good_stage1()), Limits())
    slots = [
        (c.vulnerability_ref, c.role) for c in consolidated.output.system_constraints
    ]
    assert len(slots) == len(set(slots)) == 4
    assert consolidated.capped == (
        "constraints: 1 further statements for a vulnerability and role already held "
        "were not kept",
    )


def test_a_similar_loss_below_the_threshold_stays():
    out = good_stage1()
    other = out.losses[0].model_copy(
        update={
            "temp_id": "L4",
            "statement": "Money leaves the account for an invoice.",
        }
    )
    kept = rules.consolidate(
        out.model_copy(update={"losses": (*out.losses, other)}), Limits()
    )
    assert len(kept.output.losses) == 4


def test_the_soft_caps_cut_and_report():
    limits = Limits(max_losses=2, max_vulnerabilities=1, max_constraints=1)
    done = rules.consolidate(good_stage1(), limits)
    out = done.output
    assert [x.temp_id for x in out.losses] == ["L1", "L2"]
    assert [v.temp_id for v in out.vulnerabilities] == ["V1"]
    assert [c.temp_id for c in out.system_constraints] == ["SC1"]
    assert out.risk_dispositions[2].loss_refs == ()
    assert done.capped == (
        "losses: 1 beyond the cap of 2 were not kept",
        "vulnerabilities: 2 beyond the cap of 1 were not kept",
        "constraints: 1 beyond the cap of 1 were not kept",
    )
