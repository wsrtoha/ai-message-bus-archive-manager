"""Versioned regression oracle (tests/oracle/regressions-v0.1.5.json) for the re-review of v0.1.4.

Earlier oracle files stay unchanged. Every expected value comes from the JSON file. Each case builds its own
synthetic tree and runs the scanner as a subprocess with a timeout."""
import hashlib
import json
import os
import subprocess
import sys
import unittest

from harness import REPO, private_dir, remove

with open(os.path.join(REPO, "tests", "oracle", "regressions-v0.1.5.json"), encoding="utf-8") as _fh:
    ORACLE = json.load(_fh)

MAIL = "someone" + "@" + "example.org"
TERM = "zebra" + "finch"
LINE = "contact %s" % MAIL
DIGEST = hashlib.sha256(LINE.encode("utf-8")).hexdigest()
OTHER = hashlib.sha256(b"a line that is not in the tree").hexdigest()
VALID_REASON = "SCANNER_REGRESSION_PROBE"
RUN_TIMEOUT = 20


class RegressionsV015(unittest.TestCase):
    """F-16: every field of the reviewed-findings file is checked for type before it is used."""

    def setUp(self):
        self.scanner = os.path.join(REPO, "tests", "privacy_scan.py")

    def fresh(self):
        """A tree holding exactly one finding, plus the path of the reviewed-findings file."""
        base = private_dir()
        self.addCleanup(remove, base)
        root = os.path.join(base, "tree")
        os.makedirs(os.path.join(root, "tests"))
        with open(os.path.join(root, "hit.md"), "w", encoding="utf-8") as fh:
            fh.write(LINE + "\n")
        return base, root, os.path.join(root, "tests", "privacy_reviewed.json")

    @staticmethod
    def entry(**over):
        e = {"rule": "P-2", "path": "hit.md", "line": 1, "line_sha256": DIGEST, "reason": VALID_REASON}
        e.update(over)
        return e

    def run_scanner(self, root, base):
        env = {"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "LC_ALL": "C.UTF-8"}
        try:
            proc = subprocess.run([sys.executable, "-I", self.scanner, "--root", root], env=env,
                                  capture_output=True, text=True, timeout=RUN_TIMEOUT)
        except subprocess.TimeoutExpired:
            self.fail("the scanner blocked instead of refusing an unsupported input")
        out = proc.stdout + proc.stderr
        self.assertNotIn("Traceback", out)
        self.assertNotIn(TERM, out)
        self.assertNotIn(base, out, "a configured path reached the output")
        self.assertNotIn(VALID_REASON, out, "a value from the reviewed-findings file reached the output")
        return proc.returncode, out

    def build(self, setup):
        base, root, reviewed = self.fresh()
        bodies = {
            "reason_list": [self.entry(reason=[])],
            "reason_dict": [self.entry(reason={})],
            "reason_null": [self.entry(reason=None)],
            "reason_number": [self.entry(reason=7)],
            "reason_bool": [self.entry(reason=True)],
            "reason_unknown_string": [self.entry(reason="BECAUSE")],
            "reason_wrong_case": [self.entry(reason=VALID_REASON.lower())],
            "reason_valid_stale": [self.entry(line_sha256=OTHER)],
            "reason_valid_accepted": [self.entry()],
            "reviewed_empty_baseline": [],
            "rule_list": [self.entry(rule=[])],
            "rule_dict": [self.entry(rule={})],
            "path_list": [self.entry(path=[])],
            "path_dict": [self.entry(path={})],
            "line_dict": [self.entry(line={})],
            "digest_list": [self.entry(line_sha256=[])],
            "digest_dict": [self.entry(line_sha256={})],
        }
        if setup not in bodies:
            raise AssertionError("unknown setup %r" % setup)
        with open(reviewed, "w", encoding="utf-8") as fh:
            json.dump(bodies[setup], fh)
        return base, root

    def test_oracle_cases(self):
        """Every frozen case, each in its own directory."""
        if os.geteuid() == 0:
            self.skipTest("the reviewed-findings cases run as an unprivileged user")
        for case in ORACLE["cases"]:
            with self.subTest(case=case["id"], finding=case["finding"], setup=case["setup"]):
                base, root = self.build(case["setup"])
                code, out = self.run_scanner(root, base)
                self.assertEqual(code, case["expected_exit"],
                                 "%s (%s): %s\n%s" % (case["id"], case["setup"], case["note"], out))

    def test_every_frozen_case_runs(self):
        """The oracle and this file stay in step."""
        self.assertEqual(len(ORACLE["cases"]), 17)
        self.assertEqual(sorted(c["id"] for c in ORACLE["cases"]),
                         sorted("R%d" % n for n in range(401, 418)))
        for case in ORACLE["cases"]:
            self.assertIn(case["finding"], ("F-16", "F-16-sweep"))
            self.assertIn(case["expected_exit"], (0, 1, 2, 3))

    def test_every_field_is_typed_before_use(self):
        """No field of a reviewed entry reaches a comparison before its type is checked."""
        import privacy_scan

        for field in ("rule", "path", "line", "line_sha256", "reason"):
            with self.subTest(field=field):
                base = private_dir()
                self.addCleanup(remove, base)
                root = os.path.join(base, "tree")
                os.makedirs(os.path.join(root, "tests"))
                with open(os.path.join(root, "tests", "privacy_reviewed.json"), "w",
                          encoding="utf-8") as fh:
                    json.dump([self.entry(**{field: []})], fh)
                with self.assertRaises(privacy_scan.ConfigError):
                    privacy_scan.reviewed_entries(root)
