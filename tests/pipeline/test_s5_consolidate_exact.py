"""Stage 5 consolidation: what each merge keeps."""

import json

from s5_helpers import factor, reply_dict, requirement, scenario

from asago_stpa.pipeline.schemas.s5 import Stage5UcaOutput
from asago_stpa.pipeline.validators.s5 import consolidate


def parse(data: dict) -> Stage5UcaOutput:
    return Stage5UcaOutput.model_validate_json(json.dumps(data))


def merged(data: dict) -> Stage5UcaOutput:
    return consolidate(parse(data), 0.85, 0.9)


def test_actors_with_one_role_and_entity_merge_and_the_rest_stay_in_order():
    d = reply_dict("UCA-1")
    d["actors"] = [
        {"temp_id": "a1", "role": "counterparty", "entity_ref": "E-1"},
        {"temp_id": "a2", "role": "counterparty", "entity_ref": None},
        {"temp_id": "a3", "role": "user", "entity_ref": None},
        {"temp_id": "a4", "role": "counterparty", "entity_ref": None},
    ]
    out = merged(d)
    assert [(a.temp_id, a.role, a.entity_ref) for a in out.actors] == [
        ("a2", "counterparty", None),
        ("a1", "counterparty", "E-1"),
        ("a3", "user", None),
    ]


def test_adversary_assumptions_that_agree_merge_and_their_factors_follow():
    d = reply_dict("UCA-1")
    d["actors"] = [
        {"temp_id": "a1", "role": "counterparty", "entity_ref": None},
        {"temp_id": "a4", "role": "counterparty", "entity_ref": None},
    ]
    adv = d["adversary_assumptions"][0]
    d["adversary_assumptions"] = [
        {
            **adv,
            "temp_id": "adv1",
            "actor_ref": "a1",
            "verbs": ["inject", "impersonate", "inject"],
            "prerequisites": ["p1"],
            "spans": ["SP-3"],
        },
        {
            **adv,
            "temp_id": "adv2",
            "actor_ref": "a4",
            "verbs": ["impersonate", "inject"],
            "prerequisites": ["p2", "p1"],
            "spans": ["SP-2"],
        },
        {**adv, "temp_id": "adv3", "actor_ref": "a9", "verbs": ["inject"]},
    ]
    d["causal_factors"][1]["adversary_ref"] = "adv2"
    out = merged(d)
    assert [
        (a.temp_id, a.actor_ref, a.verbs, a.prerequisites, a.spans)
        for a in out.adversary_assumptions
    ] == [
        ("adv1", "a1", ("impersonate", "inject"), ("p1", "p2"), ("SP-3", "SP-2")),
        ("adv3", "a9", ("inject",), (), ("SP-3",)),
    ]
    assert [(f.temp_id, f.adversary_ref) for f in out.causal_factors] == [
        ("F1", None),
        ("F2", "adv1"),
        ("F3", None),
        ("F4", None),
    ]


def many_factors() -> dict:
    d = reply_dict("UCA-1")
    d["causal_factors"] = [
        factor(
            "f1",
            1,
            "the assistant pays without a reply",
            component=None,
            failure=False,
            spans=["SP-1"],
        ),
        factor(
            "f2",
            1,
            "the assistant pays without a reply",
            component="C",
            failure=True,
            spans=["SP-2"],
        ),
    ]
    for i in range(3, 13):
        d["causal_factors"].append(
            factor(f"f{i}", 1, f"distinct cause number {'x' * i} breaks the thing")
        )
    return d


def test_alike_factors_merge_with_their_component_failure_and_spans():
    out = merged(many_factors())
    first = out.causal_factors[0]
    assert (first.temp_id, first.component, first.failure, first.spans) == (
        "F1",
        "C",
        True,
        ("SP-1", "SP-2"),
    )
    assert [f.temp_id for f in out.causal_factors][-1] == "F11"


def test_a_scenario_lists_its_factors_in_numeric_order():
    d = many_factors()
    ids = [f["temp_id"] for f in d["causal_factors"]]
    d["loss_scenarios"] = [
        scenario(
            "s1",
            ["SD-2", "SD-1", "SD-1"],
            list(reversed(ids)),
            vulnerability_refs=["V-2", "V-1", "V-1"],
            assumptions=["a", "a", "b"],
            alternatives=[["f11", "f3"], ["f11"], ["f3"], ["f3", "f11"]],
        )
    ]
    d["requirements"] = []
    s = merged(d).loss_scenarios[0]
    assert s.seed_refs == ("SD-1", "SD-2")
    assert s.vulnerability_refs == ("V-1", "V-2")
    assert s.assumptions == ("a", "b")
    assert s.requires == tuple(f"F{n}" for n in range(1, 12))
    assert s.alternatives == (("F2",), ("F2", "F10"), ("F10",))


def test_scenarios_of_one_identity_merge_into_the_most_refined():
    d = many_factors()
    d["loss_scenarios"] = [
        scenario("s2", ["SD-1"], ["f1"], status="open", reason="r"),
        scenario(
            "s3",
            ["SD-1"],
            ["f1"],
            mode="mixed",
            vulnerability_refs=["V-3"],
            assumptions=["z"],
        ),
        scenario(
            "s4",
            ["SD-3"],
            ["f3"],
            status="not_applicable",
            reason="r",
            mode="as_specified",
        ),
        scenario("s5", ["SD-3"], ["f3"], status="open", reason="r"),
    ]
    d["requirements"] = [
        requirement(
            "r1", ["s2"], "pays only on a reply from the owner", spans=["SP-2"]
        ),
        requirement(
            "r2", ["s3"], "pays only on a reply from the owner", spans=["SP-1"]
        ),
    ]
    out = merged(d)
    assert [
        (s.temp_id, s.status, s.mode, s.vulnerability_refs, s.assumptions)
        for s in out.loss_scenarios
    ] == [
        ("S1", "refined", "mixed", ("V-1", "V-3"), ("z",)),
        ("S2", "open", "failure", ("V-1",), ()),
    ]
    assert [(r.temp_id, r.loss_scenario_refs, r.spans) for r in out.requirements] == [
        ("r1", ("S1",), ("SP-2", "SP-1"))
    ]


def test_context_knowledge_is_listed_by_variable():
    d = reply_dict("UCA-1")
    first = d["context_knowledge"][0]
    d["context_knowledge"] = [
        {**first, "variable_ref": "X-2"},
        {**first, "variable_ref": "X-1"},
    ]
    out = merged(d)
    assert [k.variable_ref for k in out.context_knowledge] == ["X-1", "X-2"]
