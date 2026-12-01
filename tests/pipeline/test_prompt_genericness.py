"""No prompt template shares three words in a row with a bundled case source.

A prompt that repeats a case's own phrasing teaches the model that case. Every
template under the prompts templates directory is read as text with the Jinja
markup removed, and its word triples are compared with those of every case
input. A triple that a template may share names the template in ALLOWED.
"""

import re
from pathlib import Path

CASES = Path(__file__).resolve().parents[1] / "cases"
TEMPLATES = (
    Path(__file__).resolve().parents[2]
    / "src"
    / "asago_stpa"
    / "pipeline"
    / "prompts"
    / "templates"
)
SOURCE_SUFFIXES = {".md", ".txt", ".json", ".yaml", ".yml"}

Triple = tuple[str, str, str]

# Phrases of the method itself or plain English that a source may repeat by
# chance, per template. Anything that sounds like a case is reworded instead.
ALLOWED: dict[str, set[Triple]] = {
    "s1_purpose_system.j2": {
        ("safety", "and", "security"),
        ("that", "lists", "the"),
    },
    "s2_build_system.j2": {
        ("acts", "on", "a"),
        ("of", "the", "organization"),
        ("part", "of", "the"),
        ("safety", "and", "security"),
        ("so", "that", "the"),
        ("system", "or", "its"),
        ("who", "is", "not"),
    },
    "s2_review_system.j2": {
        ("inputs", "and", "the"),
        ("it", "does", "not"),
        ("safety", "and", "security"),
    },
    "s3_coordination_system.j2": {("for", "any", "other")},
    "s3_process_model_system.j2": {
        ("information", "may", "be"),
        ("relative", "to", "the"),
        ("rely", "on", "the"),
        ("that", "rely", "on"),
    },
    "s4_judge_system.j2": {
        ("a", "set", "of"),
        ("in", "the", "context"),
        ("it", "does", "not"),
    },
    "s4_select_system.j2": {("the", "context", "of")},
}


def triples(text: str) -> set[Triple]:
    w = re.findall(r"[a-z][a-z'-]*", text.lower())
    return set(zip(w, w[1:], w[2:], strict=False))


def source_triples() -> set[Triple]:
    found: set[Triple] = set()
    for path in sorted(CASES.glob("*/inputs/**/*")):
        if path.is_file() and path.suffix in SOURCE_SUFFIXES:
            found |= triples(path.read_text(encoding="utf-8"))
    return found


def template_texts() -> dict[str, str]:
    markup = re.compile(r"\{[{%#].*?[}%#]\}", re.DOTALL)
    return {
        str(p.relative_to(TEMPLATES)): markup.sub("", p.read_text(encoding="utf-8"))
        for p in sorted(TEMPLATES.rglob("*.j2"))
    }


def test_no_three_words_of_a_template_appear_in_a_case_source():
    sources = source_triples()
    assert sources
    texts = template_texts()
    assert len(texts) >= 18
    for name, text in texts.items():
        shared = (triples(text) & sources) - ALLOWED.get(name, set())
        assert not shared, (name, sorted(shared))


def test_every_allowed_phrase_is_still_in_its_template_and_a_source():
    sources = source_triples()
    texts = template_texts()
    assert set(ALLOWED) <= set(texts)
    for name, allowed in ALLOWED.items():
        assert allowed <= triples(texts[name]), name
        assert allowed <= sources, name
