"""Tests for sentence segmentation of source documents."""

import itertools

from asago_stpa.inputs.spans import segment
from asago_stpa.model.inputs import SourceDocument

TEXT = (
    "# Use case\n\n"
    "The assistant pays invoices under $4.00, e.g. coffee. It asks Maria otherwise.\n"
    "- Tom pastes names monthly.\n"
    "| Field | Detail |\n"
    "| --- | --- |\n"
    "| Owner | Zoë |\n"
)
# A second paragraph: an abbreviation that ends a line, a question mark, a
# sentence end followed by a digit, and one followed by a currency symbol.
MORE = "\n\nDr. Lee approves i.e. signs. Is it paid? 2 invoices wait. $5 is due."
FULL = TEXT + MORE


def doc(text: str) -> SourceDocument:
    return SourceDocument(id="D-1", kind="use_case", text=text)


def covers_once_in_order(text: str, spans: tuple) -> None:
    covered = "".join(s.text for s in spans)
    assert "".join(covered.split()) == "".join(text.split())
    assert all(a.end <= b.start for a, b in itertools.pairwise(spans))


def slices_match(text: str, spans: tuple) -> None:
    for span in spans:
        assert text[span.start : span.end] == span.text
        assert span.text == span.text.strip()


def test_spans_cover_every_character_once_in_order():
    spans = segment(doc(TEXT), first_id=1)
    covers_once_in_order(TEXT, spans)
    slices_match(TEXT, spans)
    assert [s.id for s in spans] == [f"SP-{n}" for n in range(1, len(spans) + 1)]
    assert all(s.document == "D-1" for s in spans)


def test_abbreviations_and_currency_dont_split():
    spans = segment(doc(TEXT), first_id=1)
    assert any(
        s.text.startswith("The assistant pays invoices under $4.00, e.g. coffee.")
        for s in spans
    )


def test_table_rows_and_list_items_are_spans():
    texts = [s.text for s in segment(doc(TEXT), 1)]
    assert "| Owner | Zoë |" in texts and "- Tom pastes names monthly." in texts


def test_second_paragraph_rules():
    spans = segment(doc(FULL), first_id=1)
    covers_once_in_order(FULL, spans)
    slices_match(FULL, spans)
    texts = [s.text for s in spans]
    # Dr. and i.e. are not sentence ends: one span holds the whole sentence.
    assert "Dr. Lee approves i.e. signs." in texts
    assert not any(s.text.endswith("Dr.") or s.text.endswith("i.e.") for s in spans)
    # ! and ? end sentences; a digit or $ after the gap starts a new span.
    assert "Is it paid?" in texts
    assert "2 invoices wait." in texts
    assert "$5 is due." in texts


def test_every_abbreviation_stays_inside_one_span():
    text = (
        "Mr. Kim and Ms. Kim met Dr. No. They saw the U.S. capitol vs. the "
        "rest, etc. today."
    )
    spans = segment(doc(text), first_id=1)
    covers_once_in_order(text, spans)
    slices_match(text, spans)
    assert [s.text for s in spans] == [text.strip()]


def test_exclamation_and_question_marks_split():
    text = "Watch out! Why now? Because."
    spans = segment(doc(text), first_id=1)
    assert [s.text for s in spans] == ["Watch out!", "Why now?", "Because."]


def test_digit_and_dollar_after_a_sentence_end_split():
    text = "First ends. 9 items follow. Then $4.00 due."
    spans = segment(doc(text), first_id=1)
    assert [s.text for s in spans] == [
        "First ends.",
        "9 items follow.",
        "Then $4.00 due.",
    ]


def test_numbers_and_currency_do_not_split():
    text = "It costs $4.00, or 3.5 kg, or 1,000 items."
    spans = segment(doc(text), first_id=1)
    assert [s.text for s in spans] == [text.strip()]


def test_lowercase_after_a_sentence_end_does_not_split():
    text = "No gap here. the next sentence starts lowercase. still going."
    spans = segment(doc(text), first_id=1)
    assert [s.text for s in spans] == [text.strip()]


def test_blank_lines_split_paragraphs():
    text = "One paragraph here.\n\nAnother paragraph there."
    spans = segment(doc(text), first_id=1)
    assert [s.text for s in spans] == [
        "One paragraph here.",
        "Another paragraph there.",
    ]


def test_star_and_numbered_list_items_split():
    text = "Intro line.\n* a bullet.\n1. a numbered item.\n2. another item."
    spans = segment(doc(text), first_id=1)
    assert [s.text for s in spans] == [
        "Intro line.",
        "* a bullet.",
        "1. a numbered item.",
        "2. another item.",
    ]


def test_a_list_item_with_two_sentences_is_one_span():
    text = "- Ship it. Then wait. | not a row."
    spans = segment(doc(text), first_id=1)
    assert [s.text for s in spans] == [text.strip()]


def test_a_table_row_with_a_sentence_end_is_one_span():
    text = "| a | b. Next |"
    spans = segment(doc(text), first_id=1)
    assert [s.text for s in spans] == [text.strip()]


def test_pipe_rows_are_spans_even_mid_text():
    text = "Lead in.\n| a | 1 |\n| b | 2 |\nTrail off."
    spans = segment(doc(text), first_id=1)
    assert [s.text for s in spans] == [
        "Lead in.",
        "| a | 1 |",
        "| b | 2 |",
        "Trail off.",
    ]


def test_first_id_numbers_the_spans_from_the_given_value():
    one = segment(doc(TEXT), first_id=1)
    seven = segment(doc(TEXT), first_id=7)
    assert [s.id for s in one] == [f"SP-{n}" for n in range(1, len(one) + 1)]
    assert [s.id for s in seven] == [f"SP-{n}" for n in range(7, 7 + len(seven))]
    assert [s.text for s in seven] == [s.text for s in one]
    assert [(s.start, s.end) for s in seven] == [(s.start, s.end) for s in one]


def test_spans_are_trimmed_to_non_whitespace():
    text = "  Padded sentence here.  \n\n  Next one.  "
    spans = segment(doc(text), first_id=1)
    assert [s.text for s in spans] == ["Padded sentence here.", "Next one."]
    slices_match(text, spans)


def test_segment_is_deterministic_and_resegments_one_span():
    first = segment(doc(FULL), first_id=1)
    again = segment(doc(FULL), first_id=1)
    assert first == again
    for span in first:
        alone = segment(doc(span.text), first_id=1)
        assert len(alone) == 1 and alone[0].text == span.text


def test_empty_text_yields_no_spans():
    assert segment(doc(""), first_id=1) == ()


def test_whitespace_only_text_yields_no_spans():
    assert segment(doc("  \n\t\n   "), first_id=1) == ()


def test_single_word_without_a_sentence_end_is_one_span():
    text = "just a fragment"
    spans = segment(doc(text), first_id=1)
    assert [s.text for s in spans] == ["just a fragment"]
    slices_match(text, spans)
