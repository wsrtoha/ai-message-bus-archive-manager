"""Shared test helpers: synthetic messages, private temporary directories and the real CLI as a subprocess."""
import json
import os
import shutil
import subprocess
import sys
import tempfile

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REF_FIELDS = ("evidence", "recovery", "continuation", "dependencies")


def message(mid, tid, seq, typ, sender, recipient, re=None, status=None, refs=None, text="Fixture note."):
    full = {f: [] for f in REF_FIELDS}
    full.update(refs or {})
    return {"schema_version": "1.0", "message_id": mid, "thread_id": tid, "sequence": seq, "sender": sender,
            "recipient": recipient, "type": typ, "in_reply_to": re, "status": status, "references": full,
            "text": text}


def from_row(row):
    """Expand one oracle row: [id, thread, sequence, type, sender, recipient, in_reply_to, status, refs?]."""
    refs = row[8] if len(row) > 8 else None
    return message(row[0], row[1], row[2], row[3], row[4], row[5], row[6], row[7], refs)


def encode(obj):
    return (json.dumps(obj, indent=1) + "\n").encode("utf-8")


def complete_thread(tid, first_id, seq0, refs=None):
    """A thread that should be eligible: REQUEST, RESPONSE COMPLETED, ACK RECEIVED, CLOSE."""
    ids = ["M%06d" % (first_id + k) for k in range(4)]
    return [message(ids[0], tid, seq0, "REQUEST", "north", "south", refs=refs),
            message(ids[1], tid, seq0 + 1, "RESPONSE", "south", "north", ids[0], "COMPLETED"),
            message(ids[2], tid, seq0 + 2, "ACK", "north", "south", ids[1], "RECEIVED"),
            message(ids[3], tid, seq0 + 3, "CLOSE", "north", "south", ids[2])]


def private_dir(prefix="aml-"):
    path = tempfile.mkdtemp(prefix=prefix)
    os.chmod(path, 0o700)
    return path


def write_source(path, messages=(), raw=None):
    """Create a snapshot directory from message objects and/or {name: bytes}."""
    os.makedirs(path, exist_ok=True)
    for m in messages:
        with open(os.path.join(path, m["message_id"] + ".json"), "xb") as fh:
            fh.write(encode(m))
    for name, data in (raw or {}).items():
        with open(os.path.join(path, name), "xb") as fh:
            fh.write(data)
    return path


def snapshot_digest(path):
    """Names, modes and bytes of every entry below path (used to prove that nothing changed)."""
    import hashlib
    h = hashlib.sha256()
    for root, dirs, files in os.walk(path):
        dirs.sort()
        for name in sorted(dirs + files):
            full = os.path.join(root, name)
            st = os.lstat(full)
            h.update(os.path.relpath(full, path).encode() + b"\0" + oct(st.st_mode).encode() + b"\0")
            if os.path.isfile(full) and not os.path.islink(full):
                with open(full, "rb") as fh:
                    h.update(fh.read())
    return h.hexdigest()


def env():
    e = {"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "LC_ALL": "C.UTF-8", "PYTHONHASHSEED": "0"}
    return e


def cli(*args, cwd=None, umask=None):
    """Run the shipped CLI exactly as a user would. Return (exit, stdout bytes, stderr bytes)."""
    pre = None if umask is None else (lambda: os.umask(umask))
    proc = subprocess.run([sys.executable, "-m", "archive_lab", *args], cwd=cwd or REPO, env=env(),
                          capture_output=True, timeout=120, preexec_fn=pre)
    return proc.returncode, proc.stdout, proc.stderr


def cli_json(*args, cwd=None):
    code, out, err = cli(*args, cwd=cwd)
    return code, json.loads(out) if out else None, err


def driver(name, *args):
    """Run a test-only driver from tests/drivers as a separate process."""
    path = os.path.join(REPO, "tests", "drivers", name)
    return subprocess.Popen([sys.executable, path, *args], cwd=REPO, env=env(),
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE)


def remove(*paths):
    for p in paths:
        if p and os.path.lexists(p):
            for root, dirs, _files in os.walk(p):
                for d in dirs:
                    try:
                        os.chmod(os.path.join(root, d), 0o700)
                    except OSError:
                        pass
            shutil.rmtree(p, ignore_errors=True)
