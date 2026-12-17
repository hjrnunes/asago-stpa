import hashlib
import tomllib
from pathlib import Path

import mutation_gate
import pytest
from hypothesis import settings
from mutation_gate import (
    CRITICAL_MODULES,
    Equivalent,
    judge,
    load_equivalents,
    main,
    module_path,
    parse_results,
    report,
)

S = "asago_stpa.logic.cubes.x_intersects__mutmut_3"
CUBES = ("asago_stpa.logic.cubes",)


def test_parse_results():
    text = (
        f"    {S}: survived\n"
        "    asago_stpa.pipeline.dag.x_apply__mutmut_1: no tests\nnoise\n"
    )
    assert parse_results(text) == (
        (S, "survived"),
        ("asago_stpa.pipeline.dag.x_apply__mutmut_1", "no tests"),
    )


def test_unlisted_survivor_fails():
    assert judge(((S, "survived"),), (), {S: "d1"}, CUBES) == (
        f"{S}: survived, not in mutation/equivalent-mutants.toml",
    )


def test_listed_survivor_with_same_diff_passes():
    listed = (Equivalent(S, "d1", "r"),)
    assert judge(((S, "survived"),), listed, {S: "d1"}, CUBES) == ()


def test_changed_diff_is_stale():
    listed = (Equivalent(S, "d0", "r"),)
    assert judge(((S, "survived"),), listed, {S: "d1"}, CUBES) == (
        f"{S}: stale entry (diff changed)",
    )


def test_listed_but_killed_is_stale():
    assert judge((), (Equivalent(S, "d1", "r"),), {}, CUBES) == (
        f"{S}: stale entry (no surviving mutant)",
    )


@pytest.mark.parametrize(
    "status", ["no tests", "suspicious", "segfault", "skipped", "not checked"]
)
def test_undetected_statuses_always_fail(status):
    listed = (Equivalent(S, "d1", "r"),)
    assert judge(((S, status),), listed, {}, CUBES)[0] == f"{S}: {status}"


@pytest.mark.parametrize("status", ["killed", "timeout", "caught by type check"])
def test_detected_statuses_pass(status):
    assert judge(((S, status),), (), {}, CUBES) == ()


def test_other_modules_are_ignored():
    assert judge(((S, "not checked"),), (), {}, ("asago_stpa.pipeline.dag",)) == ()


def test_blank_reason_is_rejected(tmp_path):
    p = tmp_path / "e.toml"
    p.write_text(f'[[mutant]]\nname = "{S}"\ndiff_sha256 = "d1"\nreason = " "\n')
    with pytest.raises(ValueError, match=S):
        load_equivalents(p)


def test_critical_modules_match_pyproject():
    conf = tomllib.loads(Path("pyproject.toml").read_text())["tool"]["mutmut"]
    assert conf["only_mutate"] == [module_path(m) for m in CRITICAL_MODULES]
    assert "paths_to_mutate" not in conf


def test_reviewed_list_parses():
    load_equivalents(Path("mutation/equivalent-mutants.toml"))


def test_report_counts_timeouts_separately():
    c = "asago_stpa.logic.cubes.x_contains__mutmut_"
    rs = (
        (S, "killed"),
        (c + "2", "timeout"),
        (c + "1", "timeout"),
        (S + "9", "survived"),
        ("asago_stpa.pipeline.dag.x_apply__mutmut_1", "timeout"),
    )
    assert report(rs, CUBES) == (
        f"killed: 1\ntimeout: 2\nsurvived: 1\ntimeouts (2):\n    {c}1\n    {c}2"
    )


def test_report_without_timeouts_has_no_timeout_list():
    assert report(((S, "killed"),), CUBES) == "killed: 1"


def test_critical_modules_are_the_thirty_four_reviewed_ones():
    assert len(CRITICAL_MODULES) == 34
    assert len(set(CRITICAL_MODULES)) == 34
    assert CRITICAL_MODULES == (
        "asago_stpa.logic.compatibility",
        "asago_stpa.logic.graph",
        "asago_stpa.logic.claim_state",
        "asago_stpa.logic.availability",
        "asago_stpa.logic.eligibility",
        "asago_stpa.contract",
        "asago_stpa.logic.cubes",
        "asago_stpa.logic.context_table",
        "asago_stpa.logic.judgements",
        "asago_stpa.logic.seeds",
        "asago_stpa.logic.freshness",
        "asago_stpa.pipeline.dag",
        "asago_stpa.pipeline.status",
        "asago_stpa.pipeline.calls",
        "asago_stpa.pipeline.validators.common",
        "asago_stpa.pipeline.validators.s1",
        "asago_stpa.pipeline.validators.s2",
        "asago_stpa.pipeline.validators.s2_checks",
        "asago_stpa.pipeline.validators.s3",
        "asago_stpa.pipeline.validators.s4",
        "asago_stpa.pipeline.validators.s5",
        "asago_stpa.pipeline.stages.s2_structure",
        "asago_stpa.pipeline.stages.s3_conflicts",
        "asago_stpa.pipeline.stages.s3_process_models",
        "asago_stpa.pipeline.stages.s4_ucas",
        "asago_stpa.pipeline.stages.s4_records",
        "asago_stpa.resolve",
        "asago_stpa.acquire.approval",
        "asago_stpa.logic.current",
        "asago_stpa.pipeline.validators.s2_scope",
        "asago_stpa.pipeline.stages.s2_scope",
        "asago_stpa.logic.attribution",
        "asago_stpa.pipeline.validators.s5_risk",
        "asago_stpa.pipeline.stages.s5_risk",
    )


def test_module_path_maps_dots_to_directories():
    assert module_path("asago_stpa.logic.cubes") == "src/asago_stpa/logic/cubes.py"
    assert module_path("asago_stpa.pipeline.dag") == "src/asago_stpa/pipeline/dag.py"


def test_parse_results_keeps_multi_word_statuses_and_ignores_unindented_lines():
    text = (
        "Running mutation testing\n"
        f"    {S}: caught by type check\n"
        f"{S}: survived\n"
        "    not a result line\n"
    )
    assert parse_results(text) == ((S, "caught by type check"),)


def test_report_orders_statuses_then_other_statuses_alphabetically():
    names = [f"asago_stpa.logic.cubes.x_f__mutmut_{n}" for n in range(1, 8)]
    statuses = [
        "survived",
        "suspicious",
        "killed",
        "caught by type check",
        "no tests",
        "timeout",
        "segfault",
    ]
    assert report(tuple(zip(names, statuses, strict=True)), CUBES).splitlines()[:7] == [
        "killed: 1",
        "timeout: 1",
        "caught by type check: 1",
        "survived: 1",
        "no tests: 1",
        "segfault: 1",
        "suspicious: 1",
    ]


def test_report_of_no_mutants_is_empty():
    assert report((), CUBES) == ""


def test_module_prefix_needs_the_dot():
    other = "asago_stpa.logic.cubes_extra.x_f__mutmut_1"
    assert judge(((other, "survived"),), (), {}, CUBES) == ()


def test_problems_come_sorted_by_mutant_name_and_status_comes_first():
    a = "asago_stpa.logic.cubes.x_a__mutmut_1"
    b = "asago_stpa.logic.cubes.x_b__mutmut_1"
    listed = (Equivalent(b, "d", "r"), Equivalent(a, "d", "r"))
    results = ((b, "suspicious"), (a, "survived"))
    assert judge(results, listed, {a: "other"}, CUBES) == (
        f"{a}: stale entry (diff changed)",
        f"{b}: suspicious",
        f"{b}: stale entry (no surviving mutant)",
    )


def test_stale_entry_in_an_unselected_module_is_ignored():
    listed = (Equivalent(S, "d1", "r"),)
    assert judge((), listed, {}, ("asago_stpa.pipeline.dag",)) == ()


def entry(**fields):
    base = {"name": S, "diff_sha256": "d1", "reason": "why"}
    base.update(fields)
    lines = [f'{key} = "{value}"' for key, value in base.items() if value is not None]
    return "[[mutant]]\n" + "\n".join(lines) + "\n"


def write(tmp_path, body):
    p = tmp_path / "e.toml"
    p.write_text(body)
    return p


def test_loads_entries_in_order(tmp_path):
    other = S + "9"
    body = entry() + entry(name=other, diff_sha256="d2", reason="same text")
    assert load_equivalents(write(tmp_path, body)) == (
        Equivalent(S, "d1", "why"),
        Equivalent(other, "d2", "same text"),
    )


def test_a_file_with_only_comments_has_no_entries(tmp_path):
    assert load_equivalents(write(tmp_path, "# one\n# two\n")) == ()


@pytest.mark.parametrize("key", ["name", "diff_sha256", "reason"])
def test_missing_key_is_rejected_naming_the_entry(tmp_path, key):
    body = entry(**{key: None})
    with pytest.raises(ValueError, match=r"entry 1.*" + key):
        load_equivalents(write(tmp_path, body))


def test_repeated_name_is_rejected(tmp_path):
    body = entry() + entry(reason="again")
    with pytest.raises(ValueError, match=f"{S}.*more than once"):
        load_equivalents(write(tmp_path, body))


def test_unknown_key_is_rejected(tmp_path):
    body = entry() + 'note = "x"\n'
    with pytest.raises(ValueError, match=f"{S}.*note"):
        load_equivalents(write(tmp_path, body))


def test_blank_diff_is_rejected(tmp_path):
    with pytest.raises(ValueError, match=S):
        load_equivalents(write(tmp_path, entry(diff_sha256="")))


def test_non_string_value_is_rejected(tmp_path):
    body = f'[[mutant]]\nname = "{S}"\ndiff_sha256 = 3\nreason = "why"\n'
    with pytest.raises(ValueError, match=S):
        load_equivalents(write(tmp_path, body))


def test_unknown_top_level_key_is_rejected(tmp_path):
    with pytest.raises(ValueError, match="mutants"):
        load_equivalents(write(tmp_path, 'mutants = ["x"]\n'))


class FakeMutmut:
    """Stands in for the mutmut command line."""

    def __init__(self, results, diffs=None):
        self.results = results
        self.diffs = diffs or {}
        self.calls = []

    def __call__(self, *args):
        self.calls.append(args)
        if args[0] == "results":
            return "".join(f"    {n}: {s}\n" for n, s in self.results)
        return self.diffs[args[1]]


@pytest.fixture
def gate(tmp_path, monkeypatch):
    path = tmp_path / "equivalent-mutants.toml"
    path.write_text("")
    monkeypatch.setattr(mutation_gate, "EQUIVALENTS", path)

    def install(results, diffs=None, body=""):
        path.write_text(body)
        fake = FakeMutmut(results, diffs)
        monkeypatch.setattr(mutation_gate, "run_mutmut", fake)
        return fake

    return install


def test_list_prints_every_critical_module(capsys):
    assert main(["--list"]) == 0
    assert capsys.readouterr().out.splitlines() == list(CRITICAL_MODULES)


def test_main_passes_when_every_mutant_is_detected(gate, capsys):
    fake = gate(((S, "killed"),))
    assert main(["asago_stpa.logic.cubes"]) == 0
    assert capsys.readouterr().out.splitlines() == ["killed: 1", "mutation gate: OK"]
    assert fake.calls == [("results", "--all", "true")]


def test_main_fails_on_an_unlisted_survivor(gate, capsys):
    gate(((S, "killed"), (S + "9", "survived")), {S + "9": "diff text\n"})
    assert main(["asago_stpa.logic.cubes"]) == 1
    out = capsys.readouterr().out.splitlines()
    assert out[0] == "killed: 1"
    assert out[-1] == (f"{S}9: survived, not in mutation/equivalent-mutants.toml")


def test_main_hashes_the_diff_of_a_listed_survivor(gate, capsys):
    diff = "--- a\n+++ b\n"
    sha = hashlib.sha256(diff.encode()).hexdigest()
    fake = gate(((S, "survived"),), {S: diff}, entry(diff_sha256=sha))
    assert main(["asago_stpa.logic.cubes"]) == 0
    assert capsys.readouterr().out.splitlines()[-1] == "mutation gate: OK"
    assert ("show", S) in fake.calls


def test_main_reports_a_stale_listed_entry(gate, capsys):
    gate(((S, "survived"),), {S: "new diff"}, entry(diff_sha256="0" * 64))
    assert main(["asago_stpa.logic.cubes"]) == 1
    assert f"{S}: stale entry (diff changed)" in capsys.readouterr().out


def test_main_defaults_to_every_critical_module(gate, capsys):
    other = "asago_stpa.pipeline.dag.x_apply__mutmut_1"
    gate(((other, "no tests"),))
    assert main([]) == 1
    assert f"{other}: no tests" in capsys.readouterr().out


def test_main_ignores_modules_it_was_not_asked_about(gate, capsys):
    gate(((S, "no tests"),))
    assert main(["asago_stpa.pipeline.dag"]) == 0
    assert capsys.readouterr().out.splitlines()[-1] == "mutation gate: OK"


def test_hypothesis_profile_is_derandomised():
    current = settings()
    assert current.derandomize is True
    assert current.deadline is None
    assert current.database is None


def test_every_critical_module_is_a_file_that_mutmut_selects():
    ROOT = Path(__file__).resolve().parent.parent
    selected = tomllib.loads((ROOT / "pyproject.toml").read_text())["tool"]["mutmut"][
        "only_mutate"
    ]
    assert [module_path(m) for m in CRITICAL_MODULES] == selected
    assert [p for p in selected if not (ROOT / p).is_file()] == []
