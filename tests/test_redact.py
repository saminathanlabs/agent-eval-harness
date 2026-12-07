"""Secret redaction. Fake keys are assembled at runtime so no key-shaped literal is in git."""

from __future__ import annotations

from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st

from agent_eval_harness.redact import MASK, redact, redact_text


def _anthropic() -> str:
    return "sk-" + "ant-" + "api03-" + "Ab1_" * 8


def _openai() -> str:
    return "sk-" + "proj-" + "Z9" * 12


def _openai_legacy() -> str:
    return "sk-" + "q" * 24


def _github() -> str:
    return "gh" + "p_" + "A1" * 12


def _github_pat() -> str:
    return "github" + "_pat_" + "B2_" * 8


def _aws() -> str:
    return "AK" + "IA" + "Q7" * 8


def _google() -> str:
    return "AI" + "za" + "c3-" * 11


def _slack() -> str:
    return "xo" + "xb-" + "1234-5678-" + "abcd" * 3


KEYS = {
    "anthropic": _anthropic,
    "openai": _openai,
    "openai_legacy": _openai_legacy,
    "github": _github,
    "github_pat": _github_pat,
    "aws": _aws,
    "google": _google,
    "slack": _slack,
}


@pytest.mark.parametrize("kind", sorted(KEYS))
def test_key_shapes_are_masked(kind: str) -> None:
    key = KEYS[kind]()
    text = f"error from upstream: key={key} rejected"
    out = redact_text(text)
    assert key not in out and MASK in out
    assert out.startswith("error from upstream: key=")
    assert redact_text(key) == MASK


def test_bearer_tokens() -> None:
    token = "eyJ" + "x" * 30
    out = redact_text(f"Authorization: Bearer {token}")
    assert token not in out and MASK in out
    assert redact_text(f"bearer {token}") == MASK


@pytest.mark.parametrize(
    ("template", "name"),
    [
        ("x-api-key: {v}", "x-api-key"),
        ("X-Api-Key={v}", "X-Api-Key"),
        ('"api_key": "{v}"', '"api_key": "'),
        ("apikey={v}", "apikey="),
        ("api-key = {v}", "api-key = "),
        ('{{"authorization": "{v}"}}', '{"authorization": "'),
    ],
)
def test_key_value_headers_keep_the_name(template: str, name: str) -> None:
    value = "v" * 6 + "1234567"
    out = redact_text(template.format(v=value))
    assert value not in out and MASK in out
    assert out.startswith(name)


def test_short_or_ordinary_text_is_kept() -> None:
    for text in (
        "sk-short",
        "api_key: abc",
        "the task asks for 129.99 USD",
        "Bearer token",
        "sky-high prices",
        "ask-ant-colony",
    ):
        assert redact_text(text) == text


def test_redact_walks_nested_structures() -> None:
    key = _anthropic()
    data: Any = {
        "events": [{"text": f"leaked {key}"}, ("tuple", key)],
        key: 1,
        "n": 3,
        "none": None,
        "ok": True,
        "f": 1.5,
    }
    out = redact(data)
    assert out["events"][0]["text"] == f"leaked {MASK}"
    assert out["events"][1] == ["tuple", MASK]
    assert MASK in out and key not in out
    assert out["n"] == 3 and out["none"] is None and out["ok"] is True and out["f"] == 1.5
    assert data["events"][0]["text"] == f"leaked {key}"  # input untouched


def test_redaction_is_idempotent() -> None:
    text = f"x-api-key: {_anthropic()} and Bearer {'t' * 20}"
    once = redact_text(text)
    assert redact_text(once) == once


@given(st.text(max_size=60))
def test_redact_text_never_grows_secrets(text: str) -> None:
    key = _anthropic()
    out = redact_text(text + " " + key + " " + text)
    assert key not in out
