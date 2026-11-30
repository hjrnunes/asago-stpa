"""Tests for the revision-bound resolution input path."""

import re
from pathlib import Path

import pytest
import yaml
from logic.logic_helpers import freshness_claim, status_of
from resolve_helpers import (
    EFFECT_PAIR,
    PAIR,
    PRODUCER_ANSWER,
    producer_snapshot,
    with_effect_conflict,
)

from asago_stpa.logic.claim_state import active_claims, open_conflicts
from asago_stpa.logic.ledger_state import refresh_blocks
from asago_stpa.model.base import QuestionDeps
from asago_stpa.model.claims import ClaimResolution
from asago_stpa.model.snapshot import Snapshot
from asago_stpa.resolve import (
    ResolutionEntry,
    compile_resolution,
    load_resolutions,
    resolve,
)

SHA = "ab" * 32

# The decision as a person writes it in `resolutions.yaml`.
KEEP = {
    "conflict": "CCF-1",
    "bundle_sha256": SHA,
    "claims": [["CL-1", 0], ["CL-2", 0]],
    "outcome": "keep",
    "keep": ["CL-1"],
    "reason": "procedures note is old",
}

# The same decision for the conflict `with_effect_conflict` adds.
KEEP_EFFECT = KEEP | {
    "conflict": "CCF-2",
    "claims": [["CL-3", 0], ["CL-4", 0]],
    "keep": ["CL-3"],
}

# Names the entry of a person may not carry.
NOT_PEOPLE = ("", "llm", "replay", "scripted")

# Anchored, so a message with text around it does not match.
ANOTHER_ANALYSIS = "^resolution made on another analysis$"
STALE = "^stale decision: CCF-1 claims changed$"
NOT_OPEN = "^CCF-1 is not open$"
EMPTY_PERSON = "^person must not be empty$"

BLOCKED_ROW = "assess_context_knowledge|UCA-1|X-1|claims"
ANSWERED_ROW = "assess_authority|IF-1|claims"


def keep_entry(**changes: object) -> ResolutionEntry:
    """The decision `KEEP` as an entry, with `changes` applied."""
    return ResolutionEntry.model_validate(KEEP | changes)


def write_yaml(directory: Path, data: object) -> Path:
    """Write `data` as `resolutions.yaml` in `directory`."""
    path = directory / "resolutions.yaml"
    path.write_text(yaml.safe_dump(data), encoding="utf-8")
    return path


def statuses(snap: Snapshot) -> dict[str, str]:
    """The status of each ledger question, by its key."""
    return {q.key.text(): q.status for q in snap.questions}


def finding_statuses(snap: Snapshot) -> dict[str, str]:
    """The status of each finding, by its id."""
    return {f.id: f.status for f in snap.findings}


def assert_rejected(
    snap: Snapshot,
    entries: list[ResolutionEntry],
    message: str,
    person: str = "maria",
    bundle_sha256: str = SHA,
) -> None:
    """`resolve` raises `ValueError` matching `message` and leaves `snap` as is."""
    before = snap.model_dump_json()
    with pytest.raises(ValueError, match=message):
        resolve(snap, entries, person=person, bundle_sha256=bundle_sha256)
    assert snap.model_dump_json() == before


# The tests the task names.


def test_resolution_unblocks_and_marks_stale(blocked_snap, tmp_path):
    entries = load_resolutions(write_yaml(tmp_path, [KEEP]))
    snap = resolve(blocked_snap, entries, person="maria", bundle_sha256=SHA)
    assert not open_conflicts(snap)
    assert status_of(snap, "assess_context_knowledge", "UCA-1|X-1") == "stale"


def test_decision_on_another_analysis_is_rejected(blocked_snap):
    with pytest.raises(ValueError, match="another analysis"):
        resolve(
            blocked_snap,
            [keep_entry(bundle_sha256="0" * 64)],
            person="maria",
            bundle_sha256=SHA,
        )


def test_stale_decision_is_rejected(blocked_snap_claim_revised):
    with pytest.raises(ValueError, match="stale decision"):
        resolve(
            blocked_snap_claim_revised,
            [keep_entry(claims=(("CL-1", 0), ("CL-2", 0)))],
            person="maria",
            bundle_sha256=SHA,
        )


def test_acquirer_names_cannot_resolve(blocked_snap):
    with pytest.raises(ValueError):
        resolve(blocked_snap, [keep_entry()], person="llm", bundle_sha256=SHA)


# One written decision, from the file to the rejected variants.


def test_a_decision_binds_to_the_analysis_and_claim_revisions_it_saw(
    blocked_snap, blocked_snap_claim_revised, tmp_path
):
    entries = load_resolutions(write_yaml(tmp_path, [KEEP]))
    before = blocked_snap.model_dump_json()

    resolved = resolve(blocked_snap, entries, person="maria", bundle_sha256=SHA)
    assert len(open_conflicts(resolved)) == 0
    assert status_of(resolved, "assess_context_knowledge", "UCA-1|X-1") == "stale"

    rejections = (
        (resolved, entries, "maria", SHA, NOT_OPEN),
        (
            blocked_snap,
            [keep_entry(bundle_sha256="0" * 64)],
            "maria",
            SHA,
            ANOTHER_ANALYSIS,
        ),
        (
            blocked_snap_claim_revised,
            entries,
            "maria",
            SHA,
            STALE,
        ),
        *((blocked_snap, entries, who, SHA, "person") for who in NOT_PEOPLE),
    )
    for snap, decided, person, sha, message in rejections:
        with pytest.raises(ValueError, match=message):
            resolve(snap, decided, person=person, bundle_sha256=sha)
        assert blocked_snap.model_dump_json() == before


# What a resolution changes.


def test_resolution_marks_only_the_questions_that_read_the_pair(blocked_snap):
    snap = resolve(blocked_snap, [keep_entry()], person="maria", bundle_sha256=SHA)
    before, after = statuses(blocked_snap), statuses(snap)

    assert before[BLOCKED_ROW] == "blocked_conflict"
    assert before[ANSWERED_ROW] == "answered"
    reading = {BLOCKED_ROW, ANSWERED_ROW}
    assert {key for key, status in after.items() if status == "stale"} == reading
    assert {k: v for k, v in after.items() if k not in reading} == {
        k: v for k, v in before.items() if k not in reading
    }
    waiting = next(q for q in snap.questions if q.key.text() == BLOCKED_ROW)
    assert waiting.blocked_by == ()
    assert finding_statuses(blocked_snap) == {"FND-1": "open"}
    assert finding_statuses(snap) == {"FND-1": "stale"}


def test_resolution_keeps_the_claim_it_names(blocked_snap):
    snap = resolve(blocked_snap, [keep_entry()], person="maria", bundle_sha256=SHA)
    assert [c.id for c in active_claims(snap, "IF-1", "freshness")] == ["CL-1"]


def test_resolve_leaves_its_input_unchanged(blocked_snap):
    before = blocked_snap.model_dump_json()
    resolve(blocked_snap, [keep_entry()], person="maria", bundle_sha256=SHA)
    assert blocked_snap.model_dump_json() == before


def test_no_entries_resolve_nothing(blocked_snap):
    snap = resolve(blocked_snap, [], person="maria", bundle_sha256=SHA)
    assert snap.claim_resolutions == ()
    assert open_conflicts(snap) == open_conflicts(blocked_snap)
    assert "stale" not in statuses(snap).values()
    assert finding_statuses(snap) == {"FND-1": "open"}


def test_another_open_conflict_keeps_blocking_its_questions(blocked_snap):
    snap = with_effect_conflict(blocked_snap)
    after = resolve(snap, [keep_entry()], person="maria", bundle_sha256=SHA)

    assert [c.id for c in open_conflicts(after)] == ["CCF-2"]
    rows = {q.key.action: q for q in after.questions}
    assert rows["assess_both"].status == "blocked_conflict"
    assert rows["assess_both"].blocked_by == ("CCF-2",)
    assert rows["assess_effect"].status == "blocked_conflict"
    assert rows["assess_effect"].blocked_by == ("CCF-2",)
    assert rows["assess_authority"].status == "stale"
    assert finding_statuses(after) == {"FND-1": "stale", "FND-2": "open"}


def test_entries_apply_in_order_and_each_marks_its_pair(blocked_snap):
    snap = with_effect_conflict(blocked_snap)
    entries = [keep_entry(), ResolutionEntry.model_validate(KEEP_EFFECT)]
    after = resolve(snap, entries, person="maria", bundle_sha256=SHA)

    assert open_conflicts(after) == ()
    assert [(r.id, r.conflict) for r in after.claim_resolutions] == [
        ("RES-1", "CCF-1"),
        ("RES-2", "CCF-2"),
    ]
    rows = {q.key.action: q.status for q in after.questions}
    assert rows["assess_both"] == "stale"
    assert rows["assess_effect"] == "stale"
    assert rows["assess_authority"] == "stale"
    assert finding_statuses(after) == {"FND-1": "stale", "FND-2": "stale"}


def test_a_second_entry_for_one_conflict_is_not_open(blocked_snap):
    assert_rejected(blocked_snap, [keep_entry(), keep_entry()], NOT_OPEN)


def test_a_later_rejected_entry_rejects_the_whole_call(blocked_snap):
    snap = with_effect_conflict(blocked_snap)
    late = ResolutionEntry.model_validate(KEEP_EFFECT | {"bundle_sha256": "1" * 64})
    assert_rejected(snap, [keep_entry(), late], ANOTHER_ANALYSIS)


def test_withdraw_leaves_no_active_claim(blocked_snap):
    entry = keep_entry(outcome="withdraw", keep=())
    snap = resolve(blocked_snap, [entry], person="maria", bundle_sha256=SHA)
    assert open_conflicts(snap) == ()
    assert active_claims(snap, "IF-1", "freshness") == ()


def test_replace_entry_from_a_file_adds_its_new_claim(blocked_snap, tmp_path):
    new = freshness_claim("CL-9", 1, "day", subject="IF-1")
    replace = KEEP | {
        "outcome": "replace",
        "keep": [],
        "new_claims": [new.model_dump(mode="json")],
    }
    entries = load_resolutions(write_yaml(tmp_path, [replace]))
    snap = resolve(blocked_snap, entries, person="maria", bundle_sha256=SHA)

    assert open_conflicts(snap) == ()
    assert [c.id for c in active_claims(snap, "IF-1", "freshness")] == ["CL-3"]
    assert snap.claim_resolutions[0].new_claims[0].derived_from[0].ref == "RES-1"


# The question whose answer made the claims of a resolved conflict.


def producer(snap: Snapshot):
    """The ledger row of the question that waited on `CCF-1` with its own answer."""
    return next(q for q in snap.questions if q.key.text() == BLOCKED_ROW)


def replace_entry(tmp_path: Path, outcome: str) -> list[ResolutionEntry]:
    new = freshness_claim("CL-9", 1, "day", subject="IF-1")
    data = KEEP | {
        "outcome": outcome,
        "keep": [],
        "new_claims": [new.model_dump(mode="json")],
    }
    return list(load_resolutions(write_yaml(tmp_path, [data])))


def test_a_keep_leaves_the_producer_answered(tmp_path):
    before = producer_snapshot(attempts=2)
    snap = resolve(before, [keep_entry()], person="maria", bundle_sha256=SHA)

    row = producer(snap)
    assert (row.status, row.answer, row.attempts) == ("answered", PRODUCER_ANSWER, 2)
    assert row.blocked_by == ()
    assert [c.id for c in active_claims(snap, "IF-1", "freshness")] == ["CL-1"]
    assert open_conflicts(snap) == ()


def test_a_keep_still_stales_the_readers_of_the_pair(blocked_snap):
    snap = resolve(
        producer_snapshot(), [keep_entry()], person="maria", bundle_sha256=SHA
    )
    assert statuses(snap)[ANSWERED_ROW] == "stale"
    assert finding_statuses(snap) == {"FND-1": "stale"}


@pytest.mark.parametrize("outcome", ["replace", "narrow_scopes"])
def test_a_replacement_leaves_the_producer_answered(tmp_path, outcome):
    entries = replace_entry(tmp_path, outcome)
    snap = resolve(producer_snapshot(), entries, person="maria", bundle_sha256=SHA)

    assert producer(snap).status == "answered"
    assert producer(snap).blocked_by == ()
    assert open_conflicts(snap) == ()


def test_a_withdrawal_asks_the_producer_again():
    entry = keep_entry(outcome="withdraw", keep=())
    snap = resolve(
        producer_snapshot(attempts=2), [entry], person="maria", bundle_sha256=SHA
    )

    row = producer(snap)
    assert (row.status, row.attempts, row.blocked_by) == ("stale", 0, ())


def test_a_producer_held_by_another_conflict_stays_blocked():
    snap = with_effect_conflict(producer_snapshot())
    held = tuple(
        q.model_copy(
            update={
                "blocked_by": ("CCF-1", "CCF-2"),
                "deps": QuestionDeps(claims=frozenset({PAIR, EFFECT_PAIR})),
            }
        )
        if q.key.text() == BLOCKED_ROW
        else q
        for q in snap.questions
    )
    snap = snap.model_copy(update={"questions": held})
    after = resolve(snap, [keep_entry()], person="maria", bundle_sha256=SHA)

    row = producer(after)
    assert row.status == "blocked_conflict"
    assert row.blocked_by == ("CCF-2",)


def test_an_answer_that_made_no_claim_of_the_conflict_does_not_settle_the_question(
    blocked_snap,
):
    answered = blocked_snap.model_copy(
        update={
            "questions": tuple(
                q.model_copy(update={"answer": "ANS-7"})
                if q.status == "blocked_conflict"
                else q
                for q in blocked_snap.questions
            )
        }
    )
    snap = resolve(answered, [keep_entry()], person="maria", bundle_sha256=SHA)
    assert producer(snap).status == "stale"


def test_the_resolved_snapshot_is_a_fixed_point_of_the_block_refresh():
    snap = resolve(
        producer_snapshot(), [keep_entry()], person="maria", bundle_sha256=SHA
    )

    assert refresh_blocks(snap) == snap
    assert Snapshot.model_validate_json(snap.model_dump_json()) == snap


# Compiling one entry.


def test_compile_resolution_builds_the_resolution(blocked_snap):
    res = compile_resolution(blocked_snap, keep_entry(), "maria", SHA)
    assert res == ClaimResolution(
        id="RES-1",
        conflict="CCF-1",
        against=(("CL-1", 0), ("CL-2", 0)),
        outcome="keep",
        keep=("CL-1",),
        new_claims=(),
        reason="procedures note is old",
        resolved_by="maria",
    )


def test_compile_resolution_takes_against_from_the_entry(blocked_snap):
    entry = keep_entry(claims=(("CL-2", 0), ("CL-1", 0)))
    res = compile_resolution(blocked_snap, entry, "maria", SHA)
    assert res.against == (("CL-2", 0), ("CL-1", 0))
    snap = resolve(blocked_snap, [entry], person="maria", bundle_sha256=SHA)
    assert open_conflicts(snap) == ()


def test_compile_resolution_numbers_after_the_resolutions_held(blocked_snap):
    snap = with_effect_conflict(blocked_snap)
    first = resolve(snap, [keep_entry()], person="maria", bundle_sha256=SHA)
    entry = ResolutionEntry.model_validate(KEEP_EFFECT)
    assert compile_resolution(first, entry, "maria", SHA).id == "RES-2"


def test_compile_resolution_rejects_an_acquirer_name(blocked_snap):
    with pytest.raises(ValueError, match="acquirer"):
        compile_resolution(blocked_snap, keep_entry(), "scripted", SHA)


def test_compile_resolution_checks_the_digest_before_the_claims(
    blocked_snap_claim_revised,
):
    assert_rejected(
        blocked_snap_claim_revised,
        [keep_entry(bundle_sha256="0" * 64)],
        ANOTHER_ANALYSIS,
    )


@pytest.mark.parametrize(
    "claims",
    [
        (("CL-1", 1), ("CL-2", 0)),
        (("CL-1", 0), ("CL-2", 5)),
        (("CL-1", 0),),
        (("CL-1", 0), ("CL-2", 0), ("CL-3", 0)),
        (("CL-1", 0), ("CL-3", 0)),
    ],
)
def test_an_entry_that_saw_other_claims_is_stale(blocked_snap, claims):
    assert_rejected(blocked_snap, [keep_entry(claims=claims)], STALE)


def test_an_entry_that_saw_the_new_revision_is_checked_for_being_open(
    blocked_snap_claim_revised,
):
    entry = keep_entry(claims=(("CL-1", 1), ("CL-2", 0)))
    assert_rejected(blocked_snap_claim_revised, [entry], NOT_OPEN)


def test_a_decision_that_keeps_a_claim_outside_the_conflict_is_rejected(blocked_snap):
    entry = keep_entry(keep=("CL-9",))
    message = "^CCF-1: keep names CL-9, which the conflict does not hold$"
    assert_rejected(blocked_snap, [entry], message)


# The entry of a person who chose `keep` and named no claim to keep, as the
# file holds it: once with the field missing and once with an empty list.
NO_KEEP_FIELD = {k: v for k, v in KEEP.items() if k != "keep"}
EMPTY_KEEP_LIST = KEEP | {"keep": []}
KEEPS_NOTHING = (
    "^CCF-1: outcome keep names no claim to keep; use withdraw to withdraw them all$"
)
KEEPS_NOTHING_EFFECT = (
    "^CCF-2: outcome keep names no claim to keep; use withdraw to withdraw them all$"
)


@pytest.mark.parametrize(
    "item", [NO_KEEP_FIELD, EMPTY_KEEP_LIST], ids=["field missing", "empty list"]
)
def test_a_decision_that_keeps_no_claim_is_rejected(blocked_snap, tmp_path, item):
    (entry,) = load_resolutions(write_yaml(tmp_path, [item]))
    assert entry.outcome == "keep" and entry.keep == ()
    assert_rejected(blocked_snap, [entry], KEEPS_NOTHING)


def test_a_later_entry_that_keeps_no_claim_rejects_the_whole_call(blocked_snap):
    snap = with_effect_conflict(blocked_snap)
    late = ResolutionEntry.model_validate(KEEP_EFFECT | {"keep": []})
    assert_rejected(snap, [keep_entry(), late], KEEPS_NOTHING_EFFECT)


def test_an_unknown_conflict_is_not_open(blocked_snap):
    entry = keep_entry(conflict="CCF-9")
    assert_rejected(blocked_snap, [entry], "^CCF-9 is not open$")


def test_the_resolution_rules_of_the_snapshot_still_apply(blocked_snap):
    entry = keep_entry(keep=("CL-1", "CL-2"))
    assert_rejected(blocked_snap, [entry], "remain incompatible")


# The person.


@pytest.mark.parametrize(
    ("person", "message"),
    [
        ("", EMPTY_PERSON),
        ("  ", EMPTY_PERSON),
        ("llm", "acquirer"),
        ("replay", "acquirer"),
        ("scripted", "acquirer"),
        ("LLM", "acquirer"),
        (" Scripted ", "acquirer"),
    ],
)
def test_person_must_name_a_human(blocked_snap, person, message):
    assert_rejected(blocked_snap, [keep_entry()], message, person=person)


def test_the_person_is_checked_even_without_entries(blocked_snap):
    assert_rejected(blocked_snap, [], "acquirer", person="llm")


def test_a_person_is_recorded_as_given(blocked_snap):
    snap = resolve(blocked_snap, [keep_entry()], person="Maria Q", bundle_sha256=SHA)
    assert snap.claim_resolutions[0].resolved_by == "Maria Q"


# Reading `resolutions.yaml`.


def test_load_resolutions_reads_a_list_of_entries(tmp_path):
    other = KEEP_EFFECT | {"outcome": "withdraw", "keep": []}
    entries = load_resolutions(write_yaml(tmp_path, [KEEP, other]))
    assert entries == (
        keep_entry(),
        ResolutionEntry.model_validate(other),
    )
    assert entries[0].claims == (("CL-1", 0), ("CL-2", 0))


def test_load_resolutions_defaults_keep_and_new_claims(tmp_path):
    bare = {k: v for k, v in KEEP.items() if k != "keep"} | {"outcome": "withdraw"}
    (entry,) = load_resolutions(write_yaml(tmp_path, [bare]))
    assert entry.keep == ()
    assert entry.new_claims == ()


def test_load_resolutions_accepts_an_empty_list(tmp_path):
    assert load_resolutions(write_yaml(tmp_path, [])) == ()


@pytest.mark.parametrize(
    ("text", "found"),
    [
        ("conflict: CCF-1\n", "dict"),
        ("just text\n", "str"),
        ("42\n", "int"),
        ("", "NoneType"),
        ("null\n", "NoneType"),
    ],
)
def test_a_file_that_is_not_a_list_is_rejected(tmp_path, text, found):
    path = tmp_path / "resolutions.yaml"
    path.write_text(text, encoding="utf-8")
    expected = f"{path}: expected a list of resolution entries, found {found}"
    with pytest.raises(ValueError, match=f"^{re.escape(expected)}$"):
        load_resolutions(path)


def test_a_file_that_is_not_yaml_is_rejected(tmp_path):
    path = tmp_path / "resolutions.yaml"
    path.write_text("conflict: [unclosed\n", encoding="utf-8")
    with pytest.raises(ValueError, match=re.escape(f"{path}: invalid YAML")):
        load_resolutions(path)


def test_an_entry_with_an_unknown_field_names_the_file_and_entry(tmp_path):
    path = write_yaml(tmp_path, [KEEP, KEEP | {"colour": "red"}])
    expected = f"{path}: entry 2: colour: Extra inputs are not permitted"
    with pytest.raises(ValueError, match=re.escape(expected)):
        load_resolutions(path)


def test_an_entry_with_several_problems_lists_them_all(tmp_path):
    bad = {k: v for k, v in KEEP.items() if k != "reason"} | {"colour": "red"}
    path = write_yaml(tmp_path, [bad])
    with pytest.raises(ValueError) as caught:
        load_resolutions(path)
    prefix = f"{path}: entry 1: "
    message = str(caught.value)
    assert message.startswith(prefix)
    assert set(message.removeprefix(prefix).split("; ")) == {
        "reason: Field required",
        "colour: Extra inputs are not permitted",
    }


def test_load_resolutions_reads_text_as_utf8(tmp_path):
    path = tmp_path / "resolutions.yaml"
    text = yaml.safe_dump(
        [KEEP | {"reason": "caf\u00e9 note is old"}], allow_unicode=True
    )
    path.write_bytes(text.encode("utf-8"))
    (entry,) = load_resolutions(path)
    assert entry.reason == "caf\u00e9 note is old"


def test_a_file_that_is_not_text_is_rejected(tmp_path):
    path = tmp_path / "resolutions.yaml"
    path.write_bytes(b"- reason: caf\xe9\n")
    with pytest.raises(ValueError, match=re.escape(f"{path}: invalid YAML")):
        load_resolutions(path)


def test_an_entry_missing_a_field_names_it(tmp_path):
    path = write_yaml(tmp_path, [{k: v for k, v in KEEP.items() if k != "reason"}])
    with pytest.raises(ValueError, match=re.escape(f"{path}: entry 1: reason:")):
        load_resolutions(path)


def test_an_entry_that_is_not_a_mapping_is_rejected(tmp_path):
    path = write_yaml(tmp_path, ["keep CL-1"])
    with pytest.raises(ValueError, match=re.escape(f"{path}: entry 1: value:")):
        load_resolutions(path)


def test_a_bad_nested_value_names_its_position(tmp_path):
    path = write_yaml(tmp_path, [KEEP | {"claims": [["CL-1"]]}])
    with pytest.raises(ValueError, match=re.escape(f"{path}: entry 1: claims.0.1:")):
        load_resolutions(path)


def test_a_problem_report_does_not_repeat_the_input(tmp_path):
    path = write_yaml(tmp_path, [KEEP | {"colour": "secret-value"}])
    with pytest.raises(ValueError) as caught:
        load_resolutions(path)
    assert "secret-value" not in str(caught.value)


def test_the_pair_constants_name_the_conflicts_of_the_fixtures(blocked_snap):
    conflicts = with_effect_conflict(blocked_snap).claim_conflicts
    pairs = {f"{c.subject}|{c.attribute}" for c in conflicts}
    assert pairs == {PAIR, EFFECT_PAIR}
