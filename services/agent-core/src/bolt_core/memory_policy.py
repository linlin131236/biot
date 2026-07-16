"""Mandatory validation before content may enter Bolt long-term memory."""

from __future__ import annotations

import base64
import binascii
import re
import unicodedata
from urllib.parse import unquote_plus

class MemoryPolicyError(ValueError):
    """A memory candidate violates a persistence boundary."""


_MAX_MEMORY_CONTENT_BYTES = 16_384
_ASSIGNMENT = re.compile(
    r"(?:^|[?&;,\s{[(])['\"]?(?P<key>[^?&;,:={}\[\]()'\"]{1,64}?)['\"]?\s*[:=]"
)
_SENSITIVE_KEY_PARTS = (
    "apikey",
    "authorization",
    "credential",
    "password",
    "privatekey",
    "secret",
)
_SENSITIVE_EXACT_KEYS = {
    "email",
    "mail",
    "phone",
    "tel",
    "mobile",
    "passwd",
    "pwd",
    "cookie",
    "cookies",
    "headers",
    "token",
    "accesstoken",
    "authtoken",
    "bearertoken",
    "idtoken",
    "refreshtoken",
    "runtimetoken",
    "sessiontoken",
}
_TOKEN_USAGE_KEYS = {
    "tokencount",
    "tokenbudget",
    "maxtokens",
    "inputtokens",
    "outputtokens",
    "totaltokens",
    "prompttokens",
    "completiontokens",
    "cachedinputtokens",
    "reasoningtokens",
}
_CREDENTIAL_PREFIX = re.compile(
    r"(?:^|[^a-z0-9])(?:sk-[a-z0-9_-]{6,512}|"
    r"(?:gh[pousr]_|github_pat_|aiza|xox[baprs]-|akia)[a-z0-9_-]{6,512})",
    re.IGNORECASE,
)
_AUTH_CREDENTIAL = re.compile(r"(?:basic|bearer)\s+\S{20,512}", re.IGNORECASE)
_BASIC_CREDENTIAL = re.compile(
    r"(?<![a-z0-9])basic\s+(?P<value>[a-z0-9+/]{4,512}={0,2})(?![a-z0-9+/=])",
    re.IGNORECASE,
)
_PRIVATE_KEY_MARKER = re.compile(
    r"-----begin [a-z0-9 -]{0,32}private key-----", re.IGNORECASE
)
_TOKEN_CHARACTER = frozenset(
    "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_-"
)


def validate_memory_content(value: object) -> str:
    if not isinstance(value, str):
        raise MemoryPolicyError("sensitive memory content is forbidden")
    try:
        size = len(value.encode("utf-8"))
    except UnicodeEncodeError as error:
        raise MemoryPolicyError("sensitive memory content is forbidden") from error
    if size > _MAX_MEMORY_CONTENT_BYTES or _has_forbidden_control(value):
        raise MemoryPolicyError("sensitive memory content is forbidden")

    current = value
    for _ in range(5):
        _validate_decoded_content(current)
        _validate_decoded_content(current.replace("+", " "))
        if re.search(r"%[0-9a-fA-F]{2}", current) is None:
            return value
        try:
            decoded = unquote_plus(current, errors="strict")
        except (UnicodeDecodeError, UnicodeError) as error:
            raise MemoryPolicyError("sensitive memory content is forbidden") from error
        if decoded == current:
            return value
        current = decoded
    raise MemoryPolicyError("sensitive memory content is forbidden")


def _validate_decoded_content(content: str) -> None:
    content = unicodedata.normalize("NFKC", content)
    if (
        _has_forbidden_control(content)
        or _has_sensitive_assignment(content)
        or _contains_secret(content)
    ):
        raise MemoryPolicyError("sensitive memory content is forbidden")


def _has_sensitive_assignment(content: str) -> bool:
    for match in _ASSIGNMENT.finditer(content):
        key = "".join(
            character
            for character in match.group("key").casefold()
            if character.isalnum()
        )
        if key in _TOKEN_USAGE_KEYS:
            continue
        if (
            key in _SENSITIVE_EXACT_KEYS
            or key.endswith("token")
            or any(part in key for part in _SENSITIVE_KEY_PARTS)
        ):
            return True
    return False


def _has_forbidden_control(content: str) -> bool:
    return any(
        unicodedata.category(character) in {"Cc", "Cf"}
        and character not in "\t\r\n"
        for character in content
    )


def _contains_secret(content: str) -> bool:
    lowered = content.casefold()
    if (
        _PRIVATE_KEY_MARKER.search(lowered) is not None
        or _CREDENTIAL_PREFIX.search(content) is not None
        or _AUTH_CREDENTIAL.search(content) is not None
        or _contains_basic_credential(content)
    ):
        return True
    return _contains_jwt(content)


def _contains_basic_credential(content: str) -> bool:
    for match in _BASIC_CREDENTIAL.finditer(content):
        try:
            decoded = base64.b64decode(match.group("value"), validate=True)
        except (binascii.Error, ValueError):
            continue
        if b":" in decoded and all(decoded.split(b":", 1)):
            return True
    return False


def _contains_jwt(content: str) -> bool:
    cursor = 0
    while True:
        start = content.find("eyJ", cursor)
        if start < 0:
            return False
        first_end = _token_segment_end(content, start + 3)
        if first_end - (start + 3) < 8 or _character_at(content, first_end) != ".":
            cursor = max(start + 3, first_end + 1)
            continue
        second_start = first_end + 1
        second_end = _token_segment_end(content, second_start)
        if second_end - second_start < 8 or _character_at(content, second_end) != ".":
            cursor = max(start + 3, second_end + 1)
            continue
        _token_segment_end(content, second_end + 1)
        return True


def _token_segment_end(content: str, start: int) -> int:
    cursor = start
    while cursor < len(content) and content[cursor] in _TOKEN_CHARACTER:
        cursor += 1
    return cursor


def _character_at(content: str, index: int) -> str | None:
    return content[index] if index < len(content) else None
