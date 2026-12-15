"""Versioned regression oracle (tests/oracle/regressions-v0.1.1.json) for the findings of the review of v0.1.0.

The original oracle files stay unchanged. Every expected value comes from the JSON file."""
import hashlib
import importlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from harness import REPO, cli, complete_thread, driver, encode, message, private_dir, remove, snapshot_digest, write_source

with open(os.path.join(REPO, "tests", "oracle", "regressions-v0.1.1.json"), encoding="utf-8") as _fh:
    ORACLE = json.load(_fh)


def error_bytes(exp):
    return (json.dumps({"error": {"code": exp["code"], "detail_code": exp["detail_code"]}}, sort_keys=True,
                       separators=(",", ":")) + "\n").encode()


def fill(ws, count):
    for i in range(count):
        open(os.path.join(ws, "f%05d" % i), "wb").close()


class Regressions(unittest.TestCase):
    def setUp(self):
        self.base = private_dir()
        self.addCleanup(remove, self.base)

    def p(self, *parts):
        return os.path.join(self.base, *parts)

    def ws(self, name):
        os.mkdir(self.p(name), 0o700)
        return self.p(name)

    def check(self, case, code, out, err):
        self.assertEqual(err, b"", case["id"])
        exp = case["expected"]
        if exp is None:
            self.assertEqual(code, 0, (case["id"], out))
            obj = json.loads(out)
            if "result" in case:
                self.assertEqual(obj["result"], case["result"], case["id"])
            return obj
        self.assertEqual((code, out), (exp["exit"], error_bytes(exp)), case["id"])
        return None

    def good_bundle(self):
        src = write_source(self.p("bsrc"), complete_thread("T000001", 1, 1))
        ws = self.ws("bws")
        code, out, _ = cli("archive", "--source", src, "--workspace", ws)
        self.assertEqual(code, 0, out)
        return src, ws, json.loads(out)["bundle_id"]

    def resealed_bad_bundle(self):
        """Copy a valid bundle, set sender [] in one payload, recompute every digest, rename the directory."""
        _src, ws, bid = self.good_bundle()
        work = self.ws("bad")
        bdir = shutil.copytree(os.path.join(ws, "bundle-" + bid), os.path.join(work, "bundle-" + bid))
        path = os.path.join(bdir, "data", "M000001.json")
        with open(path, "rb") as fh:
            obj = json.loads(fh.read())
        obj["sender"] = []
        blob = encode(obj)
        with open(path, "wb") as fh:
            fh.write(blob)
        files = {}
        for n in sorted(os.listdir(os.path.join(bdir, "data"))):
            with open(os.path.join(bdir, "data", n), "rb") as fh:
                files[n] = fh.read()
        manifest = "".join("%s  data/%s\n" % (hashlib.sha256(b).hexdigest(), n) for n, b in files.items()).encode()
        with open(os.path.join(bdir, "index.json"), "rb") as fh:
            index = json.loads(fh.read())
        index["manifest_sha256"] = hashlib.sha256(manifest).hexdigest()
        for t in index["threads"]:
            for m in t["messages"]:
                b = files[m["id"] + ".json"]
                m["sha256"], m["size"] = hashlib.sha256(b).hexdigest(), len(b)
        ib = (json.dumps(index, sort_keys=True, separators=(",", ":")) + "\n").encode()
        tag = ("%s  index.json\n%s  manifest-sha256.txt\n" % (hashlib.sha256(ib).hexdigest(),
                                                             hashlib.sha256(manifest).hexdigest())).encode()
        for name, b in (("manifest-sha256.txt", manifest), ("index.json", ib), ("tagmanifest-sha256.txt", tag)):
            with open(os.path.join(bdir, name), "wb") as fh:
                fh.write(b)
        new = os.path.join(work, "bundle-" + hashlib.sha256(tag).hexdigest())
        os.rename(bdir, new)
        return new

    def run_f01(self, case):
        setup, command = case["setup"], case["command"]
        if setup == "bundle_recomputed_sender_list":
            bdir = self.resealed_bad_bundle()
            argv = {"verify": ["verify", "--bundle", bdir], "get": ["get", "--bundle", bdir, "--message", "M000001"],
                    "restore": ["restore", "--bundle", bdir, "--workspace", self.ws("r"), "--target", "out"]}[command]
            self.check(case, *cli(*argv))
            if command == "restore":
                self.assertEqual(os.listdir(self.p("r")), [".archive.lock"])
            return
        m = message("M000001", "T000001", 1, "REQUEST", "north", "south")
        if setup.startswith(("sender_", "recipient_")) and setup.count("_") == 1:
            field, kind = setup.split("_")
            m[field] = [] if kind == "list" else {}
        elif setup == "type_list":
            m["type"] = ["REQUEST"]
        elif setup == "status_dict_on_response":
            m.update(type="RESPONSE", status={"COMPLETED": True})
        elif setup == "schema_version_list":
            m["schema_version"] = ["1.0"]
        elif setup == "sender_list_and_text_4097":
            m.update(sender=[], text="a" * 4097)
        else:
            raise KeyError(setup)
        src = write_source(self.p("src"), [m])
        before = snapshot_digest(src)
        if command == "plan":
            self.check(case, *cli("plan", "--source", src))
        else:
            ws = self.ws("ws")
            self.check(case, *cli("archive", "--source", src, "--workspace", ws))
            self.assertEqual(os.listdir(ws), [".archive.lock"])
        self.assertEqual(snapshot_digest(src), before)

    def run_f02(self, case):
        setup, command = case["setup"], case["command"]
        src, bws, bid = self.good_bundle()
        bundle = os.path.join(bws, "bundle-" + bid)
        ws = self.ws("ws")
        argv = (["archive", "--source", src, "--workspace", ws] if command == "archive" else
                ["restore", "--bundle", bundle, "--workspace", ws, "--target", "out"])
        if setup == "stage_open_eio":
            proc = driver("txn_driver.py", "stageopen", "--", *argv)
            out, err = proc.communicate(timeout=120)
            rep = json.loads(out)
            self.check(case, rep["exit"], rep["stdout"].encode(), err)
            self.assertEqual(sorted(os.listdir(ws)), [".archive.lock"], "owned stage removed")
            return
        if setup == "umask_0777_existing_lock":
            open(os.path.join(ws, ".archive.lock"), "wb").close()
            os.chmod(os.path.join(ws, ".archive.lock"), 0o600)
        res = self.check(case, *cli(*argv, umask=0o777))
        created = os.path.join(ws, "bundle-" + bid if command == "archive" else "out")
        for root, dirs, files in os.walk(created):
            self.assertEqual(os.stat(root).st_mode & 0o7777, 0o700, root)
            for f in files:
                self.assertEqual(os.stat(os.path.join(root, f)).st_mode & 0o7777, 0o600, f)
        self.assertTrue(res is not None)

    def run_f05(self, case):
        setup = case["setup"]
        src, bws, bid = self.good_bundle()
        empty = write_source(self.p("empty"), [])
        bad = write_source(self.p("badsrc"), raw={"M000001.json": b"{"})
        ws = self.ws("ws")
        lock = os.path.join(ws, ".archive.lock")
        argv = ["archive", "--source", empty, "--workspace", ws]
        if setup.startswith("empty_source_"):
            total = 4096 if "4096" in setup else 4095
            if setup.endswith("with_lock"):
                open(lock, "wb").close()
                fill(ws, total - 1)
            else:
                fill(ws, total)
        elif setup.startswith("existing_bundle_"):
            shutil.copytree(os.path.join(bws, "bundle-" + bid), os.path.join(ws, "bundle-" + bid))
            argv[2] = src
            if setup.endswith("with_lock"):
                open(lock, "wb").close()
                fill(ws, 4096 - 2)
            else:
                fill(ws, 4095 - 1)
        elif setup.startswith("new_bundle_"):
            argv[2] = src
            open(lock, "wb").close()
            fill(ws, (4095 if "4095" in setup else 4096) - 1)
        elif setup.startswith("restore_"):
            argv = ["restore", "--bundle", os.path.join(bws, "bundle-" + bid), "--workspace", ws, "--target", "out"]
            open(lock, "wb").close()
            fill(ws, (4095 if "4095" in setup else 4096) - 1)
        elif setup.startswith("malformed_source_"):
            argv[2] = bad
            open(lock, "wb").close()
            fill(ws, (4096 if "4096" in setup else 4097) - 1)
        else:
            raise KeyError(setup)
        before = sorted(os.listdir(ws))
        had_lock = ".archive.lock" in before
        res = self.check(case, *cli(*argv))
        after = sorted(os.listdir(ws))
        if res is None:
            self.assertEqual(after, before, "nothing created on refusal, the lock included")
            return
        expected = sorted(set(before) | {".archive.lock"})
        if res["result"] in ("CREATED", "RESTORED"):
            self.assertEqual(len(after), len(expected) + 1, "exactly one new entry")
        else:
            self.assertEqual(after, expected, "no allocation for EXISTING or NO_ELIGIBLE")
        self.assertLessEqual(len(after), 4096)
        self.assertTrue(had_lock or ".archive.lock" in after)

    def run_f06(self, case):
        setup = case["setup"]
        src = write_source(self.p("src"), complete_thread("T000001", 1, 1))
        ws = self.ws("ws")
        lock = os.path.join(ws, ".archive.lock")
        if setup == "lock_nonempty":
            with open(lock, "wb") as fh:
                fh.write(b"sentinel")
        elif setup == "lock_setuid_mode":
            open(lock, "wb").close()
            os.chmod(lock, 0o4600)
        elif setup == "lock_two_links":
            open(lock, "wb").close()
            os.link(lock, self.p("lock-twin"))
        elif setup == "lock_empty_regular":
            open(lock, "wb").close()
        before = {}
        with open(lock, "rb") as fh:
            before["bytes"] = fh.read()
        before["mode"] = os.stat(lock).st_mode
        self.check(case, *cli("archive", "--source", src, "--workspace", ws))
        with open(lock, "rb") as fh:
            self.assertEqual(fh.read(), before["bytes"], "lock never truncated")
        self.assertEqual(os.stat(lock).st_mode, before["mode"])
        if case["expected"] is not None:
            self.assertEqual(os.listdir(ws), [".archive.lock"])

    def run_e01(self, case):
        src, bws, bid = self.good_bundle()
        rws = self.ws("rws")
        self.assertEqual(cli("restore", "--bundle", os.path.join(bws, "bundle-" + bid), "--workspace", rws,
                             "--target", "subset")[0], 0)
        res = self.check(case, *cli("plan", "--source", os.path.join(rws, "subset")))
        self.assertEqual(res["eligible"], ["T000001"])

    def run_f03(self, case):
        sys.path.insert(0, os.path.join(REPO, "tests"))
        scanner = importlib.import_module("privacy_scan")
        root = Path(tempfile.mkdtemp(prefix="aml-scan-"))
        self.addCleanup(shutil.rmtree, root, True)
        address = "contact " + "someone" + "@" + "example" + ".org\n"
        if case["setup"] == "scanner_own_path_probe":
            (root / "tests").mkdir()
            (root / "tests" / "privacy_scan.py").write_text(address)
        else:
            (root / ("note-someone" + "@" + "example.org.txt")).write_text("plain text\n")
        found = sorted({h[0] for h in scanner.scan(root)})
        self.assertEqual(found, case["expected_findings"])

    def test_regression_oracle(self):
        runners = {"F-01": self.run_f01, "F-02": self.run_f02, "F-05": self.run_f05, "F-06": self.run_f06,
                   "E-01": self.run_e01, "F-03": self.run_f03}
        for case in ORACLE["cases"]:
            with self.subTest(case=case["id"], setup=case["setup"], command=case["command"]):
                self.base = private_dir()
                try:
                    runners[case["finding"]](case)
                finally:
                    remove(self.base)


if __name__ == "__main__":
    unittest.main()
