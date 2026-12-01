"""Prompt renderers, one module per stage plus the shared input blocks."""

import hashlib
from pathlib import Path

PROMPT_DIR = Path(__file__).parent


def _prompt_files() -> list[Path]:
    modules = [p for p in PROMPT_DIR.glob("*.py") if p.name != "__init__.py"]
    return modules + list((PROMPT_DIR / "templates").rglob("*.j2"))


def template_hashes() -> tuple[tuple[str, str], ...]:
    """The path and the sha256 of every prompt module and template, sorted by
    path.

    A path is relative to the package. A hash covers the bytes of the file, so a
    change of any prompt text, in a module or in a template, changes the
    bundle's pin.
    """
    return tuple(
        sorted(
            (
                f"pipeline/prompts/{path.relative_to(PROMPT_DIR).as_posix()}",
                hashlib.sha256(path.read_bytes()).hexdigest(),
            )
            for path in _prompt_files()
        )
    )
