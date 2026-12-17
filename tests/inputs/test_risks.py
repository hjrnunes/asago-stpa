"""Tests for lossless risk-card loading."""

import json

import pytest

from asago_stpa.inputs.risks import load_risks
from asago_stpa.logic.judgements import canonical

CARD = {
    "risk_id": "credo-risk-026",
    "risk_name": "Fraud",
    "risk_description": "d",
    "threat": "t",
    "evidence": [
        {
            "text": "e",
            "document": "miniinstalments-org-ai-policy.pdf",
            "page": 3,
            "section": "2.1",
            "chunk_index": 4,
            "sentence_index": 1,
            "cross_encoder_score": 0.8,
        }
    ],
}


def test_policy_mapper_layout_keeps_ids_evidence_and_extras():
    risks, findings = load_risks({"risks": [CARD]})
    r = risks[0]
    assert r.risk_id == "credo-risk-026" and findings == ()
    assert (
        r.evidence[0].document,
        r.evidence[0].page,
        r.evidence[0].section,
    ) == ("miniinstalments-org-ai-policy.pdf", 3, "2.1")
    assert json.loads(r.evidence[0].extra_json) == {"cross_encoder_score": 0.8}
    assert json.loads(r.extra_json) == {"threat": "t"}
    assert json.loads(r.raw_json) == CARD


def test_duplicate_ids_fail_naming_the_id():
    with pytest.raises(ValueError, match="duplicate risk_id: r1"):
        load_risks([{"risk_id": "r1", "risk_name": "a", "risk_description": "d"}] * 2)


def test_empty_description_is_flagged():
    _, findings = load_risks(
        [{"risk_id": "r1", "risk_name": "a", "risk_description": ""}]
    )
    assert (findings[0].rule, findings[0].severity) == (
        "inputs.risk_incomplete",
        "warning",
    )


def test_bare_list_layout_equals_the_risks_layout():
    assert load_risks([CARD]) == load_risks({"risks": [CARD]})
    assert load_risks([]) == ((), ())
    assert load_risks({"risks": []}) == ((), ())


def test_two_empty_descriptions_get_handles_and_open_status():
    _, findings = load_risks(
        [
            {"risk_id": "r1", "risk_name": "a", "risk_description": ""},
            {"risk_id": "r2", "risk_name": "b", "risk_description": ""},
        ]
    )
    assert [f.id for f in findings] == ["n1", "n2"]
    assert [(f.rule, f.kind, f.severity, f.status, f.subjects) for f in findings] == [
        ("inputs.risk_incomplete", "coverage_gap", "warning", "open", ())
    ] * 2
    assert [f.message for f in findings] == [
        "risk r1 has no description",
        "risk r2 has no description",
    ]


def test_card_without_extras_or_evidence():
    risks, findings = load_risks(
        [{"risk_id": "r1", "risk_name": "a", "risk_description": "d"}]
    )
    r = risks[0]
    assert r.extra_json == "{}"
    assert r.evidence == ()
    assert findings == ()


def test_evidence_key_set_to_null_gives_no_evidence():
    risks, _ = load_risks(
        [
            {
                "risk_id": "r1",
                "risk_name": "a",
                "risk_description": "d",
                "evidence": None,
            }
        ]
    )
    assert risks[0].evidence == ()


def test_evidence_keeps_only_modelled_keys():
    risks, _ = load_risks(
        [
            {
                "risk_id": "r1",
                "risk_name": "a",
                "risk_description": "d",
                "evidence": [{"text": "t", "note": "n", "score": 0.5}],
            }
        ]
    )
    e = risks[0].evidence[0]
    assert (
        e.text,
        e.document,
        e.page,
        e.section,
        e.chunk_index,
        e.sentence_index,
    ) == ("t", None, None, None, None, None)
    assert json.loads(e.extra_json) == {"note": "n", "score": 0.5}


def test_evidence_item_without_text_defaults_to_empty():
    risks, _ = load_risks(
        [
            {
                "risk_id": "r1",
                "risk_name": "a",
                "risk_description": "d",
                "evidence": [
                    {"document": "miniinstalments-org-ai-policy.pdf", "note": "n"}
                ],
            }
        ]
    )
    e = risks[0].evidence[0]
    assert e.text == "" and e.document == "miniinstalments-org-ai-policy.pdf"
    assert json.loads(e.extra_json) == {"note": "n"}


def test_raw_json_is_canonical_and_stable():
    (first,), _ = load_risks([CARD])
    (second,), _ = load_risks([CARD])
    assert first.raw_json == second.raw_json
    assert first.raw_json == canonical(CARD)
    assert list(json.loads(first.raw_json)) == sorted(CARD)


def test_order_of_risks_is_preserved():
    cards = [
        {"risk_id": f"r{n}", "risk_name": f"name {n}", "risk_description": "d"}
        for n in (3, 1, 2)
    ]
    risks, _ = load_risks(cards)
    assert [r.risk_id for r in risks] == ["r3", "r1", "r2"]
    assert [r.name for r in risks] == ["name 3", "name 1", "name 2"]


def test_missing_name_and_description_keys_default_and_flag():
    risks, findings = load_risks([{"risk_id": "r1"}])
    assert (risks[0].name, risks[0].description) == ("", "")
    assert [f.message for f in findings] == ["risk r1 has no description"]


def test_malformed_input_is_rejected_with_value_errors():
    for bad in ("nope", 7, None):
        with pytest.raises(ValueError, match="a list of cards or an object"):
            load_risks(bad)
    for bad in ({"cards": [CARD]}, {"risks": "nope"}):
        with pytest.raises(ValueError, match="must hold a risks list"):
            load_risks(bad)
    with pytest.raises(ValueError, match="risk card 1 is not an object"):
        load_risks(["not a card"])
    with pytest.raises(ValueError, match="risk card 1 has no risk_id"):
        load_risks([{"risk_name": "a", "risk_description": "d"}])
    with pytest.raises(ValueError, match="risk card 1 has no risk_id"):
        load_risks([{"risk_id": "", "risk_name": "a", "risk_description": "d"}])
    with pytest.raises(ValueError, match="risk r1: evidence is not a list"):
        load_risks(
            [
                {
                    "risk_id": "r1",
                    "risk_name": "a",
                    "risk_description": "d",
                    "evidence": "nope",
                }
            ]
        )
    with pytest.raises(ValueError, match="risk r1: an evidence item is not an object"):
        load_risks(
            [
                {
                    "risk_id": "r1",
                    "risk_name": "a",
                    "risk_description": "d",
                    "evidence": [5],
                }
            ]
        )
