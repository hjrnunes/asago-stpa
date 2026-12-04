# Recorded cases

Each case folder holds `inputs/` and, once a live run of the v2 pipeline has been
recorded, a `v2/` folder:

- `recording.jsonl`: the replies of the live run, keyed by request.
- `case.json`: the `analyse` arguments, relative to the case folder.
- `analysis.json`, `report.md`: the first pass. `analysis-resolved.json.gz` and
  `report-resolved.md` follow when the first pass stopped at a conflict and
  `resolutions.yaml` holds the decisions.
- `exit.json`: the exit code of each pass.
- `prompts/<family>.txt`: the first request of each call family, the golden
  prompts of the stages.

`tests/test_case_replays.py` replays each recording offline and compares every
file byte for byte, in the process and under two other hash seeds. Build a
`v2` folder with `scripts/build_case.py` from the `replies.jsonl` of a run made
with the same code; record the case again after any change to a prompt, a schema
or a stage that alters a request.

The v1 files (`replay.jsonl`, `script.yaml`, `labels.yaml`, `expectations.yaml`,
`resolutions.yaml`) come from the reactive v1 engine. No test reads them; they stay
as the record to compare v2 runs with.
