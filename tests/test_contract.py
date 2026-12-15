"""Exact output contract, byte preservation, determinism, idempotence, retrieval and restore
(acceptance rows A01, A02, A12-A14, A16-A18, A23, A25)."""
import ast
import base64
import hashlib
import json
import os
import shutil
import subprocess
import sys
import unittest

from harness import REPO, cli, complete_thread, driver, message, private_dir, remove, snapshot_digest, write_source

CORPUS = os.path.join(REPO, "demo", "corpus")
with open(os.path.join(REPO, "demo", "corpus-expected.json"), encoding="ascii") as _fh:
    EXPECTED = json.load(_fh)


def canonical(obj):
    return (json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=True) + "\n").encode()


class Contract(unittest.TestCase):
    def setUp(self):
        self.base = private_dir()
        self.addCleanup(remove, self.base)
        self.src = os.path.join(self.base, "src")
        shutil.copytree(CORPUS, self.src)
        self.before = snapshot_digest(self.src)

    def tearDown(self):
        self.assertEqual(snapshot_digest(self.src), self.before, "A12: source unchanged after every command")

    def run_ok(self, *argv):
        code, out, err = cli(*argv)
        self.assertEqual((code, err), (0, b""), out)
        obj = json.loads(out)
        self.assertEqual(out, canonical(obj), "one canonical JSON object and LF")
        return obj

    def ws(self, name="ws"):
        path = os.path.join(self.base, name)
        os.mkdir(path, 0o700)
        return path

    def test_plan_exact_object_from_generator_expectation(self):
        obj = self.run_ok("plan", "--source", self.src)
        self.assertEqual(obj, {"command": "plan", "eligible": EXPECTED["eligible"], "retained": EXPECTED["retained"],
                               "counts": {"threads": EXPECTED["threads"], "eligible": len(EXPECTED["eligible"]),
                                          "retained": len(EXPECTED["retained"]),
                                          "messages_selected": EXPECTED["messages_selected"]},
                               "bytes_selected": EXPECTED["bytes_selected"],
                               "source_sha256": EXPECTED["source_sha256"]})
        self.assertEqual(self.run_ok("plan", "--source", self.src), obj, "A13: repeat plan identical")

    def test_archive_verify_get_restore_round_trip(self):
        ws = self.ws()
        plan = self.run_ok("plan", "--source", self.src)
        arc = self.run_ok("archive", "--source", self.src, "--workspace", ws)
        bid = arc.pop("bundle_id")
        self.assertEqual(arc.pop("result"), "CREATED")
        arc["command"] = "plan"
        self.assertEqual(arc, plan, "archive repeats the plan keys and values")
        bundle = os.path.join(ws, "bundle-" + bid)
        self.assertEqual(sorted(os.listdir(bundle)), ["data", "index.json", "manifest-sha256.txt",
                                                       "tagmanifest-sha256.txt"])
        with open(os.path.join(bundle, "tagmanifest-sha256.txt"), "rb") as fh:
            self.assertEqual(hashlib.sha256(fh.read()).hexdigest(), bid)
        for name in os.listdir(os.path.join(bundle, "data")):
            with open(os.path.join(bundle, "data", name), "rb") as a, open(os.path.join(self.src, name), "rb") as b:
                self.assertEqual(a.read(), b.read(), "A12: original bytes preserved, CRLF and spacing included")
        ver = self.run_ok("verify", "--bundle", bundle, "--expected-id", bid)
        self.assertEqual(ver, {"command": "verify", "bundle_id": bid, "threads": len(EXPECTED["eligible"]),
                               "messages": EXPECTED["messages_selected"], "bytes": EXPECTED["bytes_selected"],
                               "result": "VALID"})
        tid = EXPECTED["eligible"][0]
        got = self.run_ok("get", "--bundle", bundle, "--thread", tid)
        self.assertEqual(set(got), {"command", "bundle_id", "records"})
        seqs = []
        for rec in got["records"]:
            raw = base64.b64decode(rec["bytes_base64"], validate=True)
            self.assertEqual(hashlib.sha256(raw).hexdigest(), rec["sha256"])
            with open(os.path.join(self.src, rec["id"] + ".json"), "rb") as fh:
                self.assertEqual(raw, fh.read())
            seqs.append(json.loads(raw)["sequence"])
        self.assertEqual(seqs, sorted(seqs), "A17: ascending sequence")
        one = self.run_ok("get", "--bundle", bundle, "--message", got["records"][0]["id"])
        self.assertEqual(one["records"], got["records"][:1])
        rws = self.ws("rws")
        res = self.run_ok("restore", "--bundle", bundle, "--workspace", rws, "--target", "restored-1")
        self.assertEqual(res, {"command": "restore", "bundle_id": bid, "target": "restored-1",
                               "messages": EXPECTED["messages_selected"], "bytes": EXPECTED["bytes_selected"],
                               "result": "RESTORED"})
        restored = os.path.join(rws, "restored-1")
        self.assertEqual(len(os.listdir(restored)), EXPECTED["messages_selected"], "A18: flat data files only")
        for name in os.listdir(restored):
            with open(os.path.join(restored, name), "rb") as a, open(os.path.join(self.src, name), "rb") as b:
                self.assertEqual(a.read(), b.read(), "A18: byte-identical restore")
        again = self.run_ok("archive", "--source", self.src, "--workspace", ws)
        self.assertEqual((again["result"], again["bundle_id"]), ("EXISTING", bid), "A14: idempotent")

    def test_determinism_and_distinct_snapshot_identity(self):
        a, b = self.ws("a"), self.ws("b")
        ida = self.run_ok("archive", "--source", self.src, "--workspace", a)["bundle_id"]
        idb = self.run_ok("archive", "--source", self.src, "--workspace", b)["bundle_id"]
        self.assertEqual(ida, idb)
        self.assertEqual(snapshot_digest(os.path.join(a, "bundle-" + ida)), snapshot_digest(os.path.join(b, "bundle-" + idb)))
        with open(os.path.join(REPO, "demo", "results", "results.json"), encoding="ascii") as fh:
            committed = json.load(fh)["bundle_id"]
        self.assertEqual(ida, committed, "A13: same bundle id as the committed demo results on this Python version")
        changed = os.path.join(self.base, "changed")
        shutil.copytree(self.src, changed)
        with open(os.path.join(changed, "M999999.json"), "wb") as fh:
            fh.write(json.dumps(message("M999999", "T999999", 2000000, "REQUEST", "north", "south")).encode())
        c = self.ws("c")
        out = self.run_ok("archive", "--source", changed, "--workspace", c)
        self.assertEqual(out["eligible"], EXPECTED["eligible"])
        self.assertNotEqual(out["bundle_id"], ida, "A14: a retained-only change still yields a new id")

    def test_zero_eligible_creates_nothing(self):
        src = write_source(os.path.join(self.base, "open"), [message("M000001", "T000001", 1, "REQUEST", "north", "south")])
        ws = self.ws("z")
        out = self.run_ok("archive", "--source", src, "--workspace", ws)
        self.assertEqual((out["bundle_id"], out["result"]), (None, "NO_ELIGIBLE"))
        self.assertEqual(os.listdir(ws), [".archive.lock"], "only the documented lock file")

    def test_handled_errors_have_empty_stderr_and_no_payload(self):
        code, out, err = cli("verify", "--bundle", os.path.join(self.base, "bundle-" + "a" * 64))
        self.assertEqual((code, err), (2, b""))
        self.assertEqual(json.loads(out), {"error": {"code": "INPUT_PATH", "detail_code": "UNSAFE_PATH"}})


class GuardAndProcess(unittest.TestCase):
    def test_guard_positive_control(self):
        proc = driver("guard_driver.py")
        out, err = proc.communicate(timeout=60)
        self.assertEqual(json.loads(out), {"connect": "denied", "socket": "denied", "subprocess": "denied"}, err)

    def test_cli_entry_installs_guard_first(self):
        with open(os.path.join(REPO, "archive_lab", "__main__.py"), encoding="utf-8") as fh:
            tree = ast.parse(fh.read())
        main = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "main")
        first = main.body[1] if isinstance(main.body[0], ast.Expr) and isinstance(main.body[0].value, ast.Constant) \
            else main.body[0]
        self.assertEqual(ast.unparse(first), "guard.install()")

    def test_shipped_cli_cannot_open_sockets(self):
        """Run the real main(): it installs the guard, then the command attempts a socket and a child process."""
        code = ("import socket, subprocess, archive_lab.cli as c, archive_lab.__main__ as m\n"
                "def probe(_argv):\n"
                "    seen = []\n"
                "    for act in (socket.socket, lambda: subprocess.run(['true'])):\n"
                "        try:\n"
                "            act()\n"
                "            seen.append('allowed')\n"
                "        except PermissionError:\n"
                "            seen.append('denied')\n"
                "    return 0, (','.join(seen) + '\\n').encode()\n"
                "c.run = probe\n"
                "raise SystemExit(m.main())\n")
        proc = subprocess.run([sys.executable, "-c", code], cwd=REPO, capture_output=True, timeout=60)
        self.assertEqual(proc.stdout, b"denied,denied\n", proc.stderr)

    def test_runs_without_privilege(self):
        if os.geteuid() == 0:
            self.skipTest("running as root: the nonroot acceptance run is recorded separately")
        self.assertNotEqual(os.geteuid(), 0)

    def test_foreign_owned_workspace_refused(self):
        if os.geteuid() != 0:
            self.skipTest("needs root to create a workspace owned by another user id")
        base = private_dir()
        self.addCleanup(remove, base)
        src = write_source(os.path.join(base, "src"), complete_thread("T000001", 1, 1))
        ws = os.path.join(base, "ws")
        os.mkdir(ws, 0o700)
        os.chown(ws, 65534, 65534)
        code, out, err = cli("archive", "--source", src, "--workspace", ws)
        self.assertEqual((code, json.loads(out), err), (2, {"error": {"code": "INPUT_PATH",
                                                                       "detail_code": "UNSAFE_PATH"}}, b""))
        self.assertEqual(os.listdir(ws), [])

    def test_broken_stdout_gives_no_traceback(self):
        r, w = os.pipe()
        os.close(r)
        proc = subprocess.run([sys.executable, "-m", "archive_lab", "plan", "--source", CORPUS], cwd=REPO,
                              stdout=w, stderr=subprocess.PIPE, timeout=60)
        os.close(w)
        self.assertEqual((proc.returncode, proc.stderr), (1, b""))

    def test_closed_stdout_gives_no_traceback(self):
        proc = subprocess.run([sys.executable, "-m", "archive_lab", "plan", "--source", CORPUS], cwd=REPO,
                              stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, timeout=60,
                              preexec_fn=lambda: os.close(1))
        self.assertEqual((proc.returncode, proc.stderr), (1, b""))


class Corpus(unittest.TestCase):
    def test_generator_reproduces_committed_corpus(self):
        proc = subprocess.run([sys.executable, os.path.join(REPO, "demo", "generate_corpus.py"), "--check"],
                              capture_output=True, timeout=120)
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)

    def test_corpus_counts(self):
        self.assertEqual((EXPECTED["messages"], EXPECTED["threads"], len(EXPECTED["eligible"]),
                          len(EXPECTED["retained"])), (277, 40, 24, 16))


if __name__ == "__main__":
    unittest.main()
