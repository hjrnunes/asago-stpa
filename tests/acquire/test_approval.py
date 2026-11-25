"""The approved-profiles file: its lookup order, its shape and family matching."""

import os
import tomllib
from pathlib import Path

import pytest
from acquire_helpers import FAKE_KEY, URL

from asago_stpa.acquire.approval import (
    ENV_VAR,
    ApprovalError,
    approved,
    approved_profiles_path,
    default_path,
    load_families,
    require_approved,
)
from asago_stpa.acquire.llm import LlmAcquirer, ModelProfile

FILE_NAME = "approved-profiles.toml"


def write(tmp_path, text):
    p = tmp_path / FILE_NAME
    p.write_text(text)
    return p


def test_family_matching(tmp_path):
    fams = load_families(write(tmp_path, 'families = ["fam-alpha", "fam-beta"]\n'))
    assert fams == ("fam-alpha", "fam-beta")
    assert (
        approved("fam-alpha", fams)
        and approved("fam-alpha-65k", fams)
        and approved("fam-beta-x", fams)
    )
    assert (
        not approved("fam-alphax", fams)
        and not approved("fam-gamma", fams)
        and not approved("fam", fams)
    )


def test_missing_file_fails_closed(tmp_path):
    with pytest.raises(ApprovalError, match="approved-profiles file not found") as e:
        load_families(tmp_path / "absent.toml")
    assert "--approved-profiles" in str(e.value) and ENV_VAR in str(e.value)


@pytest.mark.parametrize(
    "text",
    [
        "families = []\n",
        'families = "fam-alpha"\n',
        'families = ["fam alpha"]\n',
        'families = ["fam-alpha", "fam-alpha"]\n',
        'families = [""]\n',
        'families = ["fam-alpha"]\nextra = 1\n',
        "families = [",
        "other = 1\n",
    ],
)
def test_malformed_file_is_rejected(tmp_path, text):
    with pytest.raises(ApprovalError, match="approved-profiles.toml"):
        load_families(write(tmp_path, text))


def test_path_lookup_order(tmp_path):
    opt, env_file = tmp_path / "opt.toml", tmp_path / "env.toml"
    env = {
        ENV_VAR: str(env_file),
        "XDG_CONFIG_HOME": str(tmp_path / "xdg"),
        "HOME": str(tmp_path / "home"),
    }
    assert approved_profiles_path(opt, env) == opt
    assert approved_profiles_path(None, env) == env_file
    assert (
        approved_profiles_path(None, {"XDG_CONFIG_HOME": str(tmp_path / "xdg")})
        == tmp_path / "xdg" / "asago-stpa" / "approved-profiles.toml"
    )
    assert (
        approved_profiles_path(
            None, {"XDG_CONFIG_HOME": "", "HOME": str(tmp_path / "home")}
        )
        == tmp_path / "home" / ".config" / "asago-stpa" / "approved-profiles.toml"
    )


def test_llm_acquirer_rejects_an_unlisted_profile():
    prof = ModelProfile(
        name="fam-gamma", base_url=URL, model="model-c", api_key=FAKE_KEY
    )
    with pytest.raises(ApprovalError, match="profile not approved: fam-gamma") as e:
        LlmAcquirer(prof, families=("fam-alpha",))
    assert "SECRET" not in str(e.value)


# Family matching.


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        ("fam-alpha", True),
        ("fam-alpha-", True),
        ("fam-alpha-65k", True),
        ("fam-beta-x-y", True),
        ("fam-alphax", False),
        ("fam-alph", False),
        ("fam", False),
        ("xfam-alpha", False),
        ("fam_alpha", False),
        ("fam-gamma", False),
        ("FAM-ALPHA", False),
    ],
)
def test_approved_matches_a_family_exactly_or_with_a_dash(name, expected):
    assert approved(name, ["fam-alpha", "fam-beta"]) is expected


def test_nothing_is_approved_without_families():
    assert approved("fam-alpha", ()) is False


def test_require_approved_accepts_a_listed_name():
    assert require_approved("fam-alpha-65k", ("fam-alpha",), "a.toml") is None


def test_require_approved_names_the_profile_and_the_source():
    with pytest.raises(ApprovalError) as e:
        require_approved("fam-gamma", ("fam-alpha",), "a.toml")
    assert str(e.value) == "profile not approved: fam-gamma (not listed in a.toml)"


def test_approval_error_is_a_value_error():
    assert issubclass(ApprovalError, ValueError)


# The file.


def test_a_file_of_one_family_loads(tmp_path):
    assert load_families(write(tmp_path, 'families = ["fam-alpha"]\n')) == (
        "fam-alpha",
    )


def test_families_keep_the_file_order(tmp_path):
    text = 'families = ["fam-beta", "fam-alpha", "fam-gamma"]\n'
    assert load_families(write(tmp_path, text)) == (
        "fam-beta",
        "fam-alpha",
        "fam-gamma",
    )


def test_a_comment_and_blank_lines_are_allowed(tmp_path):
    text = '# owner-approved families\n\nfamilies = [\n  "fam-alpha", # one\n]\n'
    assert load_families(write(tmp_path, text)) == ("fam-alpha",)


def test_missing_file_message_is_exact(tmp_path):
    path = tmp_path / "absent.toml"
    with pytest.raises(ApprovalError) as e:
        load_families(path)
    assert str(e.value) == (
        f"approved-profiles file not found: {path}; live runs need one "
        f"(pass --approved-profiles FILE, set {ENV_VAR}, or create {path})"
    )


MALFORMED = [
    ("families = []\n", "'families' is empty"),
    ('families = "fam-alpha"\n', "'families' must be a list of strings"),
    ("families = {a = 1}\n", "'families' must be a list of strings"),
    ('families = ["fam alpha"]\n', "entry 'fam alpha' holds whitespace"),
    ('families = ["fam-alpha", "\\t"]\n', "entry '\\t' holds whitespace"),
    ('families = ["fam-alpha", "fam-alpha"]\n', "entry 'fam-alpha' is repeated"),
    (
        'families = ["fam-alpha", "fam-beta", "fam-beta"]\n',
        "entry 'fam-beta' is repeated",
    ),
    ('families = [""]\n', "an entry is empty"),
    ("families = [1]\n", "entry 1 is not a string"),
    ("families = [true]\n", "entry True is not a string"),
    ('families = ["fam-alpha"]\nextra = 1\n', "unknown key 'extra'"),
    ("other = 1\n", "missing key 'families'"),
    ("", "missing key 'families'"),
    ('families = ["fam alpha", "fam alpha"]\n', "entry 'fam alpha' holds whitespace"),
    ('families = [1, "fam alpha"]\n', "entry 1 is not a string"),
]


@pytest.mark.parametrize(("text", "problem"), MALFORMED)
def test_malformed_file_names_its_problem(tmp_path, text, problem):
    path = write(tmp_path, text)
    with pytest.raises(ApprovalError) as e:
        load_families(path)
    assert str(e.value) == f"approved-profiles file {path} is malformed: {problem}"


def test_unparsable_toml_names_the_parser_message(tmp_path):
    path = write(tmp_path, "families = [")
    with pytest.raises(tomllib.TOMLDecodeError) as parser:
        tomllib.loads("families = [")
    with pytest.raises(ApprovalError) as e:
        load_families(path)
    assert str(e.value) == (
        f"approved-profiles file {path} is malformed: not valid TOML: {parser.value}"
    )


def test_a_file_that_is_not_utf8_is_malformed(tmp_path):
    path = tmp_path / FILE_NAME
    path.write_bytes(b'families = ["fam-\xff"]\n')
    with pytest.raises(ApprovalError, match="not valid TOML") as e:
        load_families(path)
    assert str(path) in str(e.value)


def test_an_unreadable_path_names_the_file(tmp_path):
    with pytest.raises(ApprovalError) as e:
        load_families(tmp_path)
    assert str(e.value) == (
        f"approved-profiles file {tmp_path} cannot be read: Is a directory"
    )


# Where the file is looked for.


def test_default_path_prefers_the_xdg_directory(tmp_path):
    env = {"XDG_CONFIG_HOME": str(tmp_path / "xdg"), "HOME": str(tmp_path / "home")}
    assert default_path(env) == tmp_path / "xdg" / "asago-stpa" / FILE_NAME


def test_default_path_uses_home_when_xdg_is_unset(tmp_path):
    env = {"HOME": str(tmp_path / "home")}
    assert default_path(env) == tmp_path / "home" / ".config" / "asago-stpa" / FILE_NAME


def test_an_empty_env_var_is_ignored(tmp_path):
    env = {ENV_VAR: "", "XDG_CONFIG_HOME": str(tmp_path / "xdg")}
    assert approved_profiles_path(None, env) == (
        tmp_path / "xdg" / "asago-stpa" / FILE_NAME
    )


def test_the_option_wins_over_the_environment(tmp_path):
    env = {ENV_VAR: str(tmp_path / "env.toml")}
    assert approved_profiles_path(Path("opt.toml"), env) == Path("opt.toml")


def test_the_env_var_is_used_as_given():
    assert approved_profiles_path(None, {ENV_VAR: "rel.toml"}) == Path("rel.toml")


@pytest.mark.parametrize("env", [{}, {"HOME": ""}, {"XDG_CONFIG_HOME": ""}])
def test_no_location_to_look_in_fails_closed(env):
    with pytest.raises(ApprovalError) as e:
        approved_profiles_path(None, env)
    assert str(e.value) == (
        "no place to look for the approved-profiles file: pass --approved-profiles "
        f"FILE, set {ENV_VAR}, XDG_CONFIG_HOME or HOME"
    )


def test_the_gitignore_lists_the_approved_profiles_file():
    path = Path(__file__).parents[2] / ".gitignore"
    if not path.exists():
        pytest.skip("the mutation gate runs the tests from a copy without it")
    assert FILE_NAME in path.read_text().splitlines()


def test_env_var_name_is_fixed():
    assert ENV_VAR == "ASAGO_STPA_APPROVED_PROFILES"


# The test environment never reads the developer's own file.


def test_config_is_isolated_for_every_test(tmp_path):
    assert os.environ["XDG_CONFIG_HOME"] == str(tmp_path / "xdg")
    assert os.environ["HOME"] == str(tmp_path / "home")
    assert ENV_VAR not in os.environ
    default = default_path(os.environ)
    assert default.is_relative_to(tmp_path)
    assert not default.exists()
