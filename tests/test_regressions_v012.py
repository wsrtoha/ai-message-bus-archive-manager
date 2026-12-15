"""Versioned regression oracle (tests/oracle/regressions-v0.1.2.json) for the re-review of v0.1.1.

Earlier oracle files stay unchanged. Every expected value comes from the JSON file."""
import importlib
import json
import os
import subprocess
import sys
import tempfile
import unittest

from harness import REPO, cli, complete_thread, driver, private_dir, remove, write_source

with open(os.path.join(REPO, "tests", "oracle", "regressions-v0.1.2.json"), encoding="utf-8") as _fh:
    ORACLE = json.load(_fh)
TERM, PATTERN, HIT = "zebrafinch", "QX" + "-INTERNAL-[0-9]+", "QX" + "-INTERNAL-42"


def error_bytes(exp):
    return (json.dumps({"error": {"code": exp["code"], "detail_code": exp["detail_code"]}}, sort_keys=True,
                       separators=(",", ":")) + "\n")


class RegressionsV012(unittest.TestCase):
    def run_f07(self, case, base):
        setup = case["setup"]
        src = write_source(os.path.join(base, "src"), complete_thread("T000001", 1, 1))
        ws = os.path.join(base, "ws")
        os.mkdir(ws, 0o700)
        if setup.startswith("restore_"):
            bws = os.path.join(base, "bws")
            os.mkdir(bws, 0o700)
            code, out, _ = cli("archive", "--source", src, "--workspace", bws)
            argv = ["restore", "--bundle", os.path.join(bws, "bundle-" + json.loads(out)["bundle_id"]),
                    "--workspace", ws, "--target", "out"]
        else:
            argv = ["archive", "--source", src, "--workspace", ws]
        if setup == "archive_existing_lock_fstat_eio":
            open(os.path.join(ws, ".archive.lock"), "wb").close()
        kind = {"archive_new_lock_fchmod_eio": "lock_fchmod", "archive_existing_lock_fstat_eio": "lock_fstat",
                "archive_every_fstat_eio": "any_fstat", "restore_new_lock_fchmod_eio": "lock_fchmod"}[setup]
        proc = driver("txn_driver.py", "fdleak", kind, str(case["repeat"]), "--", *argv)
        out, err = proc.communicate(timeout=120)
        self.assertEqual(err, b"")
        calls = json.loads(out)["calls"]
        self.assertEqual(len(calls), case["repeat"])
        for call in calls:
            self.assertEqual((call["exit"], call["stdout"]), (case["expected"]["exit"], error_bytes(case["expected"])))
            self.assertEqual(call["fds_after"], call["fds_before"], "descriptor released")
            self.assertTrue(call["umask_kept"], "umask restored")
            self.assertTrue(call["lock_kept"], "existing lock unchanged")
            self.assertTrue(all(e == ".archive.lock" for e in call["entries"]), call["entries"])

    def run_f08(self, case):
        sys.path.insert(0, os.path.join(REPO, "tests"))
        scanner = importlib.import_module("privacy_scan")
        self.assertEqual([r for r in scanner.check_text(case["text"], set(), []) if r == "P-3"],
                         case["expected_rules"])

    def run_f09(self, case, base):
        setup = case["setup"]
        env = {"PATH": os.environ.get("PATH", "/usr/bin:/bin")}
        root = os.path.join(base, "root")
        os.mkdir(root)
        with open(os.path.join(root, "note.md"), "w") as fh:
            fh.write("plain text\n")
        cfg = os.path.join(base, "cfg")
        os.mkdir(cfg)
        deny, pats = os.path.join(cfg, "deny.txt"), os.path.join(cfg, "patterns.txt")
        if setup == "denylist_missing":
            env["PRIVACY_DENYLIST"] = deny
        elif setup == "patterns_missing":
            env["PRIVACY_PATTERNS"] = pats
        elif setup == "denylist_is_directory":
            env["PRIVACY_DENYLIST"] = cfg
        elif setup in ("denylist_only_comments", "patterns_only_comments"):
            path = deny if setup.startswith("denylist") else pats
            with open(path, "w") as fh:
                fh.write("# nothing usable\n\n")
            env["PRIVACY_DENYLIST" if setup.startswith("denylist") else "PRIVACY_PATTERNS"] = path
        elif setup == "patterns_malformed_regex":
            with open(pats, "w") as fh:
                fh.write("([\n")
            env["PRIVACY_PATTERNS"] = pats
        elif setup == "denylist_not_utf8":
            with open(deny, "wb") as fh:
                fh.write(b"\xff\xfe term\n")
            env["PRIVACY_DENYLIST"] = deny
        elif setup == "both_unset":
            pass
        elif setup.startswith("denylist_valid"):
            with open(deny, "w") as fh:
                fh.write(TERM + "\n")
            env["PRIVACY_DENYLIST"] = deny
            if setup.endswith("present"):
                with open(os.path.join(root, "note.md"), "w") as fh:
                    fh.write("the %s project\n" % TERM)
        elif setup == "patterns_valid_match_present":
            with open(pats, "w") as fh:
                fh.write(PATTERN + "\n")
            env["PRIVACY_PATTERNS"] = pats
            with open(os.path.join(root, "note.md"), "w") as fh:
                fh.write("ticket %s\n" % HIT)
        proc = subprocess.run([sys.executable, os.path.join(REPO, "tests", "privacy_scan.py"), "--root", root],
                              env=env, capture_output=True, text=True, timeout=60)
        self.assertEqual(proc.returncode, case["expected_exit"], proc.stdout + proc.stderr)
        shown = proc.stdout + proc.stderr
        for secret in (TERM, PATTERN, HIT, cfg):
            self.assertNotIn(secret, shown, "configured values and paths are never printed")
        self.assertNotIn("Traceback", shown)

    def test_regression_oracle(self):
        for case in ORACLE["cases"]:
            with self.subTest(case=case["id"], setup=case["setup"]):
                base = private_dir()
                try:
                    if case["finding"] == "F-07":
                        self.run_f07(case, base)
                    elif case["finding"] == "F-08":
                        self.run_f08(case)
                    else:
                        self.run_f09(case, base)
                finally:
                    remove(base)


if __name__ == "__main__":
    unittest.main()
