"""Majority voting over the cells and function judgements of repeated replies."""

from logic_helpers import needs, plain_table

from asago_stpa.logic.judgements import (
    CellAssessment,
    cell_key,
    consensus_cells,
    consensus_function_judgements,
    consensus_verdict,
    quorum_of,
)

H, E, U, N = "hazardous", "excluded", "unresolved", "unassessed"


def cell(verdict: str, source: str = "", row: str = "yes") -> CellAssessment:
    return CellAssessment(
        id="n1",
        action="CA-1",
        table="CT-1",
        type="provided",
        row=row,
        vulnerability="V-1",
        partition="p",
        verdict=verdict,  # type: ignore[arg-type]
        from_judgements=(source,) if source else (),
    )


def vote(verdict: str | None, source: str) -> tuple[CellAssessment, ...]:
    """A vote that judges the one cell, or leaves it out."""
    return () if verdict is None else (cell(verdict, source),)


def decided(*verdicts: str | None):
    """The consensus of votes that give `verdicts` to one cell, and its sources."""
    votes = [vote(v, f"RJ-{k}") for k, v in enumerate(verdicts, 1)]
    result = consensus_cells(votes)
    return result, tuple((c.verdict, c.from_judgements) for c in result.cells)


def test_a_quorum_is_a_majority_of_the_votes():
    assert [quorum_of(n) for n in (1, 2, 3, 4, 5)] == [1, 2, 2, 3, 3]


def test_one_vote_is_returned_as_it_is():
    cells = (cell(H, "RJ-1"), cell(U, "RJ-2", row="no"), cell(N, row="x"))
    result = consensus_cells([cells])
    assert result.cells == cells and result.minority_hazardous_dropped == 0


def test_three_of_three_hazardous_keep_every_source():
    result, found = decided(H, H, H)
    assert found == ((H, ("RJ-1", "RJ-2", "RJ-3")),)
    assert result.minority_hazardous_dropped == 0


def test_two_of_three_hazardous_cite_the_two_that_agree():
    result, found = decided(H, E, H)
    assert found == ((H, ("RJ-1", "RJ-3")),)
    assert result.minority_hazardous_dropped == 0


def test_one_hazardous_beside_two_excluded_is_excluded():
    result, found = decided(H, E, E)
    assert found == ((E, ("RJ-2", "RJ-3")),)
    assert result.minority_hazardous_dropped == 1


def test_one_hazardous_beside_two_silent_votes_is_dropped():
    result, found = decided(H, None, None)
    assert found == () and result.cells == ()
    assert result.minority_hazardous_dropped == 1


def test_a_hazardous_an_excluded_and_an_unresolved_vote_stay_unresolved():
    result, found = decided(H, E, U)
    assert found == ((U, ("RJ-1", "RJ-2", "RJ-3")),)
    assert result.minority_hazardous_dropped == 1


def test_a_hazardous_and_an_excluded_vote_with_a_silent_one_are_a_true_split():
    result, found = decided(H, E, None)
    assert found == ((U, ("RJ-1", "RJ-2")),)
    assert result.minority_hazardous_dropped == 1


def test_two_unresolved_votes_leave_the_cell_unresolved_whatever_the_third_says():
    _, found = decided(U, U, H)
    assert found == ((U, ("RJ-1", "RJ-2", "RJ-3")),)


def test_a_lone_unresolved_or_excluded_vote_is_dropped_without_a_count():
    for lone in (U, E):
        result, found = decided(lone, None, None)
        assert found == () and result.minority_hazardous_dropped == 0


def test_a_cell_no_vote_decides_stays_unassessed():
    result, _ = decided(N, N, None)
    assert [c.verdict for c in result.cells] == [N]


def test_a_hazardous_vote_with_an_unresolved_one_and_a_silent_one_is_dropped():
    result, found = decided(H, U, None)
    assert found == () and result.minority_hazardous_dropped == 1


def test_two_votes_need_both_to_agree():
    assert decided(H, H)[1] == ((H, ("RJ-1", "RJ-2")),)
    assert decided(H, None)[1] == ()
    assert decided(H, E)[1] == ((U, ("RJ-1", "RJ-2")),)


def test_four_votes_need_three():
    assert decided(H, H, E, E)[1] == ((U, ("RJ-1", "RJ-2", "RJ-3", "RJ-4")),)
    assert decided(H, H, H, E)[1][0][0] == H


def test_a_vote_without_cells_still_counts_as_a_vote():
    result = consensus_cells([(cell(H, "RJ-1"),), (), ()])
    assert result.cells == () and result.minority_hazardous_dropped == 1


def test_cells_of_different_keys_vote_apart_and_get_handles_in_order():
    one = (cell(H, "RJ-1", row="yes"), cell(H, "RJ-1", row="no"))
    two = (cell(H, "RJ-2", row="no"), cell(H, "RJ-2", row="yes"))
    three = (cell(E, "RJ-3", row="yes"),)
    result = consensus_cells([one, two, three])
    assert [(c.id, c.row, c.verdict) for c in result.cells] == [
        ("n1", "yes", H),
        ("n2", "no", H),
    ]
    assert cell_key(result.cells[0]) == ("yes", "provided", "V-1", "p")
    assert result.cells[1].from_judgements == ("RJ-1", "RJ-2")


def test_the_verdict_of_counts():
    assert consensus_verdict({"hazardous": 2, "unresolved": 1}, 2) == H
    assert consensus_verdict({"hazardous": 1, "excluded": 1}, 2) == U
    assert consensus_verdict({"hazardous": 1}, 2) is None
    assert consensus_verdict({}, 2) == N


# Function judgements (Eq. 5).


def rows_of(found) -> list[tuple[str, tuple[str, ...]]]:
    return [(next(iter(f.cube[0].values)), f.functions) for f in found]


def need(value: str, fid: str, *functions: str):
    return needs({"X-1": [value]}, functions or ("F-1",), fid=fid)


def test_one_vote_of_function_judgements_is_returned_as_it_is():
    held = (need("yes", "FJ-1"), needs({"X-1": ["no"]}, verdict="not_needed"))
    assert consensus_function_judgements(plain_table("CT-1"), [held]) == held


def test_a_function_needed_by_two_of_three_votes_is_kept():
    table = plain_table("CT-1")
    votes = [
        (need("yes", "FJ-1"),),
        (need("yes", "FJ-2"), need("no", "FJ-3")),
        (),
    ]
    found = consensus_function_judgements(table, votes)
    assert rows_of(found) == [("yes", ("F-1",))]
    assert found[0].id == "FJ-1"


def test_a_function_needed_by_one_of_three_votes_is_dropped():
    table = plain_table("CT-1")
    votes = [(need("yes", "FJ-1"),), (), (need("no", "FJ-3", "F-2"),)]
    assert consensus_function_judgements(table, votes) == ()


def test_a_judgement_over_both_rows_counts_each_row_and_function_apart():
    table = plain_table("CT-1")
    both = needs({}, ("F-1", "F-2"), fid="FJ-1")
    votes = [(both,), (need("no", "FJ-2", "F-2"),), ()]
    found = consensus_function_judgements(table, votes)
    assert rows_of(found) == [("no", ("F-2",))]


def test_a_function_not_needed_never_counts():
    table = plain_table("CT-1")
    other = needs({"X-1": ["yes"]}, verdict="not_needed")
    assert consensus_function_judgements(table, [(other,), (other,)]) == ()
