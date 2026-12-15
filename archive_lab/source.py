"""Load and validate a caller-supplied source snapshot (specification section 2, interpretation I-3)."""
import os
import re

from . import canon, fsops
from .errors import LabError
from .schema import check_graph, validate
from .strictjson import Fault, decode

MAX_MESSAGES = 2048
MAX_MESSAGE_BYTES = 64 * 1024
MAX_TOTAL_BYTES = 64 * 1024 * 1024
NAME = re.compile(r"M[0-9]{6}\.json")


class Snapshot:
    def __init__(self, fd, path, raw, messages):
        self.fd = fd
        self.path = path
        self.raw = raw                  # name -> original bytes
        self.messages = messages        # id -> Message

    def fingerprint(self):
        listing = [{"name": n, "sha256": canon.sha256(b), "size": len(b)} for n, b in sorted(self.raw.items())]
        return canon.sha256(canon.dumps(listing))


def load(fd, path):
    names = fsops.list_bounded(fd, MAX_MESSAGES)              # I-3: bound before any content is read
    names.sort()
    raw, messages, total = {}, {}, 0
    for name in names:
        if NAME.fullmatch(name) is None:
            raise LabError("INPUT_PATH")
        try:
            got = fsops.read_regular(fd, name, MAX_MESSAGE_BYTES, "INPUT_LIMIT")
        except FileNotFoundError:
            raise LabError("SNAPSHOT_CHANGED") from None
        if got is None:
            raise LabError("INPUT_PATH")
        data, _st = got
        total += len(data)
        if total > MAX_TOTAL_BYTES:
            raise LabError("INPUT_LIMIT")
        try:
            msg = validate(decode(data))
        except Fault as fault:
            raise LabError("INPUT_LIMIT" if fault.kind == "LIMIT" else "INPUT_SCHEMA") from None
        if msg.id + ".json" != name:
            raise LabError("INPUT_SCHEMA")
        raw[name] = data
        messages[msg.id] = msg
    if not check_graph(messages):
        raise LabError("INPUT_SCHEMA")
    fsops.boundary("source_loaded")
    return Snapshot(fd, path, raw, messages)


def recheck(snap):
    """Best-effort drift detection: same directory identity, same listing, same bytes."""
    try:
        st = os.stat(snap.path, follow_symlinks=False)
        fst = os.fstat(snap.fd)
        if (st.st_dev, st.st_ino) != (fst.st_dev, fst.st_ino):
            raise LabError("SNAPSHOT_CHANGED")
        names = fsops.list_bounded_raw(snap.fd, MAX_MESSAGES)
        if names is None or sorted(names) != sorted(snap.raw):
            raise LabError("SNAPSHOT_CHANGED")
        for name, data in snap.raw.items():
            got = fsops.read_regular(snap.fd, name, MAX_MESSAGE_BYTES, "SNAPSHOT_CHANGED")
            if got is None or got[0] != data:
                raise LabError("SNAPSHOT_CHANGED")
    except (FileNotFoundError, NotADirectoryError):
        raise LabError("SNAPSHOT_CHANGED") from None
    fsops.boundary("source_rechecked")
