"""Judgements over one context table: cell expansion by partition, Thomas's
conflicts and minimisation of hazardous cells into unsafe control actions.

A judgement belongs to a partition: the type, parameter, timing, duration and
scope assumptions it shares with the judgements it may be read beside. Cells are
expanded, checked and minimised within one (type, vulnerability, partition), so
two judgements that differ in any of those never merge, and a cube never mixes
vulnerabilities. A row that is in the table but that no judgement of a type
covers is `unassessed` for that type, never safe by default.
"""

import hashlib
import itertools
import json
import math
from collections import Counter
from collections.abc import Iterable, Iterator, Mapping, Sequence
from typing import Literal

from asago_stpa.invariants import InvariantError
from asago_stpa.logic.context_table import ROW_SEPARATOR
from asago_stpa.logic.cubes import contains, intersects
from asago_stpa.model.base import (
    CAId,
    Cube,
    Frozen,
    JudgementId,
    Record,
    TableId,
    VulnId,
    cube,
)
from asago_stpa.model.ucas import (
    UCA,
    ContextTable,
    ControlConflict,
    DurationSpec,
    FunctionJudgement,
    RegionJudgement,
    TimingSpec,
    UcaType,
)

Row = tuple[str, ...]
Columns = tuple[tuple[str, tuple[str, ...]], ...]
# The values a cube allows in each column.
Sets = tuple[frozenset[str], ...]
CellVerdict = Literal["hazardous", "excluded", "unresolved", "unassessed"]
# A record built here has no handle until `with_handles` numbers it.
UNNUMBERED = ""


class CellAssessment(Record):
    """One (row, type, vulnerability, partition) cell after expansion. It is
    derived in memory for one table and never stored.

    `partition` is the digest of the judgement shape that produced it; an
    empty string marks a cell no judgement covered. `verdict` `unassessed`
    marks a cell no hazardous or excluded region decided.
    """

    action: CAId
    table: TableId
    type: UcaType
    row: str
    vulnerability: VulnId
    partition: str
    verdict: Literal["hazardous", "excluded", "unresolved", "unassessed"]
    from_judgements: tuple[JudgementId, ...]


def with_handles[R: Record](records: Iterable[R]) -> tuple[R, ...]:
    """Number the records `n1`, `n2`, ... in order, for `apply` to replace."""
    return tuple(
        record.model_copy(update={"id": f"n{position}"})
        for position, record in enumerate(records, 1)
    )


def canonical(value: object) -> str:
    """The JSON of `value` with sorted keys and no spaces."""
    return json.dumps(value, sort_keys=True, separators=(",", ":"))


def spec_json(spec: TimingSpec | DurationSpec | None) -> object:
    """The JSON-ready form of a timing or duration spec, or None."""
    return None if spec is None else spec.model_dump(mode="json")


def column_names(table: ContextTable) -> tuple[str, ...]:
    """The variables of the table, in column order."""
    return tuple(var for var, _ in table.columns)


def row_key(row: Row) -> str:
    """The name of a row: its values joined with the row separator."""
    return ROW_SEPARATOR.join(row)


def row_from_key(key: str) -> Row:
    """The values of the row `key` names. The empty key is the row of no columns."""
    return tuple(key.split(ROW_SEPARATOR)) if key else ()


def partition_key(j: RegionJudgement) -> str:
    """The sha256 digest of the judgement's type, parameter, timing, duration and
    sorted scope assumptions, as canonical JSON."""
    shape = [
        j.type,
        j.parameter,
        spec_json(j.timing),
        spec_json(j.duration),
        sorted(j.scope_assumptions),
    ]
    return hashlib.sha256(canonical(shape).encode()).hexdigest()


def covering_regions(
    table: ContextTable,
    row: Row,
    judgements: Sequence[RegionJudgement],
    type_: str,
    partition: str,
) -> tuple[RegionJudgement, ...]:
    """The judgements of `type_` and `partition` whose cube contains the row."""
    names = column_names(table)
    return tuple(
        j
        for j in judgements
        if j.type == type_
        and contains(j.cube, names, row)
        and partition_key(j) == partition
    )


def standing(
    regions: Sequence[RegionJudgement], vulnerability: str
) -> tuple[RegionJudgement, ...]:
    """The regions that speak for the vulnerability: those that name it, and every
    unresolved region, because an open question blocks any conclusion."""
    return tuple(
        j
        for j in regions
        if j.verdict == "unresolved" or vulnerability in j.vulnerabilities
    )


def cell_verdict(
    regions: Sequence[RegionJudgement], vulnerability: str, partial: bool
) -> CellVerdict:
    """What the regions that cover a row say about one vulnerability.

    Hazardous and excluded together, or any unresolved region, leave the cell
    `unresolved`. An excluded region over a partial projection also leaves it
    `unresolved`, because variables the table omits could change the verdict.
    """
    verdicts = {j.verdict for j in standing(regions, vulnerability)}
    if "unresolved" in verdicts or verdicts >= {"hazardous", "excluded"}:
        return "unresolved"
    if "hazardous" in verdicts:
        return "hazardous"
    if "excluded" in verdicts:
        return "unresolved" if partial else "excluded"
    return "unassessed"


def row_partitions(
    table: ContextTable, row: Row, of_type: Sequence[RegionJudgement]
) -> tuple[str, ...]:
    """The partitions of the regions that cover the row, sorted. A row no region
    covers belongs to the empty partition alone."""
    names = column_names(table)
    found = {partition_key(j) for j in of_type if contains(j.cube, names, row)}
    return tuple(sorted(found)) or ("",)


def row_cells(
    table: ContextTable,
    row: Row,
    of_type: Sequence[RegionJudgement],
    type_: str,
    vulnerabilities: Sequence[str],
) -> tuple[CellAssessment, ...]:
    """The cells of one row of one type: a cell per partition covering the row and
    per vulnerability, with no handle."""
    partial = bool(table.omitted)
    cells = []
    for partition in row_partitions(table, row, of_type):
        regions = covering_regions(table, row, of_type, type_, partition)
        for vulnerability in vulnerabilities:
            cells.append(
                CellAssessment(
                    id=UNNUMBERED,
                    action=table.action,
                    table=table.id,
                    type=type_,
                    row=row_key(row),
                    vulnerability=vulnerability,
                    partition=partition,
                    verdict=cell_verdict(regions, vulnerability, partial),
                    from_judgements=tuple(
                        sorted(j.id for j in standing(regions, vulnerability))
                    ),
                )
            )
    return tuple(cells)


def expand_cells(
    table: ContextTable,
    judgements: Sequence[RegionJudgement],
    vulnerabilities: tuple[str, ...],
) -> tuple[CellAssessment, ...]:
    """One cell per row, type, vulnerability and partition the judgements reach.

    A row that no judgement of a type covers gets an `unassessed` cell in the
    empty partition. Types come in sorted order, then rows in table order, then
    partitions and vulnerabilities in sorted order. Handles are `n1`, `n2`, ...
    """
    wanted = tuple(sorted(set(vulnerabilities)))
    cells: list[CellAssessment] = []
    for type_ in sorted({j.type for j in judgements}):
        of_type = tuple(j for j in judgements if j.type == type_)
        for row in table.rows:
            cells.extend(row_cells(table, row, of_type, type_, wanted))
    return with_handles(cells)


def partitions(
    judgements: Sequence[RegionJudgement],
) -> tuple[tuple[str, str], ...]:
    """The (type, partition) pairs the judgements hold, sorted."""
    return tuple(sorted({(j.type, partition_key(j)) for j in judgements}))


def named_by(regions: Sequence[RegionJudgement], verdict: str) -> frozenset[str]:
    """The vulnerabilities the regions of one verdict name."""
    return frozenset(
        v for j in regions if j.verdict == verdict for v in j.vulnerabilities
    )


def contradictions(
    table: ContextTable, judgements: Sequence[RegionJudgement]
) -> tuple[tuple[str, str, str, str], ...]:
    """The (row, type, vulnerability, partition) cells that a hazardous region and
    an excluded region of one partition both name, sorted and without repeats."""
    found: set[tuple[str, str, str, str]] = set()
    for type_, partition in partitions(judgements):
        for row in table.rows:
            regions = covering_regions(table, row, judgements, type_, partition)
            for vulnerability in named_by(regions, "hazardous") & named_by(
                regions, "excluded"
            ):
                found.add((row_key(row), type_, vulnerability, partition))
    return tuple(sorted(found))


def hazards_by_row(
    cells: Sequence[CellAssessment], type_: str
) -> dict[str, frozenset[str]]:
    """For each row key, the vulnerabilities its hazardous cells of `type_` name."""
    found: dict[str, set[str]] = {}
    for c in cells:
        if c.type == type_ and c.verdict == "hazardous":
            found.setdefault(c.row, set()).add(c.vulnerability)
    return {key: frozenset(vulns) for key, vulns in found.items()}


def make_conflict(
    table: ContextTable,
    row: Row,
    kind: Literal["act_and_inaction", "function_and_vulnerability"],
    vulnerabilities: Iterable[str],
    functions: Iterable[str],
) -> ControlConflict:
    """A conflict in the context of one row, with no handle."""
    return ControlConflict(
        id=UNNUMBERED,
        kind=kind,
        action=table.action,
        context=row_cube(row, table.columns),
        vulnerabilities=tuple(sorted(set(vulnerabilities))),
        functions=tuple(sorted(set(functions))),
    )


def eq3_conflicts(
    table: ContextTable, cells: Sequence[CellAssessment]
) -> tuple[ControlConflict, ...]:
    """Rows hazardous both when the action is provided and when it is not."""
    acts = hazards_by_row(cells, "provided")
    omissions = hazards_by_row(cells, "not_provided")
    return tuple(
        make_conflict(table, row, "act_and_inaction", acts[key] | omissions[key], ())
        for row in table.rows
        if (key := row_key(row)) in acts and key in omissions
    )


def needing_judgements(
    table: ContextTable, row: Row, function_judgements: Sequence[FunctionJudgement]
) -> tuple[FunctionJudgement, ...]:
    """The function judgements of verdict `needed` whose cube contains the row."""
    names = column_names(table)
    return tuple(
        f
        for f in function_judgements
        if f.verdict == "needed" and contains(f.cube, names, row)
    )


def eq5_conflicts(
    table: ContextTable,
    cells: Sequence[CellAssessment],
    function_judgements: Sequence[FunctionJudgement],
) -> tuple[ControlConflict, ...]:
    """Rows hazardous when the action is provided and that a function judged
    `needed` covers."""
    hazards = hazards_by_row(cells, "provided")
    conflicts = []
    for row in table.rows:
        wanting = needing_judgements(table, row, function_judgements)
        if wanting and row_key(row) in hazards:
            functions = (name for f in wanting for name in f.functions)
            conflicts.append(
                make_conflict(
                    table,
                    row,
                    "function_and_vulnerability",
                    hazards[row_key(row)],
                    functions,
                )
            )
    return tuple(conflicts)


def control_conflicts(
    table: ContextTable,
    cells: Sequence[CellAssessment],
    function_judgements: Sequence[FunctionJudgement],
) -> tuple[ControlConflict, ...]:
    """Thomas's conflicts: act and inaction (eq. 3) before function and
    vulnerability (eq. 5), with handles `n1`, `n2`, ..."""
    return with_handles(
        (
            *eq3_conflicts(table, cells),
            *eq5_conflicts(table, cells, function_judgements),
        )
    )


def unassessed(cells: Sequence[CellAssessment]) -> tuple[CellAssessment, ...]:
    """The cells no region decided, in their given order."""
    return tuple(c for c in cells if c.verdict == "unassessed")


def hazardous_rows(
    cells: Sequence[CellAssessment], type_: str, vulnerability: str, partition: str
) -> frozenset[Row]:
    """The rows hazardous for exactly this type, vulnerability and partition."""
    return frozenset(
        row_from_key(c.row)
        for c in cells
        if c.verdict == "hazardous"
        and (c.type, c.vulnerability, c.partition) == (type_, vulnerability, partition)
    )


def cube_order(c: Cube) -> tuple[tuple[str, tuple[str, ...]], ...]:
    """A sort key that orders cubes by variable and then by sorted values."""
    return tuple((entry.var, tuple(sorted(entry.values))) for entry in c)


def column_sets(c: Cube, columns: Columns) -> Sets:
    """The values the cube allows in each column. A column the cube leaves out
    allows its whole domain."""
    listed = {entry.var: entry.values for entry in c}
    return tuple(frozenset(listed.get(var, domain)) for var, domain in columns)


def cube_from_sets(sets: Sequence[frozenset[str]], columns: Columns) -> Cube:
    """The cube that allows `sets[i]` in column `i`, leaving out each column that
    holds its whole domain. A length mismatch raises `ValueError`."""
    return cube(
        {
            var: values
            for (var, domain), values in zip(columns, sets, strict=True)
            if values != frozenset(domain)
        }
    )


def row_cube(row: Row, columns: Columns) -> Cube:
    """The cube of one row. A column with one value is left out."""
    return cube(
        {
            var: [value]
            for (var, domain), value in zip(columns, row, strict=True)
            if len(domain) > 1
        }
    )


def joined(left: Sets, right: Sets, i: int) -> Sets:
    """The column sets of two cubes that differ in column `i`, joined there."""
    return (*left[:i], left[i] | right[i], *left[i + 1 :])


def merge_pair(a: Cube, b: Cube, columns: Columns) -> Cube | None:
    """The union of two cubes that agree on every column but one, or None.

    The union exists only when neither cube's values in the differing column
    hold the other's, so the result is new to both.
    """
    left, right = column_sets(a, columns), column_sets(b, columns)
    apart = [i for i in range(len(left)) if left[i] != right[i]]
    if len(apart) != 1:
        return None
    i = apart[0]
    if not (left[i] - right[i] and right[i] - left[i]):
        return None
    return cube_from_sets(joined(left, right, i), columns)


def groups_without(
    held: Sequence[tuple[Cube, Sets]], i: int
) -> Iterable[list[tuple[Cube, Sets]]]:
    """The cubes grouped by what they hold outside column `i`."""
    groups: dict[Sets, list[tuple[Cube, Sets]]] = {}
    for c, sets in held:
        groups.setdefault((*sets[:i], *sets[i + 1 :]), []).append((c, sets))
    return groups.values()


def disjoint_unions(
    group: Sequence[tuple[Cube, Sets]], i: int
) -> Iterator[tuple[Cube, Cube, Sets]]:
    """Each pair of cubes in a group that holds disjoint values in column `i`,
    with the column sets of their union."""
    for (a, left), (b, right) in itertools.combinations(group, 2):
        if left[i].isdisjoint(right[i]):
            yield a, b, joined(left, right, i)


def merging_pairs(
    cubes: Iterable[Cube], columns: Columns
) -> Iterator[tuple[Cube, Cube]]:
    """One pair of cubes for each cube that merging two of them would add.

    A pair agrees on all columns but one and holds disjoint values in it. A pair
    whose union is already among `cubes`, or was made by an earlier pair, is
    left out, so the cost of merging a round is the cost of finding what is new.
    Overlapping pairs are never offered: a cube is always the union of two
    disjoint parts, so merging disjoint pairs alone reaches every cube.
    """
    held = [(c, column_sets(c, columns)) for c in cubes]
    known = {sets for _, sets in held}
    for i in range(len(columns)):
        for group in groups_without(held, i):
            for a, b, union in disjoint_unions(group, i):
                if union not in known:
                    known.add(union)
                    yield a, b


def cube_within(
    cube_: Cube,
    table: ContextTable,
    rows: frozenset[Row],
    dont_cares: frozenset[Row] = frozenset(),
) -> bool:
    """Whether the cube covers a row of `rows` and every row of its full product
    is in the table and in `rows`, or is one of the `dont_cares`.

    A don't-care is a row the table leaves out because it cannot occur. A
    product larger than the rows and don't-cares together cannot be inside them,
    so it is rejected before any row is built.
    """
    allowed = rows | dont_cares
    sets = column_sets(cube_, table.columns)
    if math.prod(len(values) for values in sets) > len(allowed):
        return False
    wanted = set(itertools.product(*sets))
    return (
        bool(wanted & rows)
        and wanted <= allowed
        and wanted <= set(table.rows) | dont_cares
    )


def merge_round(
    cubes: frozenset[Cube],
    table: ContextTable,
    rows: frozenset[Row],
    dont_cares: frozenset[Row] = frozenset(),
) -> frozenset[Cube]:
    """The cubes new to `cubes` that merging a pair of them makes and `rows`
    with `dont_cares` hold."""
    merged = (
        merge_pair(a, b, table.columns) for a, b in merging_pairs(cubes, table.columns)
    )
    return frozenset(
        m for m in merged if m is not None and cube_within(m, table, rows, dont_cares)
    )


def merge_bound(table: ContextTable) -> int:
    """The rounds after which merging must add nothing.

    A cube new in round r holds at least r more values than a single row, and a
    cube holds at most the sum of the domain sizes less the columns beyond the
    first, so that many rounds cover every cube.
    """
    sizes = [len(domain) for _, domain in table.columns]
    return max(1, sum(sizes) - len(sizes) + 1)


def candidate_cubes(
    table: ContextTable,
    rows: frozenset[Row],
    bound: int,
    dont_cares: frozenset[Row] = frozenset(),
) -> tuple[Cube, ...]:
    """Every cube whose full product lies in the table and in `rows`, sorted. A
    don't-care row may sit in a cube that also covers a row of `rows`.

    Merging starts from one cube per row and don't-care and ends when a round
    adds nothing; a cube that covers no row of `rows` is then left out. Reaching
    `bound` rounds with cubes still being added raises `InvariantError`.
    """
    present = rows & frozenset(table.rows)
    free = dont_cares - frozenset(table.rows)
    found = frozenset(row_cube(row, table.columns) for row in present | free)
    for _ in range(bound):
        added = merge_round(found, table, present | free, free)
        if not added:
            kept = (c for c in found if cube_within(c, table, present, free))
            return tuple(sorted(kept, key=cube_order))
        found |= added
    raise InvariantError(f"minimise: merging did not settle after {bound} rounds")


def holds(outer: Cube, inner: Cube) -> bool:
    """Whether every assignment of `inner` lies in `outer`. A variable a cube
    leaves out may take any value."""
    narrowed = {entry.var: entry.values for entry in inner}
    return all(
        entry.var in narrowed and narrowed[entry.var] <= entry.values for entry in outer
    )


def breadth(c: Cube) -> tuple[int, int]:
    """A key that puts a cube before every cube it holds: fewer variables first,
    then more values."""
    return len(c), -sum(len(entry.values) for entry in c)


def drop_subsumed(cubes: Sequence[Cube]) -> tuple[Cube, ...]:
    """The cubes that no other cube holds, without repeats, sorted.

    The cubes go widest first, so a cube is kept when none of the cubes kept so
    far holds it.
    """
    kept: list[Cube] = []
    for c in sorted(set(cubes), key=lambda c: (breadth(c), cube_order(c))):
        if not any(holds(k, c) for k in kept):
            kept.append(c)
    return tuple(sorted(kept, key=cube_order))


def minimise(
    table: ContextTable,
    cells: Sequence[CellAssessment],
    type_: str,
    vulnerability: str,
    partition: str,
    dont_cares: frozenset[Row] = frozenset(),
) -> tuple[Cube, ...]:
    """The maximal cubes whose every row is in the table and hazardous for exactly
    this type, vulnerability and partition, in a fixed order.

    On an exhaustive table the `dont_cares` (rows the table leaves out because
    they cannot occur) may fill a cube; a feasible row that is not hazardous
    never does. A covering table ignores them."""
    rows = hazardous_rows(cells, type_, vulnerability, partition)
    free = dont_cares if table.coverage == "exhaustive" else frozenset()
    return drop_subsumed(candidate_cubes(table, rows, merge_bound(table), free))


def names_of(named: Mapping[str, str] | None, ids: Iterable[str]) -> tuple[str, ...]:
    """The declared parameters `named` gives the judgement ids, sorted."""
    held = named or {}
    return tuple(sorted({held[i] for i in ids if i in held}))


def draft_for(
    table: ContextTable,
    judgements: Sequence[RegionJudgement],
    context: Cube,
    type_: str,
    vulnerability: str,
    partition: str,
    named: Mapping[str, str] | None = None,
    names: tuple[str, ...] = (),
) -> UCA:
    """A draft for one cube of one partition, with no handle.

    The partition gives the parameter, timing and duration. `from_judgements`
    lists the judgements of the partition whose cube meets the context. With
    `named`, only the judgements that name exactly `names` count. A partition no
    judgement has raises `ValueError`.
    """
    members = [
        j
        for j in judgements
        if j.type == type_
        and partition_key(j) == partition
        and (named is None or names_of(named, (j.id,)) == names)
    ]
    if not members:
        raise ValueError(f"no judgement has the partition {partition!r}")
    shape = members[0]
    return UCA(
        id=UNNUMBERED,
        action=table.action,
        type=shape.type,
        context=context,
        parameter=shape.parameter,
        timing=shape.timing,
        duration=shape.duration,
        vulnerabilities=(vulnerability,),
        from_judgements=tuple(
            sorted(j.id for j in members if intersects(j.cube, context))
        ),
        qualified_by=table.omitted,
    )


def draft_key(
    d: UCA, named: Mapping[str, str] | None = None
) -> tuple[str, str, Cube, str]:
    """What makes two drafts one: all of a draft but its vulnerabilities and its
    source judgements, and the declared parameters those judgements name."""
    shape = [d.parameter, spec_json(d.timing), spec_json(d.duration), d.qualified_by]
    if names := names_of(named, d.from_judgements):
        shape.append(list(names))
    return d.action, d.type, d.context, canonical(shape)


def join_drafts(group: Sequence[UCA]) -> UCA:
    """The first draft of the group with the vulnerabilities and source judgements
    of them all, sorted."""
    return group[0].model_copy(
        update={
            "vulnerabilities": tuple(
                sorted({v for d in group for v in d.vulnerabilities})
            ),
            "from_judgements": tuple(
                sorted({j for d in group for j in d.from_judgements})
            ),
        }
    )


def merge_drafts(
    drafts: Sequence[UCA], named: Mapping[str, str] | None = None
) -> tuple[UCA, ...]:
    """One draft per group of drafts that differ only in vulnerabilities, ordered by
    action, type and context. A merged draft keeps the handle of its first draft."""
    groups: dict[tuple[str, str, Cube, str], list[UCA]] = {}
    for d in drafts:
        groups.setdefault(draft_key(d, named), []).append(d)
    ordered = sorted(
        groups, key=lambda key: (key[0], key[1], cube_order(key[2]), key[3])
    )
    return tuple(join_drafts(groups[key]) for key in ordered)


def derive_uca_drafts(
    table: ContextTable,
    cells: Sequence[CellAssessment],
    judgements: Sequence[RegionJudgement],
    named: Mapping[str, str] | None = None,
    dont_cares: frozenset[Row] = frozenset(),
) -> tuple[UCA, ...]:
    """Unsafe control action drafts from the hazardous cells.

    Each (type, vulnerability, partition) is minimised alone. Drafts that differ
    only in vulnerabilities become one, and handles `n1`, `n2`, ... follow the
    order of the merged drafts. With `named` (declared parameter by judgement id),
    cells whose judgements name different declared parameters are minimised apart.
    """
    shapes = sorted(
        {
            (c.type, c.vulnerability, c.partition, names)
            for c in cells
            if c.verdict == "hazardous"
            for names in _cell_groups(c, named)
        }
    )
    drafts = [
        draft_for(
            table, judgements, context, type_, vulnerability, partition, named, names
        )
        for type_, vulnerability, partition, names in shapes
        for context in minimise(
            table,
            [c for c in cells if names in _cell_groups(c, named)],
            type_,
            vulnerability,
            partition,
            dont_cares,
        )
    ]
    return with_handles(merge_drafts(drafts, named))


def _cell_groups(
    cell: CellAssessment, named: Mapping[str, str] | None
) -> tuple[tuple[str, ...], ...]:
    """One group for each declared parameter the cell's judgements name, or the
    unnamed group when they name none."""
    held = named or {}
    found = tuple((n,) for n in names_of(named, cell.from_judgements))
    bare = ((),) if any(j not in held for j in cell.from_judgements) else ()
    return (*bare, *found) or ((),)


# Majority voting over repeated judgements of one table.

CellKey = tuple[str, str, str, str]
FunctionKey = tuple[str, str]


class Consensus(Frozen):
    """The cells that at least a quorum of the votes agree on, and how many
    cells some vote judged hazardous that the quorum did not keep hazardous."""

    cells: tuple[CellAssessment, ...]
    minority_hazardous_dropped: int = 0


def quorum_of(votes: int) -> int:
    """The votes that make a majority of `votes`: 1 of 1, 2 of 2 or 3, 3 of 4 or 5."""
    return votes // 2 + 1


def cell_key(cell: CellAssessment) -> CellKey:
    """What makes two cells of different votes the same cell."""
    return cell.row, cell.type, cell.vulnerability, cell.partition


def grouped_cells(
    vote_cells: Sequence[Sequence[CellAssessment]],
) -> dict[CellKey, list[CellAssessment]]:
    """The cells of every vote under their key, in vote order and then cell order."""
    groups: dict[CellKey, list[CellAssessment]] = {}
    for cells in vote_cells:
        for cell in cells:
            groups.setdefault(cell_key(cell), []).append(cell)
    return groups


QUORUM_VERDICTS: tuple[CellVerdict, ...] = ("hazardous", "excluded")
DECIDING: tuple[CellVerdict, ...] = ("hazardous", "excluded", "unresolved")


def consensus_verdict(counts: Mapping[str, int], quorum: int) -> CellVerdict | None:
    """The verdict a quorum of votes gives a cell, or None when none does.

    A quorum of hazardous or of excluded votes decides. A quorum of unresolved
    votes, or hazardous and excluded votes together that reach no quorum alone,
    leave the cell unresolved: disagreement is never settled towards hazardous.
    A cell no vote decided stays unassessed.
    """
    for verdict in QUORUM_VERDICTS:
        if counts.get(verdict, 0) >= quorum:
            return verdict
    split = counts.get("hazardous", 0) and counts.get("excluded", 0)
    if counts.get("unresolved", 0) >= quorum or split:
        return "unresolved"
    return None if any(counts.get(v, 0) for v in DECIDING) else "unassessed"


def contributing(
    cells: Sequence[CellAssessment], verdict: CellVerdict
) -> tuple[CellAssessment, ...]:
    """The cells whose votes make up the consensus verdict: those that gave it, or
    every deciding cell when the verdict is a disagreement."""
    if verdict == "unresolved":
        return tuple(c for c in cells if c.verdict != "unassessed")
    return tuple(c for c in cells if c.verdict == verdict)


def consensus_cell(
    cells: Sequence[CellAssessment], verdict: CellVerdict
) -> CellAssessment:
    """The cell of one key with the consensus verdict and the judgements of the
    votes that make it up."""
    held = contributing(cells, verdict)
    sources = sorted({j for c in held for j in c.from_judgements})
    return held[0].model_copy(
        update={"verdict": verdict, "from_judgements": tuple(sources)}
    )


def consensus_cells(vote_cells: Sequence[Sequence[CellAssessment]]) -> Consensus:
    """The cells a majority of the votes agree on.

    Each vote is the cells of one reply that already passed the region gates. A
    vote that leaves a cell out counts as undecided on it. With one vote the
    cells are returned as they are. `minority_hazardous_dropped` counts the cells
    some vote judged hazardous that the quorum did not keep hazardous.
    """
    if len(vote_cells) == 1:
        return Consensus(cells=tuple(vote_cells[0]))
    quorum = quorum_of(len(vote_cells))
    kept: list[CellAssessment] = []
    dropped = 0
    for cells in grouped_cells(vote_cells).values():
        counts = Counter(c.verdict for c in cells)
        verdict = consensus_verdict(counts, quorum)
        if verdict is not None:
            kept.append(consensus_cell(cells, verdict))
        dropped += bool(counts["hazardous"]) and verdict != "hazardous"
    return Consensus(cells=with_handles(kept), minority_hazardous_dropped=dropped)


def needed_functions(
    table: ContextTable, judgements: Sequence[FunctionJudgement]
) -> dict[FunctionKey, FunctionJudgement]:
    """For each (row, function) that a `needed` judgement covers, the first
    judgement that says so."""
    found: dict[FunctionKey, FunctionJudgement] = {}
    for row in table.rows:
        for judgement in needing_judgements(table, row, judgements):
            for name in judgement.functions:
                found.setdefault((row_key(row), name), judgement)
    return found


def first_seen(
    per_vote: Sequence[Mapping[FunctionKey, FunctionJudgement]],
) -> dict[FunctionKey, FunctionJudgement]:
    """Each key of the votes with the judgement of the first vote that holds it,
    in order of first appearance."""
    found: dict[FunctionKey, FunctionJudgement] = {}
    for held in per_vote:
        for key, judgement in held.items():
            found.setdefault(key, judgement)
    return found


def consensus_function_judgements(
    table: ContextTable, vote_judgements: Sequence[Sequence[FunctionJudgement]]
) -> tuple[FunctionJudgement, ...]:
    """The function judgements a majority of the votes agree on, for Thomas's
    function conflicts (Eq. 5).

    A function is needed in a row when a quorum of the votes say so; each such
    (row, function) comes back as a `needed` judgement of that row, with the
    id of the first vote that said it. With one vote the judgements are returned
    as they are.
    """
    if len(vote_judgements) == 1:
        return tuple(vote_judgements[0])
    quorum = quorum_of(len(vote_judgements))
    per_vote = [needed_functions(table, js) for js in vote_judgements]
    counts = Counter(key for found in per_vote for key in found)
    first = first_seen(per_vote)
    return tuple(
        first[key].model_copy(
            update={
                "cube": row_cube(row_from_key(key[0]), table.columns),
                "functions": (key[1],),
            }
        )
        for key in first
        if counts[key] >= quorum
    )
