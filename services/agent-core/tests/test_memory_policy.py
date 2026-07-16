from __future__ import annotations

from urllib.parse import quote
from time import perf_counter

import pytest


def test_memory_content_accepts_safe_stable_fact():
    from bolt_core.memory_policy import validate_memory_content

    content = "项目使用 SQLite 作为持久化真相源"

    assert validate_memory_content(content) == content


@pytest.mark.parametrize("content", ["token_budget=8000", "token_count=12"])
def test_memory_content_accepts_safe_token_usage_metrics(content):
    from bolt_core.memory_policy import validate_memory_content

    assert validate_memory_content(content) == content


def test_memory_content_validates_maximum_safe_input_with_bounded_latency():
    from bolt_core.memory_policy import validate_memory_content

    content = "A" * 16_384
    started = perf_counter()

    assert validate_memory_content(content) == content
    assert perf_counter() - started < 0.25


@pytest.mark.parametrize("prefix_length", [0, 600, 768, 1_000])
def test_memory_content_rejects_long_jwt_across_any_window(prefix_length):
    from bolt_core.memory_policy import MemoryPolicyError, validate_memory_content

    token = "eyJ" + "A" * 700 + "." + "B" * 700 + "." + "C" * 100

    with pytest.raises(MemoryPolicyError, match="sensitive memory content"):
        validate_memory_content("X" * prefix_length + token)


@pytest.mark.parametrize(
    "content",
    [
        "api_key=sk-" + "A" * 24,
        "https://example.invalid/?token=" + "B" * 32,
        quote("https://example.invalid/?apiKey=" + "C" * 32),
        quote(quote("https://example.invalid/?x-api-key=" + "D" * 32)),
        "https://example.invalid/?api%20key=" + "E" * 32,
        "https://example.invalid/?api%2Bkey=" + "F" * 32,
        "https://example.invalid/?ａｐｉ＿ｋｅｙ=" + "G" * 32,
        "password=correct-horse-battery-staple",
        "-----BEGIN PRIVATE KEY-----\nCANARY\n-----END PRIVATE KEY-----",
    ],
)
def test_memory_content_rejects_secret_variants(content):
    from bolt_core.memory_policy import MemoryPolicyError, validate_memory_content

    with pytest.raises(MemoryPolicyError, match="sensitive memory content"):
        validate_memory_content(content)


@pytest.mark.parametrize(
    "content",
    [
        "https://example.invalid/?api%5Fkey=%FF",
        "stable fact\x1fwith control",
        "A" * 16_385,
    ],
)
def test_memory_content_fails_closed_with_one_policy_error(content):
    from bolt_core.memory_policy import MemoryPolicyError, validate_memory_content

    with pytest.raises(MemoryPolicyError, match="sensitive memory content"):
        validate_memory_content(content)


@pytest.mark.parametrize(
    "content",
    [
        "eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0NTY3ODkwIn0.signature123456",
        '{"safe":1,"password":"SECRET_CANARY_123456"}',
        "safe=1,password=SECRET_CANARY_123456",
        "-----BEGIN EC PRIVATE KEY-----\nSECRET_CANARY_123456",
        "-----BEGIN OPENSSH PRIVATE KEY-----\nSECRET_CANARY_123456",
        "sk-\u200bSECRET_CANARY_123456",
        "safe\u0085SECRET_CANARY_123456",
        "Basic dXNlcjpwYXNz",
        "Basic dXNlcjpwYXNz,",
        "(Basic dXNlcjpwYXNz)",
    ],
    ids=[
        "common-jwt",
        "json-second-password",
        "comma-password",
        "ec-private-key",
        "openssh-private-key",
        "zero-width-prefix",
        "c1-control",
        "short-basic-credential",
        "short-basic-comma",
        "short-basic-parenthesis",
    ],
)
def test_memory_content_rejects_reviewer_secret_bypasses(content):
    from bolt_core.memory_policy import MemoryPolicyError, validate_memory_content

    with pytest.raises(MemoryPolicyError, match="sensitive memory content"):
        validate_memory_content(content)


@pytest.mark.parametrize(
    "content",
    [
        "Basic configuration guide",
        "Basic+configuration+guide",
        "tokenizer=cl100k_base",
        "header=Project Overview",
        "-----BEGIN CERTIFICATE----- public trust anchor",
    ],
    ids=["basic-prose", "basic-plus-prose", "tokenizer", "header", "certificate"],
)
def test_memory_content_allows_reviewer_safe_prose(content):
    from bolt_core.memory_policy import validate_memory_content

    assert validate_memory_content(content) == content
