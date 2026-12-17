import subprocess
from pathlib import Path

SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "mutation.sh"


def run(*modules: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["bash", str(SCRIPT), *modules], capture_output=True, text=True, timeout=60
    )


def test_a_module_name_that_names_no_file_fails_with_a_message():
    done = run("validators.s5")
    assert done.returncode == 2
    assert "validators.s5 names no file (src/validators/s5.py)" in done.stderr
    assert "full dotted name" in done.stderr


def test_every_unresolved_name_is_reported_even_when_another_resolves():
    done = run("asago_stpa.logic.cubes", "short.one", "short.two")
    assert done.returncode == 2
    assert "short.one names no file" in done.stderr
    assert "short.two names no file" in done.stderr
    assert "asago_stpa.logic.cubes names no file" not in done.stderr
