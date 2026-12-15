"""Strict JSON decoding for message files: a lexical preflight, then the standard decoder with hooks.

The preflight runs before the decoder. It bounds nesting depth, rejects unescaped control characters
inside strings, rejects number tokens that are floats or longer than ten digits, and never converts
a number. The decoder then rejects duplicate keys at every depth, NaN and Infinity, and trailing data.
"""
import json

MAX_DEPTH = 8
MAX_INT_DIGITS = 10
_NUM_START = frozenset("-0123456789")
_NUM_CHARS = frozenset("0123456789+-.eE")


class Fault(Exception):
    """kind is "SCHEMA" or "LIMIT"; callers map it to their own error code."""

    def __init__(self, kind):
        super().__init__(kind)
        self.kind = kind


def _preflight(text):
    depth = 0
    i, n = 0, len(text)
    in_string = False
    while i < n:
        ch = text[i]
        if in_string:
            if ch == "\\":
                i += 2
                continue
            if ch == '"':
                in_string = False
            elif ch < " ":
                raise Fault("SCHEMA")
            i += 1
            continue
        if ch == '"':
            in_string = True
        elif ch == "[" or ch == "{":
            depth += 1
            if depth > MAX_DEPTH:
                raise Fault("LIMIT")
        elif ch == "]" or ch == "}":
            depth -= 1
        elif ch in _NUM_START:
            j = i
            while j < n and text[j] in _NUM_CHARS:
                j += 1
            token = text[i:j]
            if any(c in token for c in ".eE+"):
                raise Fault("SCHEMA")
            if sum(c.isdigit() for c in token) > MAX_INT_DIGITS:
                raise Fault("SCHEMA")
            i = j
            continue
        i += 1


def _pairs(pairs):
    obj = {}
    for key, value in pairs:
        if key in obj:
            raise Fault("SCHEMA")
        obj[key] = value
    return obj


def _no_float(_token):
    raise Fault("SCHEMA")


def _no_constant(_token):
    raise Fault("SCHEMA")


def _int(token):
    if sum(c.isdigit() for c in token) > MAX_INT_DIGITS:
        raise Fault("SCHEMA")
    return int(token)


def decode(raw):
    """Decode one JSON object from raw bytes or raise Fault."""
    try:
        text = raw.decode("utf-8", errors="strict")
    except UnicodeDecodeError:
        raise Fault("SCHEMA") from None
    if text.startswith("﻿"):
        raise Fault("SCHEMA")
    _preflight(text)
    try:
        value = json.loads(text, object_pairs_hook=_pairs, parse_float=_no_float,
                           parse_constant=_no_constant, parse_int=_int)
    except (ValueError, RecursionError):
        raise Fault("SCHEMA") from None
    if not isinstance(value, dict):
        raise Fault("SCHEMA")
    return value
