"""Message schema of the lab's own fictional format (schema_version "1.0")."""
import re
from collections import namedtuple

from .strictjson import Fault

MID = re.compile(r"M[0-9]{6}")
TID = re.compile(r"T[0-9]{6}")
HEX64 = re.compile(r"[0-9a-f]{64}")
PARTICIPANTS = frozenset(("north", "south", "east", "west"))
TYPES = frozenset(("REQUEST", "RESPONSE", "ACK", "CLOSE", "REOPEN", "NOTE"))
STATUS = {"REQUEST": (None,), "NOTE": (None,), "REOPEN": (None,), "CLOSE": (None,),
          "RESPONSE": ("COMPLETED", "HOLD", "ERROR"), "ACK": ("RECEIVED", "REJECTED")}
REF_FIELDS = ("evidence", "recovery", "continuation", "dependencies")
KEYS = frozenset(("schema_version", "message_id", "thread_id", "sequence", "sender", "recipient", "type",
                  "in_reply_to", "status", "references", "text"))
MAX_SEQUENCE = 2147483647
MAX_REFS = 32
MAX_TEXT_BYTES = 4096

Message = namedtuple("Message", "id thread seq type sender recipient re status refs text")


def is_mid(value):
    return type(value) is str and MID.fullmatch(value) is not None


def is_tid(value):
    return type(value) is str and TID.fullmatch(value) is not None


def _check_strings(value, allow_text_controls):
    """I-4: no decoded control characters in any key or string, except LF and TAB inside text.
    Surrogate code points are rejected everywhere."""
    if type(value) is str:
        for ch in value:
            o = ord(ch)
            if 0xD800 <= o <= 0xDFFF:
                raise Fault("SCHEMA")
            if o < 0x20 and not (allow_text_controls and ch in "\n\t"):
                raise Fault("SCHEMA")
    elif type(value) is dict:
        for key, item in value.items():
            _check_strings(key, False)
            _check_strings(item, False)
    elif type(value) is list:
        for item in value:
            _check_strings(item, False)


def validate(obj):
    """Return a Message or raise Fault("SCHEMA") or Fault("LIMIT")."""
    if type(obj) is not dict or set(obj) != KEYS:
        raise Fault("SCHEMA")
    for key, value in obj.items():
        _check_strings(key, False)
        _check_strings(value, key == "text")
    if type(obj["schema_version"]) is not str or obj["schema_version"] != "1.0":
        raise Fault("SCHEMA")
    if not is_mid(obj["message_id"]) or not is_tid(obj["thread_id"]):
        raise Fault("SCHEMA")
    seq = obj["sequence"]
    if type(seq) is not int or not 1 <= seq <= MAX_SEQUENCE:
        raise Fault("SCHEMA")
    for field in ("sender", "recipient"):                  # type first: a list or dict is not hashable
        if type(obj[field]) is not str or obj[field] not in PARTICIPANTS:
            raise Fault("SCHEMA")
    typ = obj["type"]
    if type(typ) is not str or typ not in TYPES:
        raise Fault("SCHEMA")
    if obj["in_reply_to"] is not None and not is_mid(obj["in_reply_to"]):
        raise Fault("SCHEMA")
    status = obj["status"]
    if status is not None and type(status) is not str:
        raise Fault("SCHEMA")
    if status not in STATUS[typ]:                          # a tuple lookup by equality, safe after the type check
        raise Fault("SCHEMA")
    refs = obj["references"]
    if type(refs) is not dict or set(refs) != set(REF_FIELDS):
        raise Fault("SCHEMA")
    for field in REF_FIELDS:
        items = refs[field]
        if type(items) is not list or not all(is_mid(x) for x in items):
            raise Fault("SCHEMA")
        if len(items) > MAX_REFS:
            raise Fault("LIMIT")
        if len(set(items)) != len(items):
            raise Fault("SCHEMA")
    text = obj["text"]
    if type(text) is not str:
        raise Fault("SCHEMA")
    if len(text.encode("utf-8")) > MAX_TEXT_BYTES:
        raise Fault("LIMIT")
    return Message(obj["message_id"], obj["thread_id"], seq, typ, obj["sender"], obj["recipient"],
                   obj["in_reply_to"], status, {f: tuple(refs[f]) for f in REF_FIELDS}, text)


def edges(msg):
    """Yield (field, target id) for every reference occurrence, in_reply_to included as "in_reply_to"."""
    if msg.re is not None:
        yield "in_reply_to", msg.re
    for field in REF_FIELDS:
        for target in msg.refs[field]:
            yield field, target


def check_graph(messages):
    """Global consistency of a complete snapshot: unique sequences, every reference resolves to exactly one
    earlier message. Return True when consistent."""
    seqs = set()
    for m in messages.values():
        if m.seq in seqs:
            return False
        seqs.add(m.seq)
    for m in messages.values():
        for _field, target in edges(m):
            t = messages.get(target)
            if t is None or target == m.id or t.seq >= m.seq:
                return False
    return True
