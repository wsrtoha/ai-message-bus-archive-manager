#!/usr/bin/env python3
"""Demonstrations on the fictional corpus, run through the real CLI as separate processes.

Usage: python3 -I demo/run_demos.py OUTDIR
Writes OUTDIR/results.json and OUTDIR/summary.md. Both are byte-for-byte reproducible: they contain no
paths, times or process ids. The corpus is copied to a private temporary directory first; every
corruption happens on a disposable copy of the bundle.
"""
import base64
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CORPUS = os.path.join(REPO, "demo", "corpus")


def cli(*args):
    env = {"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "LC_ALL": "C.UTF-8"}
    proc = subprocess.run([sys.executable, "-m", "archive_lab", *args], cwd=REPO, env=env, capture_output=True,
                          timeout=300)
    return proc.returncode, json.loads(proc.stdout) if proc.stdout else None, proc.stderr


def digest_tree(path):
    h = hashlib.sha256()
    for root, dirs, files in os.walk(path):
        dirs.sort()
        for name in sorted(files):
            full = os.path.join(root, name)
            with open(full, "rb") as fh:
                h.update(os.path.relpath(full, path).encode() + b"\0" + fh.read())
    return h.hexdigest()


def reseal(bdir, edit_name, edit):
    """Coordinated rewrite: change one payload, recompute every digest and rename the directory."""
    data = os.path.join(bdir, "data")
    path = os.path.join(data, edit_name)
    with open(path, "rb") as fh:
        obj = json.loads(fh.read())
    edit(obj)
    with open(path, "wb") as fh:
        fh.write(json.dumps(obj).encode() + b"\n")
    files = {}
    for n in sorted(os.listdir(data)):
        with open(os.path.join(data, n), "rb") as fh:
            files[n] = fh.read()
    manifest = "".join("%s  data/%s\n" % (hashlib.sha256(b).hexdigest(), n) for n, b in files.items()).encode()
    with open(os.path.join(bdir, "index.json"), "rb") as fh:
        index = json.loads(fh.read())
    index["manifest_sha256"] = hashlib.sha256(manifest).hexdigest()
    for t in index["threads"]:
        for m in t["messages"]:
            blob = files[m["id"] + ".json"]
            m["sha256"], m["size"] = hashlib.sha256(blob).hexdigest(), len(blob)
    ib = (json.dumps(index, sort_keys=True, separators=(",", ":")) + "\n").encode()
    tag = ("%s  index.json\n%s  manifest-sha256.txt\n" % (hashlib.sha256(ib).hexdigest(),
                                                         hashlib.sha256(manifest).hexdigest())).encode()
    for name, blob in (("manifest-sha256.txt", manifest), ("index.json", ib), ("tagmanifest-sha256.txt", tag)):
        with open(os.path.join(bdir, name), "wb") as fh:
            fh.write(blob)
    new = os.path.join(os.path.dirname(bdir), "bundle-" + hashlib.sha256(tag).hexdigest())
    os.rename(bdir, new)
    return new


def read(path):
    with open(path, "rb") as fh:
        return fh.read()


def code_of(out):
    return out["error"]["code"] if out and "error" in out else None


def main(outdir):
    with open(os.path.join(REPO, "demo", "corpus-expected.json"), encoding="ascii") as fh:
        expected = json.load(fh)
    base = tempfile.mkdtemp(prefix="aml-demo-")
    os.chmod(base, 0o700)
    results = []

    def add(did, title, ok, observed, limitation=False):
        status = ("LIMITATION" if limitation else "PASS") if ok else "FAIL"
        results.append({"id": did, "title": title, "status": status, "observed": observed})

    try:
        src = os.path.join(base, "corpus")
        shutil.copytree(CORPUS, src)
        before = digest_tree(src)
        ws = os.path.join(base, "ws")
        os.mkdir(ws, 0o700)
        code, plan, err = cli("plan", "--source", src)
        ok = (code == 0 and not err and plan["eligible"] == expected["eligible"]
              and plan["retained"] == expected["retained"] and plan["source_sha256"] == expected["source_sha256"])
        add("D01", "Plan matches the generator's designed classification", ok,
            {"exit": code, "counts": plan["counts"], "bytes_selected": plan["bytes_selected"],
             "reasons_seen": sorted({r for t in plan["retained"] for r in t["reasons"]})})
        code, arc, err = cli("archive", "--source", src, "--workspace", ws)
        bid = arc["bundle_id"]
        bundle = os.path.join(ws, "bundle-" + bid)
        add("D02", "Archive creates one verified bundle", code == 0 and arc["result"] == "CREATED",
            {"exit": code, "result": arc["result"], "bundle_id": bid})
        code, again, _ = cli("archive", "--source", src, "--workspace", ws)
        add("D03", "Archiving the same snapshot again is idempotent",
            code == 0 and again["result"] == "EXISTING" and again["bundle_id"] == bid,
            {"exit": code, "result": again["result"], "same_id": again["bundle_id"] == bid})
        code, ver, _ = cli("verify", "--bundle", bundle, "--expected-id", bid)
        add("D04", "Verify with a trusted expected id", code == 0 and ver["result"] == "VALID",
            {"exit": code, "result": ver["result"], "threads": ver["threads"], "messages": ver["messages"],
             "bytes": ver["bytes"]})
        tid = expected["eligible"][0]
        code, got, _ = cli("get", "--bundle", bundle, "--thread", tid)
        same = True
        for rec in got["records"]:
            with open(os.path.join(src, rec["id"] + ".json"), "rb") as fh:
                same = same and base64.b64decode(rec["bytes_base64"]) == fh.read()
        add("D05", "Get a whole thread: original bytes in sequence order", code == 0 and same,
            {"exit": code, "thread": tid, "records": len(got["records"]), "bytes_identical": same})
        mid = got["records"][-1]["id"]
        code, one, _ = cli("get", "--bundle", bundle, "--message", mid)
        add("D06", "Get one message", code == 0 and one["records"] == got["records"][-1:],
            {"exit": code, "message": mid, "records": len(one["records"])})
        rid = expected["retained"][0]["thread_id"]
        code, nf, _ = cli("get", "--bundle", bundle, "--thread", rid)
        add("D07", "A retained thread is not in the bundle", code == 4 and code_of(nf) == "NOT_FOUND",
            {"exit": code, "code": code_of(nf), "thread": rid})
        rws = os.path.join(base, "rws")
        os.mkdir(rws, 0o700)
        code, res, _ = cli("restore", "--bundle", bundle, "--workspace", rws, "--target", "restored")
        restored = os.path.join(rws, "restored")
        identical = code == 0 and all(read(os.path.join(restored, n)) == read(os.path.join(src, n))
                                      for n in os.listdir(restored))
        add("D08", "Restore writes byte-identical originals to a new directory",
            code == 0 and res["result"] == "RESTORED" and identical,
            {"exit": code, "result": res["result"], "messages": res["messages"], "bytes_identical": identical})
        code, ex, _ = cli("restore", "--bundle", bundle, "--workspace", rws, "--target", "restored")
        add("D09", "Restore never overwrites an existing target", code == 3 and code_of(ex) == "TARGET_EXISTS",
            {"exit": code, "code": code_of(ex)})
        scratch = os.path.join(base, "scratch")
        os.mkdir(scratch, 0o700)
        copy = shutil.copytree(bundle, os.path.join(scratch, "bundle-" + bid))
        victim = os.path.join(copy, "data", mid + ".json")
        with open(victim, "rb") as fh:
            blob = bytearray(fh.read())
        blob[10] ^= 1
        with open(victim, "wb") as fh:
            fh.write(bytes(blob))
        code, bad, _ = cli("verify", "--bundle", copy)
        code2, good, _ = cli("verify", "--bundle", bundle)
        add("D10", "One flipped bit in a disposable copy is refused; the original stays valid",
            code == 3 and code_of(bad) == "BUNDLE_INTEGRITY" and code2 == 0,
            {"exit_copy": code, "code_copy": code_of(bad), "exit_original": code2, "result_original": good["result"]})
        code, mm, _ = cli("verify", "--bundle", bundle, "--expected-id", "0" * 64)
        add("D11", "A wrong expected id is refused", code == 3 and code_of(mm) == "BUNDLE_INTEGRITY",
            {"exit": code, "code": code_of(mm)})
        shutil.rmtree(copy)
        copy = shutil.copytree(bundle, os.path.join(scratch, "bundle-" + bid))
        rewritten = reseal(copy, mid + ".json", lambda o: o.update(text="Rewritten with every digest recomputed."))
        code, nopin, _ = cli("verify", "--bundle", rewritten)
        code2, pinned, _ = cli("verify", "--bundle", rewritten, "--expected-id", bid)
        add("D12", "Coordinated rewrite: accepted without a trusted id, refused with one",
            code == 0 and code2 == 3 and code_of(pinned) == "BUNDLE_INTEGRITY",
            {"exit_without_pin": code, "result_without_pin": nopin.get("result"), "exit_with_pin": code2,
             "code_with_pin": code_of(pinned)}, limitation=True)
        code, sub, _ = cli("plan", "--source", restored)
        add("D13", "A restored subset with outbound references is not a valid plan input",
            code == 2 and code_of(sub) == "INPUT_SCHEMA", {"exit": code, "code": code_of(sub)})
        guard = subprocess.run([sys.executable, os.path.join(REPO, "tests", "drivers", "guard_driver.py")],
                               capture_output=True, timeout=60)
        seen = json.loads(guard.stdout)
        add("D14", "Network guard positive control (in-process audit hook, not an OS sandbox)",
            seen == {"connect": "denied", "socket": "denied", "subprocess": "denied"}, seen, limitation=True)
        add("D15", "The source snapshot is unchanged after every command", digest_tree(src) == before,
            {"unchanged": digest_tree(src) == before})
    finally:
        shutil.rmtree(base, ignore_errors=True)
    counts = {s: sum(r["status"] == s for r in results) for s in ("PASS", "LIMITATION", "FAIL")}
    doc = {"bundle_id": bid, "corpus_source_sha256": expected["source_sha256"], "counts": counts, "demos": results}
    os.makedirs(outdir, exist_ok=True)
    with open(os.path.join(outdir, "results.json"), "w", encoding="ascii") as fh:
        fh.write(json.dumps(doc, indent=1, sort_keys=True) + "\n")
    lines = ["# Demonstration results", "",
             "Fictional corpus: %d messages in %d threads. Bundle id `%s`." % (expected["messages"],
                                                                             expected["threads"], bid), "",
             "| ID | Demonstration | Status |", "|---|---|---|"]
    lines += ["| %s | %s | %s |" % (r["id"], r["title"], r["status"]) for r in results]
    lines += ["", "%d PASS, %d LIMITATION, %d FAIL." % (counts["PASS"], counts["LIMITATION"], counts["FAIL"]), ""]
    with open(os.path.join(outdir, "summary.md"), "w", encoding="ascii") as fh:
        fh.write("\n".join(lines))
    return 1 if counts["FAIL"] else 0


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    sys.exit(main(sys.argv[1]))
