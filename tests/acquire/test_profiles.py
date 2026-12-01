"""Model profiles: the fields a file may hold and the request controls they build."""

import inspect
import logging
import math

import pytest
import yaml
from acquire_helpers import FAKE_KEY, URL, profile_entry, profiles_file, write_profiles
from pydantic import ValidationError

from asago_stpa.acquire.llm import (
    OPTIONAL_FIELDS,
    REQUIRED_FIELDS,
    ModelProfile,
    ProfileError,
    load_profile,
    request_kwargs,
)
from asago_stpa.acquire.replay import replay_key

SCHEMA = {"type": "object"}


def one(tmp_path, **fields):
    """Load the profile `x` whose fields are the made-up defaults and `fields`."""
    path = write_profiles(tmp_path / "p.yaml", {"x": profile_entry(**fields)})
    return load_profile(path, "x")


def test_three_profiles_load_and_build_their_controls(tmp_path):
    p = profiles_file(tmp_path)
    g = request_kwargs(load_profile(p, "fam-alpha-65k"), "s", "u", {}, "R")
    assert g["temperature"] == 0.2 and g["extra_body"]["top_k"] == 64
    z = request_kwargs(load_profile(p, "fam-beta"), "s", "u", {}, "R")
    assert z["reasoning_effort"] == "low" and z["temperature"] == 0.6
    o = request_kwargs(load_profile(p, "fam-gamma"), "s", "u", {}, "R")
    assert "temperature" not in o and "top_p" not in o
    assert o["reasoning_effort"] == "high"
    assert o["response_format"]["json_schema"]["strict"] is True


def test_unknown_and_invalid_fields_are_named_not_shown(tmp_path):
    p = tmp_path / "p.yaml"
    p.write_text(yaml.safe_dump({"x": profile_entry(temprature=1)}))
    with pytest.raises(ProfileError) as e:
        load_profile(p, "x")
    assert e.value.field == "temprature" and "SECRET" not in str(e.value)
    p.write_text(yaml.safe_dump({"x": profile_entry(strict_json_schema=True)}))
    with pytest.raises(ProfileError):
        load_profile(p, "x")


# The probes of the validation contract, on the contract's values.


def test_contract_probe_profiles_build_the_planned_controls(tmp_path):
    path = write_profiles(
        tmp_path / "profiles.yaml",
        {
            "fam-alpha-65k": profile_entry(
                context_window=65536,
                max_completion_tokens=8192,
                temperature=0.2,
                top_p=0.95,
                top_k=64,
                timeout=300,
            ),
            "fam-gamma": profile_entry(
                reasoning_effort="high",
                sampling_controls=False,
                json_schema_strict=True,
            ),
        },
    )
    alpha = request_kwargs(load_profile(path, "fam-alpha-65k"), "s", "u", {}, "R")
    assert alpha["temperature"] == 0.2
    assert alpha["extra_body"]["top_k"] == 64
    assert alpha["max_completion_tokens"] == 8192
    assert "max_tokens" not in alpha and "context_window" not in alpha
    gamma = request_kwargs(load_profile(path, "fam-gamma"), "s", "u", {}, "R")
    assert "temperature" not in gamma and "top_p" not in gamma
    assert gamma["reasoning_effort"] == "high"
    assert gamma["response_format"]["json_schema"]["strict"] is True
    assert "SECRET" not in repr(load_profile(path, "fam-alpha-65k"))


@pytest.mark.parametrize(
    ("fields", "field"),
    [
        ({"temprature": 1}, "temprature"),
        ({"top_p": 1.5}, "top_p"),
        ({"strict_json_schema": True}, "strict_json_schema"),
    ],
)
def test_contract_probe_errors_name_the_field(tmp_path, fields, field):
    path = write_profiles(tmp_path / "p.yaml", {"x": profile_entry(**fields)})
    with pytest.raises(ProfileError) as e:
        load_profile(path, "x")
    assert e.value.field == field
    assert "SECRET" not in str(e.value) and "1.5" not in str(e.value)


def test_contract_probe_missing_api_key_names_the_field(tmp_path):
    entry = profile_entry()
    del entry["api_key"]
    path = write_profiles(tmp_path / "p.yaml", {"x": entry})
    with pytest.raises(ProfileError) as e:
        load_profile(path, "x")
    assert e.value.field == "api_key"


# The field contract.


def test_the_field_lists_follow_the_contract():
    assert REQUIRED_FIELDS == ("base_url", "model", "api_key")
    assert OPTIONAL_FIELDS == (
        "context_window",
        "safety_margin",
        "max_completion_tokens",
        "temperature",
        "top_p",
        "top_k",
        "repetition_penalty",
        "seed",
        "headers",
        "enable_thinking",
        "use_guided_decoding",
        "timeout",
        "reasoning_effort",
        "service_tier",
        "service_tier_fallback",
        "sampling_controls",
        "strict_json_schema",
        "json_schema_strict",
        "stop",
        "stream",
        "structured_mode",
    )


def test_the_model_holds_exactly_the_listed_fields_and_a_name():
    fields = set(ModelProfile.model_fields)
    assert fields == {"name", *REQUIRED_FIELDS, *OPTIONAL_FIELDS}


def test_a_profile_with_only_the_required_fields_has_the_defaults(tmp_path):
    p = one(tmp_path)
    assert (p.name, p.base_url, p.model) == ("x", URL, "model-a")
    assert p.api_key.get_secret_value() == FAKE_KEY
    assert p.timeout == 600.0
    assert p.sampling_controls is True and p.json_schema_strict is True
    unset = set(OPTIONAL_FIELDS) - {
        "timeout",
        "sampling_controls",
        "json_schema_strict",
        "stream",
        "structured_mode",
    }
    assert all(getattr(p, field) is None for field in unset)
    assert p.stream is False
    assert p.structured_mode == "single"


def test_every_optional_field_loads(tmp_path):
    p = one(
        tmp_path,
        context_window=65536,
        safety_margin=512,
        max_completion_tokens=8192,
        temperature=0.2,
        top_p=0.9,
        top_k=40,
        repetition_penalty=1.1,
        seed=7,
        headers={"x-b": "2", "x-a": "1"},
        enable_thinking=False,
        use_guided_decoding=True,
        timeout=30,
        reasoning_effort="low",
        service_tier="flex",
        service_tier_fallback="auto",
        sampling_controls=False,
        strict_json_schema=False,
        json_schema_strict=False,
    )
    assert (p.context_window, p.safety_margin, p.max_completion_tokens) == (
        65536,
        512,
        8192,
    )
    assert (p.temperature, p.top_p, p.top_k) == (0.2, 0.9, 40)
    assert (p.repetition_penalty, p.seed) == (1.1, 7)
    assert [(n, v.get_secret_value()) for n, v in p.headers] == [
        ("x-a", "1"),
        ("x-b", "2"),
    ]
    assert p.enable_thinking is False and p.use_guided_decoding is True
    assert p.timeout == 30
    assert (p.reasoning_effort, p.service_tier, p.service_tier_fallback) == (
        "low",
        "flex",
        "auto",
    )
    assert p.sampling_controls is False and p.strict_json_schema is False
    assert p.json_schema_strict is False


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("context_window", 1),
        ("safety_margin", 0),
        ("max_completion_tokens", 1),
        ("temperature", 0),
        ("temperature", 0.0),
        ("temperature", 2),
        ("top_p", 0),
        ("top_p", 1),
        ("top_p", 1.0),
        ("top_k", 1),
        ("repetition_penalty", 0.5),
        ("repetition_penalty", 1),
        ("seed", 0),
        ("timeout", 0.5),
        ("timeout", 30),
    ],
)
def test_the_boundary_values_are_valid(tmp_path, field, value):
    assert getattr(one(tmp_path, **{field: value}), field) == value


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("context_window", 0),
        ("context_window", 1.5),
        ("context_window", True),
        ("context_window", "65536"),
        ("safety_margin", -1),
        ("max_completion_tokens", 0),
        ("max_completion_tokens", 2.0),
        ("temperature", -0.1),
        ("temperature", "hot"),
        ("temperature", True),
        ("temperature", math.nan),
        ("temperature", math.inf),
        ("top_p", 1.5),
        ("top_p", -0.1),
        ("top_p", True),
        ("top_k", 0),
        ("top_k", 2.5),
        ("repetition_penalty", 0),
        ("repetition_penalty", -1),
        ("seed", -1),
        ("seed", False),
        ("headers", ["a"]),
        ("headers", "a: b"),
        ("headers", {" ": "v"}),
        ("headers", {"a": 1}),
        ("enable_thinking", "yes"),
        ("enable_thinking", 1),
        ("use_guided_decoding", 1),
        ("timeout", 0),
        ("timeout", -5),
        ("timeout", "600"),
        ("reasoning_effort", " "),
        ("reasoning_effort", 3),
        ("service_tier", ""),
        ("service_tier_fallback", 3),
        ("sampling_controls", "no"),
        ("sampling_controls", 0),
        ("strict_json_schema", True),
        ("strict_json_schema", 0),
        ("json_schema_strict", "true"),
        ("stop", ""),
        ("stop", "\n\n\n"),
        ("stop", [""]),
        ("stop", ["a", ""]),
        ("stop", [1]),
        ("stop", ["a", None]),
        ("stop", ["a", "b", "c", "d", "e"]),
        ("stop", {"a": "b"}),
        ("base_url", " "),
        ("model", ""),
        ("model", 5),
        ("api_key", ""),
        ("api_key", " "),
        ("api_key", 5),
    ],
)
def test_an_invalid_value_names_the_field_and_hides_the_value(tmp_path, field, value):
    path = write_profiles(tmp_path / "p.yaml", {"x": profile_entry(**{field: value})})
    with pytest.raises(ProfileError) as e:
        load_profile(path, "x")
    assert e.value.field == field
    assert str(e.value) == f"profile 'x': {field} is invalid"


@pytest.mark.parametrize("field", REQUIRED_FIELDS)
def test_a_missing_required_field_is_named(tmp_path, field):
    entry = profile_entry()
    del entry[field]
    path = write_profiles(tmp_path / "p.yaml", {"x": entry})
    with pytest.raises(ProfileError) as e:
        load_profile(path, "x")
    assert e.value.field == field
    assert str(e.value) == f"profile 'x': {field} is missing"


@pytest.mark.parametrize("field", REQUIRED_FIELDS)
def test_a_null_required_field_counts_as_missing(tmp_path, field):
    path = write_profiles(tmp_path / "p.yaml", {"x": profile_entry(**{field: None})})
    with pytest.raises(ProfileError) as e:
        load_profile(path, "x")
    assert (e.value.field, str(e.value)) == (field, f"profile 'x': {field} is missing")


def test_null_optional_fields_count_as_absent(tmp_path):
    p = one(tmp_path, top_k=None, timeout=None, sampling_controls=None, headers=None)
    assert p.top_k is None and p.headers is None
    assert p.timeout == 600.0 and p.sampling_controls is True


def test_unknown_fields_are_all_named_and_the_first_is_the_field(tmp_path):
    path = write_profiles(
        tmp_path / "p.yaml", {"x": profile_entry(zeta=1, alpha=2, top_p=9)}
    )
    with pytest.raises(ProfileError) as e:
        load_profile(path, "x")
    assert e.value.field == "alpha"
    assert str(e.value) == "profile 'x' has unknown fields: alpha, zeta"


def test_one_unknown_field_message(tmp_path):
    path = write_profiles(tmp_path / "p.yaml", {"x": profile_entry(temprature=1)})
    with pytest.raises(ProfileError) as e:
        load_profile(path, "x")
    assert str(e.value) == "profile 'x' has unknown fields: temprature"


def test_the_profile_name_is_the_key_not_a_field(tmp_path):
    path = write_profiles(tmp_path / "p.yaml", {"x": profile_entry(name="y")})
    with pytest.raises(ProfileError) as e:
        load_profile(path, "x")
    assert e.value.field == "name"


def test_a_profile_error_is_a_value_error_with_a_field():
    error = ProfileError("m", field="top_p")
    assert isinstance(error, ValueError) and error.field == "top_p"
    assert ProfileError("m").field is None


# The file.


def test_a_missing_profiles_file_is_an_os_error(tmp_path):
    with pytest.raises(FileNotFoundError):
        load_profile(tmp_path / "absent.yaml", "x")


def test_an_unknown_profile_name_is_named_with_the_file(tmp_path):
    path = profiles_file(tmp_path)
    with pytest.raises(ProfileError) as e:
        load_profile(path, "fam-delta")
    assert e.value.field is None
    assert str(e.value) == f"profile 'fam-delta' not found in {path}"


@pytest.mark.parametrize("text", ["- a\n- b\n", "just text\n", ""])
def test_a_file_that_is_not_a_mapping_has_no_profile(tmp_path, text):
    path = tmp_path / "p.yaml"
    path.write_text(text)
    with pytest.raises(ProfileError, match="profile 'x' not found in"):
        load_profile(path, "x")


def test_a_profile_that_is_not_a_mapping_is_rejected(tmp_path):
    path = tmp_path / "p.yaml"
    path.write_text("x: [1, 2]\n")
    with pytest.raises(ProfileError) as e:
        load_profile(path, "x")
    assert e.value.field is None
    assert str(e.value) == f"profile 'x' in {path} is not a mapping"


def test_unparsable_yaml_is_reported_without_its_text(tmp_path):
    path = tmp_path / "p.yaml"
    path.write_text(f"x: {{api_key: {FAKE_KEY}\n")
    with pytest.raises(ProfileError) as e:
        load_profile(path, "x")
    assert e.value.field is None
    assert str(e.value) == f"profiles file {path} is not valid YAML"
    assert "SECRET" not in repr(e.value)


# Nothing about the key reaches a text form of the profile.


def test_the_key_is_hidden_in_every_text_form(tmp_path):
    p = one(tmp_path, headers={"x-token": "tok-" + "hidden"})
    for shown in (repr(p), str(p), p.model_dump_json(), repr(p.api_key)):
        assert "SECRET" not in shown and "hidden" not in shown
    assert p.api_key.get_secret_value() == FAKE_KEY


def test_the_repr_names_the_profile_and_its_model(tmp_path):
    assert repr(one(tmp_path)) == "ModelProfile(name='x', model='model-a')"


def test_a_log_of_the_profile_never_holds_the_key(tmp_path, caplog):
    p = one(tmp_path)
    with caplog.at_level(logging.DEBUG):
        logging.getLogger("probe").debug("profile %s %r", p, p)
    assert "SECRET" not in caplog.text and "ModelProfile" in caplog.text


def test_a_profile_is_frozen(tmp_path):
    p = one(tmp_path)
    with pytest.raises(ValidationError):
        p.model = "other"


def test_a_direct_construction_error_never_shows_the_input():
    with pytest.raises(ValidationError) as e:
        ModelProfile(
            name="n", base_url=URL, model="m", api_key=FAKE_KEY, top_p=FAKE_KEY
        )
    assert "SECRET" not in str(e.value)


def test_headers_given_as_pairs_are_kept_in_order():
    p = ModelProfile(
        name="n",
        base_url=URL,
        model="m",
        api_key=FAKE_KEY,
        headers=(("x-b", "2"), ("x-a", "1")),
    )
    assert [name for name, _ in p.headers] == ["x-b", "x-a"]


@pytest.mark.parametrize("headers", [["x-a", "1"], "x-a: 1", 5])
def test_headers_that_are_neither_a_mapping_nor_pairs_are_rejected(headers):
    with pytest.raises(ValidationError, match="headers must be a mapping"):
        ModelProfile(
            name="n", base_url=URL, model="m", api_key=FAKE_KEY, headers=headers
        )


def test_a_profile_needs_a_name():
    with pytest.raises(ValidationError):
        ModelProfile(base_url=URL, model="m", api_key=FAKE_KEY)
    with pytest.raises(ValidationError):
        ModelProfile(name=" ", base_url=URL, model="m", api_key=FAKE_KEY)


# The request controls.


def test_a_request_with_only_the_required_fields(tmp_path):
    p = one(tmp_path)
    kwargs = request_kwargs(p, "sys", "usr", SCHEMA, "Req")
    assert kwargs == {
        "model": "model-a",
        "messages": [
            {"role": "system", "content": "sys"},
            {"role": "user", "content": "usr"},
        ],
        "response_format": {
            "type": "json_schema",
            "json_schema": {"name": "Req", "strict": True, "schema": SCHEMA},
        },
        "timeout": 600.0,
    }


def test_every_control_is_sent(tmp_path):
    p = one(
        tmp_path,
        context_window=65536,
        safety_margin=512,
        max_completion_tokens=8192,
        temperature=0.2,
        top_p=0.9,
        top_k=40,
        repetition_penalty=1.1,
        seed=7,
        headers={"x-a": "1"},
        enable_thinking=False,
        use_guided_decoding=True,
        timeout=30,
        reasoning_effort="low",
        service_tier="flex",
        service_tier_fallback="auto",
        json_schema_strict=False,
    )
    kwargs = request_kwargs(p, "sys", "usr", SCHEMA, "Req")
    assert kwargs["max_completion_tokens"] == 8192
    assert kwargs["temperature"] == 0.2 and kwargs["top_p"] == 0.9
    assert kwargs["seed"] == 7
    assert kwargs["reasoning_effort"] == "low" and kwargs["service_tier"] == "flex"
    assert kwargs["timeout"] == 30
    assert kwargs["extra_body"] == {
        "top_k": 40,
        "repetition_penalty": 1.1,
        "chat_template_kwargs": {"enable_thinking": False},
    }
    assert kwargs["response_format"]["json_schema"]["strict"] is False
    sent = set(kwargs)
    assert sent == {
        "model",
        "messages",
        "response_format",
        "timeout",
        "max_completion_tokens",
        "temperature",
        "top_p",
        "seed",
        "reasoning_effort",
        "service_tier",
        "extra_body",
    }


def test_the_token_cap_key_is_max_completion_tokens(tmp_path):
    kwargs = request_kwargs(
        one(tmp_path, max_completion_tokens=8192, context_window=65536),
        "s",
        "u",
        SCHEMA,
        "R",
    )
    assert kwargs["max_completion_tokens"] == 8192
    assert "max_tokens" not in kwargs and "context_window" not in kwargs


def test_sampling_controls_off_omits_temperature_top_p_and_seed(tmp_path):
    p = one(
        tmp_path,
        sampling_controls=False,
        temperature=0.2,
        top_p=0.9,
        seed=7,
        top_k=40,
        reasoning_effort="high",
    )
    kwargs = request_kwargs(p, "s", "u", SCHEMA, "R")
    assert not {"temperature", "top_p", "seed"} & set(kwargs)
    assert kwargs["extra_body"] == {"top_k": 40}
    assert kwargs["reasoning_effort"] == "high"


def test_extra_body_is_left_out_when_nothing_goes_in_it(tmp_path):
    assert "extra_body" not in request_kwargs(
        one(tmp_path, temperature=0.2), "s", "u", SCHEMA, "R"
    )


def test_enable_thinking_true_is_sent(tmp_path):
    kwargs = request_kwargs(one(tmp_path, enable_thinking=True), "s", "u", SCHEMA, "R")
    assert kwargs["extra_body"] == {"chat_template_kwargs": {"enable_thinking": True}}


def test_a_zero_value_is_still_sent(tmp_path):
    kwargs = request_kwargs(
        one(tmp_path, temperature=0, top_p=0, seed=0), "s", "u", SCHEMA, "R"
    )
    assert (kwargs["temperature"], kwargs["top_p"], kwargs["seed"]) == (0, 0, 0)


def test_the_schema_and_its_name_are_passed_through(tmp_path):
    kwargs = request_kwargs(one(tmp_path), "s", "u", {"a": 1}, "Name1")
    assert kwargs["response_format"]["json_schema"]["name"] == "Name1"
    assert kwargs["response_format"]["json_schema"]["schema"] == {"a": 1}


# The stop sequences.


def test_a_profile_has_no_stop_by_default_and_sends_none(tmp_path):
    p = one(tmp_path)
    assert p.stop is None
    assert "stop" not in request_kwargs(p, "s", "u", SCHEMA, "R")


def test_stop_is_sent_as_a_list_in_order(tmp_path):
    p = one(tmp_path, stop=["\n\n\n", "END"])
    assert p.stop == ("\n\n\n", "END")
    kwargs = request_kwargs(p, "s", "u", SCHEMA, "R")
    assert kwargs["stop"] == ["\n\n\n", "END"]
    assert isinstance(kwargs["stop"], list)


def test_stop_changes_only_the_stop_key(tmp_path):
    plain = request_kwargs(one(tmp_path), "s", "u", SCHEMA, "R")
    stopped = request_kwargs(one(tmp_path, stop=["x"]), "s", "u", SCHEMA, "R")
    assert {k: v for k, v in stopped.items() if k != "stop"} == plain


def test_an_empty_stop_list_means_unset(tmp_path):
    p = one(tmp_path, stop=[])
    assert p.stop is None
    assert "stop" not in request_kwargs(p, "s", "u", SCHEMA, "R")


@pytest.mark.parametrize("count", [1, 4])
def test_one_to_four_stop_sequences_load(tmp_path, count):
    entries = [f"s{i}" for i in range(count)]
    assert one(tmp_path, stop=entries).stop == tuple(entries)


def test_five_stop_sequences_are_rejected_when_built_directly():
    with pytest.raises(ValidationError):
        ModelProfile(
            name="x",
            base_url=URL,
            model="model-a",
            api_key=FAKE_KEY,
            stop=("a", "b", "c", "d", "e"),
        )


def test_a_whitespace_only_stop_sequence_is_allowed(tmp_path):
    assert one(tmp_path, stop=["\n\n\n", " "]).stop == ("\n\n\n", " ")


def test_stop_is_an_allowed_optional_field():
    assert "stop" in OPTIONAL_FIELDS


def test_the_replay_key_takes_no_profile_so_stop_cannot_change_it(rendered):
    assert list(inspect.signature(replay_key).parameters) == ["request"]
    assert replay_key(rendered) == replay_key(rendered.model_copy())


def test_the_existing_profile_fixtures_still_load_without_stop(tmp_path):
    path = profiles_file(tmp_path)
    names = sorted(yaml.safe_load(path.read_text(encoding="utf-8")))
    assert len(names) == 3
    assert [load_profile(path, name).stop for name in names] == [None] * 3
