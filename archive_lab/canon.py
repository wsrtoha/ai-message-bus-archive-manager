"""Canonical JSON serialization and digests shared by every output and bundle file."""
import hashlib
import json


def dumps(obj):
    """Return canonical JSON bytes: sorted keys, no spaces, ASCII only, no NaN, one trailing LF."""
    return (json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False)
            + "\n").encode("ascii")


def sha256(data):
    return hashlib.sha256(data).hexdigest()
