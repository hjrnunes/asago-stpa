"""The obligation table, the prompt pins and the spent-cap reading."""

from helpers import snapshot

from asago_stpa.model.ledger import Budgets, RequestRecord
from asago_stpa.pipeline.obligations import OBLIGATIONS, for_stage, method_digest
from asago_stpa.pipeline.prompts import template_hashes
from asago_stpa.pipeline.status import spent_cap


def request(input_tokens: int = 0, output_tokens: int = 0) -> RequestRecord:
    return RequestRecord(
        request_id="r",
        family="f",
        children=(),
        attempt=0,
        acquirer="scripted",
        model_profile=None,
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        transport_retries=0,
        outcome="applied",
        reply_digest="d",
    )


def test_every_stage_carries_obligations():
    for stage in range(1, 6):
        assert for_stage(stage), stage
    assert {o.stage for o in OBLIGATIONS} == {1, 2, 3, 4, 5}


def test_names_are_unique_and_for_stage_keeps_table_order():
    names = [o.name for o in OBLIGATIONS]
    assert len(set(names)) == len(names)
    assert [o for s in range(1, 6) for o in for_stage(s)] == sorted(
        OBLIGATIONS, key=lambda o: o.stage
    )


def test_the_digest_is_stable_and_names_the_table():
    assert method_digest() == method_digest()
    assert len(method_digest()) == 64


def test_the_template_hashes_cover_each_prompt_module_once():
    hashes = template_hashes()
    paths = [path for path, _ in hashes]
    assert paths == sorted(set(paths))
    assert paths and all(p.startswith("pipeline/prompts/") for p in paths)
    assert all(len(digest) == 64 for _, digest in hashes)
    assert hashes == template_hashes()


def test_a_run_under_both_caps_has_none_spent():
    assert spent_cap(snapshot(), Budgets(max_requests=2, max_tokens=100)) is None


def test_the_request_cap_is_spent_at_the_count():
    snap = snapshot().model_copy(update={"requests": (request(), request())})
    note = spent_cap(snap, Budgets(max_requests=2, max_tokens=1000))
    assert note == "the request cap of 2 is spent (2 made)"


def test_the_token_cap_is_spent_at_the_total():
    snap = snapshot().model_copy(update={"requests": (request(60, 40),)})
    note = spent_cap(snap, Budgets(max_requests=5, max_tokens=100))
    assert note == "the token cap of 100 is spent (100 used)"
