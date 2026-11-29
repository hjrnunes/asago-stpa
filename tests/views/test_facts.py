from asago_stpa.aliasing import AliasEntry, AliasTable, ViewRefs
from asago_stpa.views.facts import view_facts


def table(*entries: tuple[str, str, str]) -> AliasTable:
    return AliasTable(
        entries=tuple(
            AliasEntry(alias=alias, namespace=space, target=target, label="")
            for space, alias, target in entries
        )
    )


SPANS = tuple(("span", f"S{n}", f"SP-{n}") for n in range(1, 15))
RISKS = tuple(("risk", f"R{n}", f"risk-{n}") for n in range(1, 5))


def test_the_view_names_the_first_and_the_last_alias_of_each_kind():
    refs = ViewRefs(
        spans={f"SP-{n}" for n in range(1, 15)},
        risks={f"risk-{n}" for n in range(1, 5)},
    )
    assert (
        view_facts(refs, table(*SPANS, *RISKS))
        == "the source sentences S1 to S14 and the risk cards R1 to R4"
    )


def test_a_single_item_is_named_and_records_are_counted():
    refs = ViewRefs(spans={"SP-3"}, elements={"V-1", "V-2"}, tools={"TL-1"})
    aliases = table(
        ("span", "S1", "SP-3"),
        ("span", "S2", "SP-9"),
        ("tool", "T1", "TL-1"),
        ("element", "V-1", "V-1"),
        ("element", "V-2", "V-2"),
    )
    assert view_facts(refs, aliases) == (
        "the source sentence S1, the tool T1 and 2 earlier records"
    )


def test_one_record_reads_in_the_singular():
    refs = ViewRefs(elements={"V-1"})
    assert view_facts(refs, table(("element", "V-1", "V-1"))) == "1 earlier record"


def test_the_alias_of_what_the_view_leaves_out_stays_out():
    refs = ViewRefs(spans={"SP-1"})
    assert view_facts(refs, table(*SPANS)) == "the source sentence S1"


def test_a_view_that_holds_nothing_has_no_facts():
    assert view_facts(ViewRefs(), table(*SPANS)) is None
