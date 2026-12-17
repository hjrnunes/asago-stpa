"""Dead-context lint: a prompt that reads a table of the snapshot shows it.

Each builder runs on a snapshot wrapped in a proxy that notes which tables it
reads. A table that holds records and that the builder read, but none of whose
ids or texts reach the rendered prompt, is context the builder gathers and drops. Where
the prompt reads a table only to look names up, the exemption names the reason.
"""

import asyncio

import pytest
from s3_helpers import fake_stage_one, fake_stage_two, initial
from s4_helpers import frozen as frozen4
from s5_helpers import frozen_snapshot

from asago_stpa.model.snapshot import TABLES, Snapshot
from asago_stpa.pipeline.prompts.s3 import coordination_prompt, process_model_prompt
from asago_stpa.pipeline.prompts.s4 import judge_messages, select_messages
from asago_stpa.pipeline.prompts.s5 import user_prompt
from asago_stpa.pipeline.stage import DEFAULT_LIMITS
from asago_stpa.pipeline.stages.s4_facts import candidates, event_ids
from asago_stpa.pipeline.validators.s5 import slice_of

NAMES = {name for name, _ in TABLES}


class Watched:
    """A snapshot that records the tables read through it."""

    def __init__(self, snap: Snapshot) -> None:
        self._snap = snap
        self.read: set[str] = set()

    def __getattr__(self, name: str):
        if name in NAMES:
            self.read.add(name)
        return getattr(self._snap, name)


def _stage3() -> Snapshot:
    return asyncio.run(
        fake_stage_two(asyncio.run(fake_stage_one(initial(), None)), None)
    )


def _process_model(snap):
    return process_model_prompt(snap, "E-2", DEFAULT_LIMITS)[1]


def _coordination(snap):
    return coordination_prompt(snap, ("E-1", "E-2"))[1]


def _select(snap):
    action = snap.control_actions[1]
    return select_messages(snap, action, candidates(snap, action), 5, 64)[1]


def _judge(snap):
    action = snap.control_actions[0]
    return judge_messages(snap, action, candidates(snap, action), event_ids(snap))[1]


def _scenarios(snap):
    return user_prompt(snap, slice_of(snap, "UCA-1"))


# builder, snapshot, tables read that the prompt shows no id of, and why.
JOIN = "a join table: it picks the records shown, and holds nothing to show"
LINKS = "a link of two short ids: the prompt shows both, with the holder's name"
INDEX = "read only to build the id index that names the records"
OWNERS = "it only tells which controllers a flow id belongs to"
AGENT = "it only tells which entities are the agent under test"
CHOSEN = "it chooses the variables and domains, which the caller passes in as columns"
CASES = {
    "process model": (_process_model, _stage3, {"allocations": JOIN}),
    "coordination": (
        _coordination,
        _stage3,
        {"allocations": LINKS, "information_flows": OWNERS},
    ),
    "context selection": (
        _select,
        frozen4,
        {"allocations": JOIN, "beliefs": CHOSEN, "claims": CHOSEN},
    ),
    "judgement": (
        _judge,
        frozen4,
        {"allocations": JOIN, "beliefs": CHOSEN, "claims": CHOSEN},
    ),
    "scenarios": (
        _scenarios,
        frozen_snapshot,
        {"allocations": JOIN, "losses": INDEX, "entity_scopes": AGENT},
    ),
}


def _words(record) -> list[str]:
    """The id of a record and its text fields of four characters or more."""
    values = (getattr(record, name) for name in type(record).model_fields)
    return [record.id, *(v for v in values if isinstance(v, str) and len(v) >= 4)]


def _shown(snap: Snapshot, table: str, text: str) -> bool:
    return any(w in text for r in getattr(snap, table) for w in _words(r))


@pytest.mark.parametrize("name", CASES)
def test_every_table_a_prompt_reads_shows_in_it(name):
    build, make, exempt = CASES[name]
    snap = make()
    watched = Watched(snap)
    text = build(watched)
    held = {t for t in watched.read if getattr(snap, t)}
    dead = {t for t in held if not _shown(snap, t, text)}
    assert dead == set(exempt), f"{name} reads {sorted(dead - set(exempt))} for nothing"
    assert held, f"{name} read no table: the proxy does not see its reads"
