"""The five commands. Each returns the success object or raises LabError; the CLI prints exactly one of them.

Error precedence (specification section 4.1): CLI syntax, then caller paths, then the workspace and its
lock (write commands), then the source or bundle, then the destination or selector and the operation.
"""
import base64
import os
import re

from . import bundle, fsops, source
from .classify import classify
from .errors import LabError

TARGET = re.compile(r"[a-z][a-z0-9-]{0,47}")


def _plan_object(snap):
    eligible, retained = classify(snap.messages)
    chosen = set(eligible)
    selected = [m for m in snap.messages.values() if m.thread in chosen]
    obj = {"command": "plan", "eligible": eligible,
           "retained": [{"thread_id": t, "reasons": r} for t, r in retained],
           "counts": {"threads": len(eligible) + len(retained), "eligible": len(eligible),
                      "retained": len(retained), "messages_selected": len(selected)},
           "bytes_selected": sum(len(snap.raw[m.id + ".json"]) for m in selected),
           "source_sha256": snap.fingerprint()}
    return obj, eligible


def plan(src_path):
    src_path = fsops.resolve(src_path)
    fd, _ = fsops.open_dir(src_path)
    try:
        snap = source.load(fd, src_path)
        obj, _ = _plan_object(snap)
        source.recheck(snap)
        return obj
    finally:
        os.close(fd)


def archive(src_path, ws_path):
    old_umask = os.umask(0o077)       # new entries get 0700 and 0600 even under a restrictive umask
    try:
        return _archive(src_path, ws_path)
    finally:
        os.umask(old_umask)


def _archive(src_path, ws_path):
    src_path, ws_path = fsops.resolve(src_path), fsops.resolve(ws_path)
    src_fd, src_st = fsops.open_dir(src_path)
    fds = [src_fd]
    try:
        ws_fd, ws_st = fsops.open_dir(ws_path)
        fds.append(ws_fd)
        if fsops.overlaps(src_path, ws_path) or (src_st.st_dev, src_st.st_ino) == (ws_st.st_dev, ws_st.st_ino):
            raise LabError("INPUT_PATH")
        os.close(fds.pop())
        ws_fd = fsops.workspace(ws_path)
        fds.append(ws_fd)
        fds.append(fsops.lock(ws_fd))
        fsops.boundary("lock_acquired")
        snap = source.load(src_fd, src_path)
        obj, eligible = _plan_object(snap)
        obj["command"] = "archive"
        if not eligible:
            source.recheck(snap)
            obj.update(bundle_id=None, result="NO_ELIGIBLE")
            return obj
        bundle_id, parts = bundle.build(snap, eligible)
        final = "bundle-" + bundle_id
        fsops.check_basename(final)
        obj["bundle_id"] = bundle_id
        kind = fsops.entry_kind(ws_fd, final)
        if kind is not None:                                   # I-2: present before staging
            existing = fsops.open_subdir(ws_fd, final) if kind == "dir" else None
            if existing is None:
                raise LabError("BUNDLE_INTEGRITY")
            try:
                bundle.verify_fd(existing, bundle_id, bundle_id)
            finally:
                os.close(existing)
            source.recheck(snap)
            obj["result"] = "EXISTING"
            return obj
        fsops.reserve(ws_fd)
        stage = fsops.Stage(ws_fd)
        try:
            fsops.boundary("stage_created")
            stage.mkdir("data")
            for name in sorted(parts["data"]):
                stage.write(name, parts["data"][name], sub="data")
            stage.write("manifest-sha256.txt", parts["manifest"])
            stage.write("index.json", parts["index"])
            stage.write("tagmanifest-sha256.txt", parts["tag"])
            fsops.boundary("stage_files_written")
            stage.sync()
            fsops.boundary("stage_synced")
            bundle.verify_fd(stage.fd, bundle_id, bundle_id)
            fsops.boundary("stage_verified")
            source.recheck(snap)
            stage.promote(final, ws_path)
        except BaseException:
            stage.discard()
            raise
        stage.close()
        obj["result"] = "CREATED"
        return obj
    finally:
        for fd in reversed(fds):
            os.close(fd)


def _verified(bundle_path, expected):
    path, fd, name_id = bundle.open_bundle(bundle_path)
    try:
        return path, bundle.verify_fd(fd, name_id, expected)
    finally:
        os.close(fd)


def verify(bundle_path, expected=None):
    _, v = _verified(bundle_path, expected)
    return {"command": "verify", "bundle_id": v.bundle_id, "threads": len(v.threads), "messages": len(v.records),
            "bytes": sum(len(raw) for _, raw in v.records), "result": "VALID"}


def get(bundle_path, message=None, thread=None, expected=None):
    _, v = _verified(bundle_path, expected)
    if message is not None:
        chosen = [(m, raw) for m, raw in v.records if m.id == message]
    else:
        chosen = sorted(((m, raw) for m, raw in v.records if m.thread == thread), key=lambda x: (x[0].seq, x[0].id))
    if not chosen:
        raise LabError("NOT_FOUND")
    from .canon import sha256
    return {"command": "get", "bundle_id": v.bundle_id,
            "records": [{"id": m.id, "sha256": sha256(raw), "bytes_base64": base64.b64encode(raw).decode("ascii")}
                        for m, raw in chosen]}


def restore(bundle_path, ws_path, target, expected=None):
    old_umask = os.umask(0o077)
    try:
        return _restore(bundle_path, ws_path, target, expected)
    finally:
        os.umask(old_umask)


def _restore(bundle_path, ws_path, target, expected=None):
    bpath, bfd, name_id = bundle.open_bundle(bundle_path)
    fds = [bfd]
    try:
        ws_path = fsops.resolve(ws_path)
        if TARGET.fullmatch(target) is None or target.startswith("bundle-"):
            raise LabError("INPUT_PATH")
        fsops.check_basename(target)
        ws_fd, ws_st = fsops.open_dir(ws_path)
        fds.append(ws_fd)
        b_st = os.fstat(bfd)
        inside = bpath.rstrip("/") + "/"
        if (ws_path.rstrip("/") + "/").startswith(inside) or (b_st.st_dev, b_st.st_ino) == (ws_st.st_dev, ws_st.st_ino):
            raise LabError("INPUT_PATH")
        os.close(fds.pop())
        ws_fd = fsops.workspace(ws_path)
        fds.append(ws_fd)
        fds.append(fsops.lock(ws_fd))
        fsops.boundary("lock_acquired")
        v = bundle.verify_fd(bfd, name_id, expected)
        fsops.boundary("bundle_verified")
        if fsops.entry_kind(ws_fd, target) is not None:
            raise LabError("TARGET_EXISTS")
        fsops.reserve(ws_fd)
        stage = fsops.Stage(ws_fd)
        try:
            fsops.boundary("stage_created")
            expected_set = {}
            for m, raw in sorted(v.records, key=lambda x: x[0].id):
                stage.write(m.id + ".json", raw)
                expected_set[m.id + ".json"] = raw
            fsops.boundary("stage_files_written")
            stage.sync()
            fsops.boundary("stage_synced")
            names = fsops.list_bounded_raw(stage.fd, len(expected_set))
            if names is None or sorted(names) != sorted(expected_set):
                raise LabError("IO_ERROR")
            for name, raw in expected_set.items():
                got = fsops.read_regular(stage.fd, name, len(raw), "IO_ERROR")
                if got is None or got[0] != raw:
                    raise LabError("IO_ERROR")
            fsops.boundary("stage_verified")
            if fsops.entry_kind(ws_fd, target) is not None:
                raise LabError("TARGET_EXISTS")
            stage.promote(target, ws_path)
        except BaseException:
            stage.discard()
            raise
        stage.close()
        return {"command": "restore", "bundle_id": v.bundle_id, "target": target, "messages": len(v.records),
                "bytes": sum(len(raw) for _, raw in v.records), "result": "RESTORED"}
    finally:
        for fd in reversed(fds):
            os.close(fd)
