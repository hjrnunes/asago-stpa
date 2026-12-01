"""The approved-profiles file: which model families a live run may use.

The families live in a local TOML file that no repository holds, so this module
names none. The file holds one key, `families`, a non-empty list of distinct
strings without whitespace. A profile name is approved when it equals a family
or starts with the family and a dash. An optional second key, `two_step`, lists
the families whose profiles may set `structured_mode = "reason_then_extract"`;
the list may be empty, and a family on it must also be on `families`.

Approval fails closed: a missing, unreadable or malformed file, or a name that
no family covers, raises `ApprovalError`. The caller maps that error to a usage
failure before it reads any profile secret.
"""

import tomllib
from collections.abc import Mapping, Sequence
from pathlib import Path

from asago_stpa.model.base import Frozen

ENV_VAR = "ASAGO_STPA_APPROVED_PROFILES"
FILE_NAME = "approved-profiles.toml"
APP_DIR = "asago-stpa"
KEY = "families"
TWO_STEP_KEY = "two_step"


class Approvals(Frozen):
    """What the approved-profiles file allows: the families of the live run and
    the families that may use the two-step reply mode."""

    families: tuple[str, ...]
    two_step: tuple[str, ...] = ()


class ApprovalError(ValueError):
    """The approved-profiles file is absent or malformed, or a profile is not on
    it."""


def default_path(env: Mapping[str, str]) -> Path:
    """`$XDG_CONFIG_HOME/asago-stpa/approved-profiles.toml`, or the same file under
    `$HOME/.config` when `XDG_CONFIG_HOME` is unset or empty."""
    config = env.get("XDG_CONFIG_HOME")
    if config:
        return Path(config) / APP_DIR / FILE_NAME
    home = env.get("HOME")
    if home:
        return Path(home) / ".config" / APP_DIR / FILE_NAME
    raise ApprovalError(
        "no place to look for the approved-profiles file: pass --approved-profiles "
        f"FILE, set {ENV_VAR}, XDG_CONFIG_HOME or HOME"
    )


def approved_profiles_path(option: Path | None, env: Mapping[str, str]) -> Path:
    """The first of the `--approved-profiles` option, a non-empty `env[ENV_VAR]`
    and the default path."""
    if option is not None:
        return option
    from_env = env.get(ENV_VAR)
    if from_env:
        return Path(from_env)
    return default_path(env)


def load_approvals(path: Path) -> Approvals:
    """The families and the two-step families the file at `path` lists, in file
    order."""
    data = _read(path)
    problem = _file_problem(data)
    if problem is not None:
        raise ApprovalError(_malformed(path, problem))
    return Approvals(
        families=tuple(data[KEY]), two_step=tuple(data.get(TWO_STEP_KEY, ()))
    )


def load_families(path: Path) -> tuple[str, ...]:
    """The families the file at `path` lists, in file order."""
    return load_approvals(path).families


def approved(name: str, families: Sequence[str]) -> bool:
    """Whether `name` equals a family or starts with the family and a dash."""
    return any(name == family or name.startswith(f"{family}-") for family in families)


def require_two_step(name: str, two_step: Sequence[str], source: str) -> None:
    """Raise `ApprovalError` unless `name` is covered by a two-step family.
    `source` says where the families came from."""
    if not approved(name, two_step):
        raise ApprovalError(
            f"profile {name} sets structured_mode reason_then_extract, which is "
            f"not approved: no '{TWO_STEP_KEY}' family of {source} covers it"
        )


def require_approved(name: str, families: Sequence[str], source: str) -> None:
    """Raise `ApprovalError` unless `name` is approved. `source` says where the
    families came from."""
    if not approved(name, families):
        raise ApprovalError(f"profile not approved: {name} (not listed in {source})")


def _malformed(path: Path, problem: str) -> str:
    return f"approved-profiles file {path} is malformed: {problem}"


def _read(path: Path) -> dict[str, object]:
    try:
        with path.open("rb") as handle:
            return tomllib.load(handle)
    except FileNotFoundError:
        raise ApprovalError(
            f"approved-profiles file not found: {path}; live runs need one "
            f"(pass --approved-profiles FILE, set {ENV_VAR}, or create {path})"
        ) from None
    except OSError as error:
        raise ApprovalError(
            f"approved-profiles file {path} cannot be read: {error.strerror}"
        ) from None
    except (tomllib.TOMLDecodeError, UnicodeDecodeError) as error:
        raise ApprovalError(_malformed(path, f"not valid TOML: {error}")) from None


def _file_problem(data: Mapping[str, object]) -> str | None:
    if KEY not in data:
        return f"missing key '{KEY}'"
    unknown = sorted(set(data) - {KEY, TWO_STEP_KEY})
    if unknown:
        return f"unknown key '{unknown[0]}'"
    problem = _families_problem(data[KEY], KEY)
    if problem is not None or TWO_STEP_KEY not in data:
        return problem
    return _two_step_problem(data[KEY], data[TWO_STEP_KEY])


def _two_step_problem(families: list[str], value: object) -> str | None:
    problem = _families_problem(value, TWO_STEP_KEY, allow_empty=True)
    if problem is not None:
        return problem
    entries = value if isinstance(value, list) else []
    stray = [entry for entry in entries if entry not in families]
    if stray:
        return f"'{TWO_STEP_KEY}' entry {stray[0]!r} is not in '{KEY}'"
    return None


def _families_problem(value: object, key: str, allow_empty: bool = False) -> str | None:
    if not isinstance(value, list):
        return f"'{key}' must be a list of strings"
    if not value and not allow_empty:
        return f"'{key}' is empty"
    for entry in value:
        problem = _entry_problem(entry)
        if problem is not None:
            return problem
    return _repeat_problem(value)


def _entry_problem(entry: object) -> str | None:
    if not isinstance(entry, str):
        return f"entry {entry!r} is not a string"
    if not entry:
        return "an entry is empty"
    if any(char.isspace() for char in entry):
        return f"entry {entry!r} holds whitespace"
    return None


def _repeat_problem(entries: Sequence[str]) -> str | None:
    seen: set[str] = set()
    for entry in entries:
        if entry in seen:
            return f"entry {entry!r} is repeated"
        seen.add(entry)
    return None
