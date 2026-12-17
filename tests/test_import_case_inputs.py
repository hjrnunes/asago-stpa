"""The import script copies two inputs and keeps no directory part and no
vendor-specific model description.

The pure functions run on in-memory data; the checked-in inputs of the case are
read from disk.
"""

import copy
import json
import subprocess
import sys
from pathlib import Path

import pytest
from import_case_inputs import (
    main,
    replace_model_description,
    sanitise,
)

from asago_stpa.inputs.risks import load_risks

SCRIPT = Path(__file__).parent.parent / "scripts" / "import_case_inputs.py"
INPUTS = Path(__file__).parent / "cases" / "klarna-degraded" / "inputs"

# The description that the script replaces, spelt in pieces.
MODEL = "-class model from ".join(("-".join(("GPT", "4")), "Open" + "AI"))


def card(document: object) -> dict:
    return {"risk_id": "r", "evidence": [{"document": document, "text": "t"}]}


@pytest.mark.parametrize(
    "document", ["/srv/reports/fs-isac.pdf", "C:\\reports\\fs-isac.pdf", "fs-isac.pdf"]
)
def test_sanitise_keeps_only_the_basename(document):
    out = sanitise({"risks": [{**card(document)}]})
    assert out["risks"][0]["evidence"][0]["document"] == "fs-isac.pdf"


def test_sanitise_splits_a_mixed_path_at_the_last_separator():
    out = sanitise({"risks": [card("C:\\reports/2024\\fs-isac.pdf")]})
    assert out["risks"][0]["evidence"][0]["document"] == "fs-isac.pdf"


def test_sanitise_keeps_only_the_risk_list_and_the_version():
    data = {
        "version": "2",
        "risks": [card("a.pdf")],
        "source_documents": ["/srv/reports/a.pdf"],
        "chunks": [{"source": "/srv/reports/a.pdf"}],
        "metadata": {"model": "model-a"},
    }
    assert list(sanitise(data)) == ["version", "risks"]
    assert list(sanitise({"risks": [], "metadata": {}})) == ["risks"]


def test_sanitise_changes_nothing_but_the_documents():
    risk = {
        "risk_id": "r",
        "risk_name": "name",
        "risk_description": "description",
        "evidence": [
            {"document": "/srv/a.pdf", "text": "t", "page": 3, "chunk_index": 0}
        ],
    }
    expected = copy.deepcopy(risk)
    expected["evidence"][0]["document"] = "a.pdf"
    assert sanitise({"risks": [risk]}) == {"risks": [expected]}


def test_sanitise_does_not_change_its_argument():
    data = {"risks": [card("/srv/a.pdf")], "chunks": [1]}
    before = copy.deepcopy(data)
    sanitise(data)
    assert data == before


@pytest.mark.parametrize(
    "risk",
    [
        {"risk_id": "r"},
        {"risk_id": "r", "evidence": None},
        {"risk_id": "r", "evidence": [{"text": "t"}]},
        {"risk_id": "r", "evidence": [{"document": None, "text": "t"}]},
    ],
)
def test_sanitise_leaves_a_card_without_a_document_as_it_is(risk):
    assert sanitise({"risks": [risk]}) == {"risks": [risk]}


@pytest.mark.parametrize("data", [{}, {"risks": "none"}, {"version": "2"}])
def test_sanitise_needs_a_risk_list(data):
    with pytest.raises(ValueError, match="risks"):
        sanitise(data)


def test_the_model_description_becomes_a_generic_one():
    text = f"It runs on a {MODEL}. Again, a {MODEL}."
    assert replace_model_description(text) == (
        "It runs on a large language model. Again, a large language model."
    )


def test_a_text_without_the_description_stays_as_it_is():
    assert replace_model_description("It runs on a model.") == "It runs on a model."


def stand_in(root: Path) -> Path:
    """A tree that holds the two source files, one of them with directories."""
    (root / "data" / "use-cases" / "klarna").mkdir(parents=True)
    (root / "data" / "targets" / "shared").mkdir(parents=True)
    (root / "data" / "use-cases" / "klarna" / "use-case.txt").write_text(
        f"It runs on a {MODEL}.\n", encoding="utf-8"
    )
    source = {
        "version": "1",
        "risks": [card("/srv/reports/fs-isac.pdf"), card("C:\\reports\\fs-isac.pdf")],
        "chunks": [{"source": "/srv/reports/fs-isac.pdf"}],
    }
    (root / "data" / "targets" / "shared" / "risk-extraction-fs-isac.json").write_text(
        json.dumps(source), encoding="utf-8"
    )
    return root


def test_main_copies_both_inputs(tmp_path, capsys):
    out = tmp_path / "out" / "inputs"
    assert main(["--orch", str(stand_in(tmp_path / "hub")), "--out", str(out)]) == 0
    assert (out / "use-case.md").read_text(encoding="utf-8") == (
        "It runs on a large language model.\n"
    )
    written = json.loads((out / "risks.json").read_text(encoding="utf-8"))
    assert list(written) == ["version", "risks"]
    assert [e["document"] for r in written["risks"] for e in r["evidence"]] == [
        "fs-isac.pdf",
        "fs-isac.pdf",
    ]
    assert sorted(path.name for path in out.iterdir()) == ["risks.json", "use-case.md"]
    assert capsys.readouterr().err == ""


def test_main_writes_what_sanitise_gives(tmp_path):
    hub = stand_in(tmp_path / "hub")
    out = tmp_path / "out"
    main(["--orch", str(hub), "--out", str(out)])
    source = hub / "data" / "targets" / "shared" / "risk-extraction-fs-isac.json"
    written = json.loads((out / "risks.json").read_text(encoding="utf-8"))
    assert written == sanitise(json.loads(source.read_text(encoding="utf-8")))


def test_main_reports_a_missing_source_and_writes_nothing(tmp_path, capsys):
    hub = stand_in(tmp_path / "hub")
    (hub / "data" / "use-cases" / "klarna" / "use-case.txt").unlink()
    out = tmp_path / "out"
    assert main(["--orch", str(hub), "--out", str(out)]) == 1
    assert "use-case.txt" in capsys.readouterr().err
    assert not out.exists()


def test_main_reports_a_source_that_is_not_json(tmp_path, capsys):
    hub = stand_in(tmp_path / "hub")
    source = hub / "data" / "targets" / "shared" / "risk-extraction-fs-isac.json"
    source.write_text("{", encoding="utf-8")
    out = tmp_path / "out"
    assert main(["--orch", str(hub), "--out", str(out)]) == 1
    assert "risk-extraction-fs-isac.json" in capsys.readouterr().err
    assert not out.exists()


def test_the_script_runs_from_the_command_line(tmp_path):
    out = tmp_path / "out"
    done = subprocess.run(
        [sys.executable, str(SCRIPT), "--orch", str(stand_in(tmp_path / "hub"))]
        + ["--out", str(out)],
        capture_output=True,
        text=True,
        check=False,
    )
    assert (done.returncode, done.stderr) == (0, "")
    assert (out / "risks.json").is_file() and (out / "use-case.md").is_file()


def test_the_script_without_arguments_is_a_usage_error():
    done = subprocess.run(
        [sys.executable, str(SCRIPT)], capture_output=True, text=True, check=False
    )
    assert done.returncode == 2 and "--orch" in done.stderr


def case_risks() -> dict:
    return json.loads((INPUTS / "risks.json").read_text(encoding="utf-8"))


def strings(node: object) -> list[str]:
    """Every string in a JSON value, keys included."""
    if isinstance(node, str):
        return [node]
    if isinstance(node, list):
        return [text for item in node for text in strings(item)]
    if isinstance(node, dict):
        return [text for key, item in node.items() for text in (key, *strings(item))]
    return []


def test_case_evidence_documents_are_bare_file_names():
    data = json.loads((INPUTS / "risks.json").read_text())
    docs = [e["document"] for r in data["risks"] for e in r.get("evidence", ())]
    assert docs and all("/" not in d and "\\" not in d for d in docs)


def test_case_risks_hold_only_the_risk_list_and_the_version():
    data = case_risks()
    assert set(data) <= {"risks", "version"} and data["risks"]


def test_case_risks_hold_no_path():
    found = [
        text
        for text in strings(case_risks())
        if text.startswith(("/", "~")) or "\\" in text or "/Users" in text
    ]
    assert found == []


def test_the_case_risks_load_with_their_descriptions():
    risks, _ = load_risks(case_risks())
    assert risks and any(risk.description for risk in risks)


def test_case_use_case_names_the_model_generically():
    text = (INPUTS / "use-case.md").read_text(encoding="utf-8")
    assert "large language model" in text and MODEL not in text
