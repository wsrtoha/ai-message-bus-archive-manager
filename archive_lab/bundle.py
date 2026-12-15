"""Bundle layout, construction and verification (specification section 5).

A bundle is a transparent directory inspired by BagIt. It does not claim RFC 8493 conformance:
  bundle-<id>/data/Mnnnnnn.json      original bytes of every selected message
  bundle-<id>/manifest-sha256.txt    "<sha256>  data/<name>" per file, sorted by path
  bundle-<id>/index.json             canonical JSON: source fingerprint, manifest digest, threads
  bundle-<id>/tagmanifest-sha256.txt digests of index.json and manifest-sha256.txt
The bundle id is the SHA-256 of the tag manifest bytes.
"""
import os
import re
import stat

from . import canon, fsops
from .classify import classify
from .errors import LabError
from .schema import HEX64, edges, is_mid, is_tid, validate
from .source import MAX_MESSAGE_BYTES, MAX_MESSAGES, MAX_TOTAL_BYTES
from .strictjson import Fault, decode

MAX_META_BYTES = 2 * 1024 * 1024
TOP = frozenset(("data", "index.json", "manifest-sha256.txt", "tagmanifest-sha256.txt"))
BUNDLE_NAME = re.compile(r"bundle-([0-9a-f]{64})")
DATA_NAME = re.compile(r"M[0-9]{6}\.json")
_LINE = re.compile(r"([0-9a-f]{64})  (\S+)\n")


def build(snapshot, eligible):
    """Return (bundle id, {"data": {name: bytes}, "manifest": b, "index": b, "tag": b}) for the eligible threads."""
    chosen = set(eligible)
    selected = sorted((m for m in snapshot.messages.values() if m.thread in chosen), key=lambda m: (m.seq, m.id))
    data = {m.id + ".json": snapshot.raw[m.id + ".json"] for m in selected}
    manifest = "".join("%s  data/%s\n" % (canon.sha256(data[n]), n) for n in sorted(data)).encode("ascii")
    threads = []
    for tid in sorted(chosen):
        members = [m for m in selected if m.thread == tid]
        threads.append({"thread_id": tid, "messages": [
            {"id": m.id, "path": "data/%s.json" % m.id, "sequence": m.seq, "sha256": canon.sha256(data[m.id + ".json"]),
             "size": len(data[m.id + ".json"])} for m in members]})
    index = canon.dumps({"format_version": "1.0", "source_sha256": snapshot.fingerprint(),
                         "manifest_sha256": canon.sha256(manifest), "threads": threads})
    tag = ("%s  index.json\n%s  manifest-sha256.txt\n" % (canon.sha256(index), canon.sha256(manifest))).encode("ascii")
    return canon.sha256(tag), {"data": data, "manifest": manifest, "index": index, "tag": tag}


class Verified:
    def __init__(self, bundle_id, records, threads):
        self.bundle_id = bundle_id
        self.records = records          # [(Message, raw bytes)] in index order (thread id, then sequence)
        self.threads = threads


def _bad():
    return LabError("BUNDLE_INTEGRITY")


def _read_meta(fd, name):
    got = fsops.read_regular(fd, name, MAX_META_BYTES, "BUNDLE_INTEGRITY")
    if got is None:
        raise _bad()
    return got[0]


def _parse_lines(data):
    try:
        text = data.decode("ascii")
    except UnicodeDecodeError:
        raise _bad() from None
    pos, out = 0, []
    while pos < len(text):
        m = _LINE.match(text, pos)
        if m is None:
            raise _bad()
        out.append((m.group(1), m.group(2)))
        pos = m.end()
    return out


def _check_index(index_bytes, manifest_bytes):
    try:
        obj = decode(index_bytes) if len(index_bytes) <= MAX_META_BYTES else None
    except Fault:
        raise _bad() from None
    if obj is None or canon.dumps(obj) != index_bytes:
        raise _bad()
    if set(obj) != {"format_version", "source_sha256", "manifest_sha256", "threads"}:
        raise _bad()
    if obj["format_version"] != "1.0" or not (type(obj["source_sha256"]) is str and HEX64.fullmatch(obj["source_sha256"])):
        raise _bad()
    if obj["manifest_sha256"] != canon.sha256(manifest_bytes):
        raise _bad()
    threads = obj["threads"]
    if type(threads) is not list or not threads:
        raise _bad()
    entries, last_tid = [], None
    for t in threads:
        if type(t) is not dict or set(t) != {"thread_id", "messages"} or not is_tid(t["thread_id"]):
            raise _bad()
        if last_tid is not None and t["thread_id"] <= last_tid:
            raise _bad()
        last_tid = t["thread_id"]
        if type(t["messages"]) is not list or not t["messages"]:
            raise _bad()
        last_key = None
        for m in t["messages"]:
            if type(m) is not dict or set(m) != {"id", "path", "sequence", "sha256", "size"}:
                raise _bad()
            if not is_mid(m["id"]) or m["path"] != "data/%s.json" % m["id"]:
                raise _bad()
            if type(m["sequence"]) is not int or not 1 <= m["sequence"] <= 2147483647:
                raise _bad()
            if type(m["sha256"]) is not str or not HEX64.fullmatch(m["sha256"]):
                raise _bad()
            if type(m["size"]) is not int or not 0 <= m["size"] <= MAX_MESSAGE_BYTES:
                raise _bad()
            key = (m["sequence"], m["id"])
            if last_key is not None and key <= last_key:
                raise _bad()
            last_key = key
            entries.append((t["thread_id"], m))
    if len(entries) > MAX_MESSAGES or sum(m["size"] for _, m in entries) > MAX_TOTAL_BYTES:
        raise _bad()
    return entries


def verify_fd(fd, name_id, expected=None):
    """Verify an opened bundle directory completely. name_id is the id in its directory name."""
    top = fsops.list_bounded_raw(fd, len(TOP))
    if top is None or set(top) != TOP:
        raise _bad()
    data_fd = fsops.open_subdir(fd, "data")
    if data_fd is None:
        raise _bad()
    try:
        tag = _read_meta(fd, "tagmanifest-sha256.txt")
        bundle_id = canon.sha256(tag)
        if bundle_id != name_id or (expected is not None and bundle_id != expected):
            raise _bad()
        tag_lines = _parse_lines(tag)
        if [p for _, p in tag_lines] != ["index.json", "manifest-sha256.txt"]:
            raise _bad()
        manifest = _read_meta(fd, "manifest-sha256.txt")
        index = _read_meta(fd, "index.json")
        if canon.sha256(index) != tag_lines[0][0] or canon.sha256(manifest) != tag_lines[1][0]:
            raise _bad()
        entries = _check_index(index, manifest)
        lines = _parse_lines(manifest)
        paths = [p for _, p in lines]
        if paths != sorted(paths) or len(set(paths)) != len(paths):
            raise _bad()
        by_path = {m["path"]: m for _, m in entries}
        if len(by_path) != len(entries) or set(paths) != set(by_path):
            raise _bad()
        for digest, path in lines:
            if by_path[path]["sha256"] != digest:
                raise _bad()
        names = fsops.list_bounded_raw(data_fd, MAX_MESSAGES)
        if names is None or sorted("data/" + n for n in names) != sorted(paths):
            raise _bad()
        messages, records, total = {}, [], 0
        for tid, m in entries:
            name = m["path"][5:]
            if DATA_NAME.fullmatch(name) is None:
                raise _bad()
            got = fsops.read_regular(data_fd, name, MAX_MESSAGE_BYTES, "BUNDLE_INTEGRITY")
            if got is None:
                raise _bad()
            raw = got[0]
            total += len(raw)
            if total > MAX_TOTAL_BYTES or len(raw) != m["size"] or canon.sha256(raw) != m["sha256"]:
                raise _bad()
            try:
                msg = validate(decode(raw))
            except Fault:
                raise _bad() from None
            if msg.id != m["id"] or msg.thread != tid or msg.seq != m["sequence"] or msg.id in messages:
                raise _bad()
            messages[msg.id] = msg
            records.append((msg, raw))
        _check_archived_graph(messages)
        after_top = fsops.list_bounded_raw(fd, len(TOP))
        after_data = fsops.list_bounded_raw(data_fd, MAX_MESSAGES)
        if after_top is None or set(after_top) != TOP or after_data is None or sorted(after_data) != sorted(names):
            raise LabError("SNAPSHOT_CHANGED")
    except FileNotFoundError:
        raise LabError("SNAPSHOT_CHANGED") from None
    finally:
        os.close(data_fd)
    return Verified(bundle_id, records, sorted({m.thread for m in messages.values()}))


def _check_archived_graph(messages):
    seqs = [m.seq for m in messages.values()]
    if not messages or len(set(seqs)) != len(seqs):
        raise _bad()
    for m in messages.values():
        for field, target in edges(m):
            t = messages.get(target)
            if t is None:
                if field == "in_reply_to" and m.type != "NOTE":
                    raise _bad()                      # missing mandatory parent
                continue                              # outbound external reference: syntax only
            if target == m.id or t.seq >= m.seq or t.thread != m.thread:
                raise _bad()
    eligible, retained = classify(messages)
    if retained or set(eligible) != {m.thread for m in messages.values()}:
        raise _bad()


def open_bundle(path):
    """Caller path checks for --bundle: basename must be a bundle name, no symlink components."""
    path = fsops.resolve(path)
    m = BUNDLE_NAME.fullmatch(os.path.basename(path))
    if m is None:
        raise LabError("INPUT_PATH")
    fd, st = fsops.open_dir(path)
    if not stat.S_ISDIR(st.st_mode):
        os.close(fd)
        raise LabError("INPUT_PATH")
    return path, fd, m.group(1)
