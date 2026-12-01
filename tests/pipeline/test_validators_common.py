from hypothesis import given
from hypothesis import strategies as st

from asago_stpa.pipeline.validators.common import (
    MIN_REASON_WORDS,
    check_spans,
    cluster,
    flatten,
    has_min_words,
    jaccard,
    normalise,
    repeated,
    strip_articles,
    tokens,
    union_ordered,
    unknown_refs,
)


def test_normalise_lowercases_and_drops_punctuation():
    assert normalise("  Pay, the  INVOICE! ") == "pay the invoice"


def test_tokens_are_a_set_of_words():
    assert tokens("a b, a") == frozenset({"a", "b"})


def test_jaccard_of_equal_disjoint_and_partial_texts():
    assert jaccard("pay invoice", "Pay invoice.") == 1.0
    assert jaccard("pay", "send") == 0.0
    assert jaccard("a b c d", "a b c e") == 3 / 5
    assert jaccard("", "") == 1.0
    assert jaccard("a", "") == 0.0


def test_strip_articles_removes_the_doubled_article():
    assert strip_articles("The the assistant") == "assistant"
    assert (
        strip_articles("an assistant built on a model") == "assistant built on a model"
    )


def test_strip_articles_keeps_a_name_that_is_only_an_article():
    assert strip_articles("the") == "the"
    assert strip_articles("A") == "A"


def test_strip_articles_stops_at_the_bound():
    assert strip_articles("the a an the the x") == "the x"


def test_cluster_groups_alike_texts_in_input_order():
    texts = ("pay invoice now", "send mail", "Pay invoice now.", "send mail today")
    assert cluster(texts, str, 1.0) == ((0, 2), (1,), (3,))
    assert cluster(texts, str, 0.6) == ((0, 2), (1, 3))


def test_cluster_joins_the_first_group_that_fits():
    texts = ("a b", "a b", "a b")
    assert cluster(texts, str, 0.9) == ((0, 1, 2),)


def test_cluster_of_nothing_is_empty():
    assert cluster((), str, 0.9) == ()


@given(st.lists(st.text(alphabet="ab ", max_size=8), max_size=8))
def test_cluster_partitions_every_position_once(texts):
    groups = cluster(texts, str, 0.8)
    assert sorted(p for g in groups for p in g) == list(range(len(texts)))
    assert all(g == tuple(sorted(g)) for g in groups)


def test_union_ordered_keeps_first_appearance():
    assert union_ordered(("b", "a"), ("a", "c"), ()) == ("b", "a", "c")


def test_unknown_refs_are_sorted_and_distinct():
    assert unknown_refs(("z", "a", "z", "k"), {"k"}) == ("a", "z")


def test_repeated_lists_each_repeat_once():
    assert repeated(("a", "b", "a", "a", "c", "c")) == ("a", "c")
    assert repeated(()) == ()


def test_flatten_joins_the_groups_in_order_and_keeps_repeats():
    assert flatten([("a", "b"), (), ["b", "c"]]) == ("a", "b", "b", "c")
    assert flatten(()) == ()
    assert flatten(x for x in [("a",), ("b",)]) == ("a", "b")


def test_has_min_words_counts_words_and_treats_none_as_empty():
    assert MIN_REASON_WORDS == 4
    assert has_min_words("one two three four")
    assert not has_min_words("one two three")
    assert not has_min_words(None)
    assert not has_min_words("   ")
    assert has_min_words("one two", 2) and not has_min_words("one", 2)


def test_has_min_words_ignores_extra_whitespace():
    assert has_min_words("a  b\n c\td")


def test_check_spans_names_the_unknown_ones_sorted_and_once():
    known = {"SP-1", "SP-2"}
    assert check_spans("x", ["SP-1", "SP-2"], known) == ()
    assert check_spans("x", [], known) == ()
    assert check_spans("where", ["SP-9", "SP-1", "SP-3", "SP-9"], known) == (
        "where: unknown spans SP-3, SP-9",
    )
