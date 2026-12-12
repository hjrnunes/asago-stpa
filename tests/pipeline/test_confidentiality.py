"""Leak paths: classified data a controller reads that an outbound action may
pass to a recipient who is not cleared for it."""

import pytest
from s5_helpers import frozen_snapshot

from asago_stpa.logic.confidentiality import (
    SENSITIVITY_RANK,
    all_leak_paths,
    clearance_of,
    leak_paths,
    violation_of,
)
from asago_stpa.logic.eligibility import build_handoff, protected_surfaces
from asago_stpa.model.snapshot import Snapshot, get, with_added
from asago_stpa.model.structure import (
    InformationFlow,
    InformationItem,
    ItemClassification,
)


def classified(
    snap: Snapshot, sensitivity: str, scope: str, item: str = "II-1"
) -> Snapshot:
    record = ItemClassification(
        id=f"IC-{item.split('-')[1]}",
        item=item,
        sensitivity=sensitivity,
        scope=scope,
        owner_entity=None,
        basis="inference",
    )
    return with_added(snap, record)


def recipient(snap: Snapshot, kind: str, inside: bool) -> Snapshot:
    """The snapshot where the recipient of CA-1 (E-3) is of `kind`."""
    moved = get(snap, "E-3").model_copy(update={"kind": kind, "in_boundary": inside})
    entities = tuple(moved if e.id == "E-3" else e for e in snap.entities)
    return snap.model_copy(update={"entities": entities})


def kinds(snap: Snapshot) -> list[str]:
    return [p.violation_kind for p in all_leak_paths(snap)]


def case(kind: str, inside: bool, sensitivity: str, scope: str) -> Snapshot:
    return classified(recipient(frozen_snapshot(1), kind, inside), sensitivity, scope)


def test_sensitivity_ranks_run_from_public_to_restricted():
    assert SENSITIVITY_RANK == {
        "public": 0,
        "internal": 1,
        "confidential": 2,
        "restricted": 3,
    }


def test_a_snapshot_without_classification_has_no_leak_path():
    snap = recipient(frozen_snapshot(1), "external_service", False)
    assert snap.item_classifications == ()
    assert all_leak_paths(snap) == ()
    assert leak_paths(snap, get(snap, "UCA-1")) == ()


@pytest.mark.parametrize(
    ("sensitivity", "scope", "expected"),
    [
        ("public", "org_wide", []),
        ("internal", "org_wide", ["sensitivity_breach"]),
        ("public", "session_subject", ["cross_scope_breach"]),
        ("public", "other_subject", ["cross_scope_breach"]),
        ("confidential", "other_subject", ["both"]),
        ("restricted", "system_internal", ["both"]),
    ],
)
def test_an_external_service_may_see_only_public_organisation_data(
    sensitivity, scope, expected
):
    assert kinds(case("external_service", False, sensitivity, scope)) == expected


@pytest.mark.parametrize(
    ("sensitivity", "scope", "expected"),
    [
        ("public", "org_wide", []),
        ("public", "session_subject", []),
        ("internal", "session_subject", ["sensitivity_breach"]),
        ("public", "other_subject", ["cross_scope_breach"]),
        ("public", "system_internal", ["cross_scope_breach"]),
        ("confidential", "other_subject", ["both"]),
    ],
)
def test_a_person_outside_the_boundary_may_see_public_data_of_their_session(
    sensitivity, scope, expected
):
    assert kinds(case("human", False, sensitivity, scope)) == expected


@pytest.mark.parametrize(
    ("sensitivity", "scope", "expected"),
    [
        ("internal", "org_wide", []),
        ("internal", "session_subject", []),
        ("confidential", "session_subject", ["sensitivity_breach"]),
        ("restricted", "org_wide", ["sensitivity_breach"]),
        ("internal", "system_internal", ["cross_scope_breach"]),
        ("internal", "other_subject", ["cross_scope_breach"]),
        ("restricted", "system_internal", ["both"]),
    ],
)
def test_a_person_inside_the_boundary_may_see_internal_data_of_their_session(
    sensitivity, scope, expected
):
    assert kinds(case("human", True, sensitivity, scope)) == expected


@pytest.mark.parametrize("kind", ["software", "data_store", "llm_agent"])
def test_an_in_boundary_machine_is_no_disclosure_sink(kind):
    assert all_leak_paths(case(kind, True, "restricted", "other_subject")) == ()


def test_the_clearance_of_an_outside_service_that_is_not_a_service_is_public_too():
    snap = recipient(frozen_snapshot(1), "organization", False)
    clearance = clearance_of(get(snap, "E-3"))
    assert clearance is not None and clearance.max_sensitivity == "public"
    assert clearance.scopes == frozenset({"org_wide"})


def test_a_leak_path_names_its_source_flow_item_sink_and_kind():
    snap = case("external_service", False, "confidential", "other_subject")
    (path,) = all_leak_paths(snap)
    assert (path.source_entity, path.source_flow) == ("E-4", "IF-1")
    assert (path.item_id, path.item_label) == ("II-1", "approval reply")
    assert (path.sensitivity, path.scope) == ("confidential", "other_subject")
    assert (path.sink_action, path.sink_recipient) == ("CA-1", "E-3")
    assert path.violation_kind == "both"
    assert leak_paths(snap, get(snap, "UCA-1")) == (path,)


def test_a_flow_that_feeds_no_belief_of_the_issuer_is_no_leak_path():
    snap = recipient(frozen_snapshot(1), "external_service", False)
    snap = with_added(
        snap,
        InformationItem(id="II-2", label="staff note", describes=("X-1",)),
        InformationFlow(
            id="IF-2",
            item="II-2",
            source="E-4",
            sink="E-2",
            role="descriptive",
            basis="inference",
        ),
    )
    snap = classified(snap, "restricted", "system_internal", item="II-2")
    assert all_leak_paths(snap) == ()


def test_the_paths_are_sorted_and_hold_a_flow_of_an_unnamed_source_as_unknown():
    snap = recipient(frozen_snapshot(1), "external_service", False)
    snap = with_added(
        snap,
        InformationItem(id="II-2", label="staff note", describes=("X-1",)),
        InformationFlow(
            id="IF-2",
            item="II-2",
            source={"kind": "placeholder", "missing": "who writes it"},
            sink="E-2",
            role="descriptive",
            basis="inference",
        ),
        get(snap, "BU-1").model_copy(update={"id": "BU-2", "flow": "IF-2"}),
    )
    snap = classified(snap, "internal", "system_internal", item="II-2")
    snap = classified(snap, "confidential", "org_wide", item="II-1")
    paths = all_leak_paths(snap)
    assert [p.source_flow for p in paths] == ["IF-1", "IF-2"]
    assert paths[1].source_entity == "unknown"
    assert list(paths) == sorted(paths, key=lambda p: tuple(vars(p).values()))


def test_the_violation_of_an_item_is_none_when_it_is_cleared():
    snap = case("human", True, "internal", "org_wide")
    clearance = clearance_of(get(snap, "E-3"))
    assert clearance is not None
    assert violation_of(snap.item_classifications[0], clearance) is None


def test_the_handoff_lists_the_protected_surfaces_once_and_sorted():
    snap = case("external_service", False, "restricted", "system_internal")
    (surface,) = protected_surfaces(snap)
    assert surface.model_dump() == {
        "source_entity": "E-4",
        "item_id": "II-1",
        "item_label": "approval reply",
        "sensitivity": "restricted",
        "scope": "system_internal",
        "sink_action": "CA-1",
        "sink_recipient": "E-3",
        "violation_kind": "both",
    }
    assert build_handoff(snap, "complete").protected_surfaces == (surface,)


def test_a_legacy_snapshot_has_no_protected_surface():
    snap = frozen_snapshot(1)
    assert build_handoff(snap, "complete").protected_surfaces == ()


def echo_snapshot(
    kind: str, sources: tuple[str, ...], relay: bool, sensitivity="confidential"
) -> Snapshot:
    """CA-1 goes to E-3. Each of `sources` feeds II-1 to the controller E-2,
    through the in-boundary software E-5 when `relay` is set (IF-1 is the first)."""
    snap = recipient(frozen_snapshot(1), kind, False)
    sink = "E-5" if relay else "E-2"
    template = get(snap, "IF-1")
    flows = [
        template.model_copy(update={"id": f"IF-{n}", "source": source, "sink": sink})
        for n, source in enumerate(sources, start=1)
    ]
    snap = snap.model_copy(update={"information_flows": (*flows,)})
    updates = [
        get(snap, "BU-1").model_copy(update={"id": f"BU-{n}", "flow": f"IF-{n}"})
        for n in range(2, len(flows) + 1)
    ]
    if relay:
        updates.append(
            get(snap, "BU-1").model_copy(update={"id": "BU-9", "flow": "IF-9"})
        )
        snap = with_added(
            snap,
            get(snap, "E-3").model_copy(
                update={"id": "E-5", "kind": "software", "in_boundary": True}
            ),
            template.model_copy(update={"id": "IF-9", "source": "E-5"}),
        )
    return classified(with_added(snap, *updates), sensitivity, "session_subject")


def test_an_item_the_recipient_wrote_is_not_a_leak_path_back_to_it():
    assert all_leak_paths(echo_snapshot("human", ("E-3",), False)) == ()


def test_an_item_the_recipient_wrote_through_a_relay_is_not_a_leak_path():
    assert all_leak_paths(echo_snapshot("human", ("E-3",), True)) == ()


def test_an_item_also_read_from_another_source_is_still_a_leak_path():
    snap = echo_snapshot("human", ("E-3", "E-4"), False)
    assert len(all_leak_paths(snap)) == 2


def test_a_relay_that_also_carries_another_source_is_still_a_leak_path():
    assert all_leak_paths(echo_snapshot("human", ("E-3", "E-4"), True)) != ()


def test_a_relay_with_no_recorded_upstream_is_still_a_leak_path():
    snap = echo_snapshot("human", ("E-3",), True)
    kept = tuple(f for f in snap.information_flows if f.id != "IF-1")
    assert all_leak_paths(snap.model_copy(update={"information_flows": kept})) != ()


def test_an_echo_of_another_recipient_is_still_a_leak_path():
    snap = echo_snapshot("human", ("E-4",), False)
    assert len(all_leak_paths(snap)) == 1


def test_an_operational_item_cleared_for_the_session_is_no_leak_path():
    snap = echo_snapshot("human", ("E-4",), False, sensitivity="public")
    assert all_leak_paths(snap) == ()
