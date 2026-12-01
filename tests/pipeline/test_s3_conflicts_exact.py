"""Stage 3 claim folding: every note, order and reference in exact words."""

from test_s3_conflicts import claim, with_claims

from asago_stpa.logic.claim_state import find_conflicts
from asago_stpa.model.base import ProvenanceRef
from asago_stpa.model.claims import ClaimScope
from asago_stpa.pipeline.stages import s3_conflicts as folding
from asago_stpa.pipeline.stages.s3_conflicts import consolidate_freshness

TAIL = "so the beliefs that cite the same two sentences share one claim conflict."


def two_beliefs(first: str, second: str):
    return with_claims(
        claim("CL-1", first, first, "month", "SP-11"),
        claim("CL-2", first, first, "day", "SP-13"),
        claim("CL-3", second, second, "month", "SP-11"),
        claim("CL-4", second, second, "day", "SP-13"),
    )


def test_a_claim_that_moves_is_noted_with_both_subjects_and_its_widened_scope():
    _, moved, widened, _ = consolidate_freshness(two_beliefs("B-6", "B-2"))
    assert widened == []
    assert moved == [
        (
            ("CL-1", "B-2"),
            "Freshness claim CL-1: moved from B-6 to B-2 and its scope widened "
            f"to B-2, B-6, {TAIL}",
        ),
        (
            ("CL-2", "B-2"),
            "Freshness claim CL-2: moved from B-6 to B-2 and its scope widened "
            f"to B-2, B-6, {TAIL}",
        ),
    ]


def test_a_claim_that_only_widens_is_noted_with_its_sorted_scope():
    snap = with_claims(
        claim("CL-1", "B-1", "B-1", "month", "SP-11"),
        claim("CL-2", "B-1", "B-1", "day", "SP-13"),
        claim("CL-3", "B-1", "B-1", "day", "SP-14"),
        claim("CL-4", "B-2", "B-2", "month", "SP-11"),
        claim("CL-5", "B-2", "B-2", "day", "SP-13"),
        claim("CL-6", "B-3", "B-3", "month", "SP-11"),
        claim("CL-7", "B-3", "B-3", "day", "SP-14"),
    )
    _, moved, widened, folded = consolidate_freshness(snap)
    assert moved == []
    assert [n[1] for n in widened] == [
        f"Freshness claim CL-{i}: its scope widened to B-1, B-2, B-3, {TAIL}"
        for i in (1, 2, 3)
    ]
    assert folded[0] == (
        ("CL-1", "B-1"),
        "Freshness claim CL-4 folded into CL-1: both state the same reading from "
        "the same sentences, so CL-1 now holds the scope (B-1, B-2, B-3) and "
        "provenance of both and every reference to the folded claim points to it.",
    )


def test_a_fold_note_names_both_claims_the_scope_and_a_differing_rationale():
    said = "The sentence gives the cadence as a fixed interval."
    snap = two_beliefs("B-6", "B-2")
    claims = list(snap.claims)
    claims[2] = claims[2].model_copy(update={"rationale": said})
    _, _, _, folded = consolidate_freshness(
        snap.model_copy(update={"claims": tuple(claims)})
    )
    assert [n[1] for n in folded] == [
        "Freshness claim CL-3 folded into CL-1: both state the same reading from "
        "the same sentences, so CL-1 now holds the scope (B-2, B-6) and "
        "provenance of both and every reference to the folded claim points to it. "
        f"The folded claim's rationale was: {said}",
        "Freshness claim CL-4 folded into CL-2: both state the same reading from "
        "the same sentences, so CL-2 now holds the scope (B-2, B-6) and "
        "provenance of both and every reference to the folded claim points to it.",
    ]


def test_the_kept_rationale_is_empty_without_a_different_one():
    plain = claim("CL-1", "B-1", "B-1", "month", "SP-11")
    said = plain.model_copy(update={"rationale": "why"})
    assert folding._kept_rationale(plain, said) == ""
    assert folding._kept_rationale(said, said) == ""
    assert (
        folding._kept_rationale(said, plain) == " The folded claim's rationale was: why"
    )


def test_subjects_order_by_prefix_and_number():
    assert folding._order("B-12") == ("B", 12)
    assert folding._order("B-x") == ("B", 0)
    assert folding._order("a-b-3") == ("a-b", 3)
    assert folding._order("none") == ("", 0)


def test_the_group_takes_the_lowest_subject_by_number_not_by_text():
    done, _, _, _ = consolidate_freshness(two_beliefs("B-9", "B-10"))
    assert {c.subject for c in done.claims} == {"B-9"}
    done, _, _, _ = consolidate_freshness(two_beliefs("B-10", "B-9"))
    assert {c.subject for c in done.claims} == {"B-9"}


def test_a_claim_of_another_revision_does_not_fold():
    snap = two_beliefs("B-1", "B-2")
    claims = list(snap.claims)
    claims[2] = claims[2].model_copy(update={"rev": 1})
    done, _, _, folded = consolidate_freshness(
        snap.model_copy(update={"claims": tuple(claims)})
    )
    assert "CL-3" in {c.id for c in done.claims}
    assert [n[0][0] for n in folded] == ["CL-2"]


def test_a_pair_needs_a_sentence_on_both_sides():
    both = (("SP-1",), ("SP-2",))
    assert folding._pair({"a": both[0], "b": both[1]}, ("a", "b", "r")) == frozenset(
        both
    )
    assert folding._pair({"a": (), "b": ("SP-2",)}, ("a", "b", "r")) is None
    assert folding._pair({"a": ("SP-1",), "b": ()}, ("a", "b", "r")) is None


def test_clash_pairs_ignore_exhaustive_scopes():
    snap = two_beliefs("B-1", "B-2")
    (conflict, *_) = find_conflicts(snap)
    wide = tuple(
        c.model_copy(update={"scope": ClaimScope(items=c.scope.items, exhaustive=True)})
        for c in snap.claims
    )
    pairs = folding.clash_pairs(snap.model_copy(update={"claims": wide}), conflict)
    assert pairs == frozenset({frozenset({("SP-11",), ("SP-13",)})})


def test_repointing_removes_the_repeats_only_of_a_list_it_changed():
    assert folding._repoint(["a", "a"], {}) == ["a", "a"]
    assert folding._repoint(["x", "y", "y"], {"x": "y"}) == ["y"]
    assert folding._repoint({"k": ["x", "a"]}, {"x": "a"}) == {"k": ["a"]}
    assert folding._repoint(3, {"x": "y"}) == 3


def test_repeats_are_found_whatever_the_key_order_of_a_mapping():
    first = {"a": 1, "b": 2}
    assert folding._unique([first, {"b": 2, "a": 1}, {"a": 1}]) == [first, {"a": 1}]


def test_a_folded_claims_references_keep_their_provenance_order():
    snap = two_beliefs("B-1", "B-2")
    cited = ProvenanceRef(kind="claim", ref="CL-3", rev=0)
    claims = list(snap.claims)
    claims[2] = claims[2].model_copy(update={"derived_from": (cited,)})
    done, _, _, _ = consolidate_freshness(
        snap.model_copy(update={"claims": tuple(claims)})
    )
    (kept,) = [c for c in done.claims if c.id == "CL-1"]
    assert kept.derived_from == (ProvenanceRef(kind="claim", ref="CL-1", rev=0),)


def test_exhaustive_claims_that_state_one_reading_set_no_pair_against_each_other():
    snap = two_beliefs("B-1", "B-2")
    (conflict, *_) = find_conflicts(snap)
    month = snap.claims[0]
    same = tuple(
        month.model_copy(
            update={
                "id": c.id,
                "scope": ClaimScope(items=c.scope.items, exhaustive=True),
            }
        )
        for c in snap.claims
    )
    assert folding.clash_pairs(snap.model_copy(update={"claims": same}), conflict) == (
        frozenset()
    )
