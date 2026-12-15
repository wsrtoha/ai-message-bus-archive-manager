"""Control oracle (tests/oracle/license-reason-v0.1.5-license-r2.json) for the narrow LICENSE_CANONICAL_URL reason.

Earlier oracle files stay unchanged. Every expected value comes from the JSON file. Each case builds its own
synthetic tree and runs the scanner as a subprocess with a timeout."""
import hashlib
import json
import os
import subprocess
import sys
import unittest

from harness import REPO, private_dir, remove

with open(os.path.join(REPO, "tests", "oracle", "license-reason-v0.1.5-license-r2.json"), encoding="utf-8") as _fh:
    ORACLE = json.load(_fh)
with open(os.path.join(REPO, "tests", "oracle", "license-reason-v0.1.5-license-r2-errata.json"),
          encoding="utf-8") as _fh:
    ERRATA = {c["id"]: c for c in json.load(_fh)["cases"]}


def expected(case):
    """The frozen row, with a superseding errata row applied if there is one. Frozen files are never edited."""
    row = dict(case)
    row.update(ERRATA.get(case["id"], {}).get("now", {}))
    return row

# Built by joining, so that no line of this file carries a web address for the scanner's own P-1 rule,
# the same convention the other control files use for addresses and private terms.
ADDRESS = "http" + ":" + "//www.apache.org/licenses/"
OTHER_ADDRESS = ADDRESS + "LICENSE-2.0"
MAIL = "someone" + "@" + "example.org"
PROBE = "contact %s" % MAIL
LICENSE_REASON = "LICENSE_CANONICAL_URL"
OLD_REASON = "SCANNER_REGRESSION_PROBE"
RUN_TIMEOUT = 20


def digest(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


class LicenseReasonControls(unittest.TestCase):
    """The reason is valid only for rule P-1 at path LICENSE, and only against an exact line and digest."""

    def setUp(self):
        self.scanner = os.path.join(REPO, "tests", "privacy_scan.py")

    def fresh(self, license_body):
        """A tree whose LICENSE holds the given lines, plus the path of the reviewed-findings file."""
        base = private_dir()
        self.addCleanup(remove, base)
        root = os.path.join(base, "tree")
        os.makedirs(os.path.join(root, "tests"))
        with open(os.path.join(root, "LICENSE"), "w", encoding="utf-8") as fh:
            fh.write("".join(line + "\n" for line in license_body))
        with open(os.path.join(root, "notes.md"), "w", encoding="utf-8") as fh:
            fh.write("A line with no finding in it.\n")
        return base, root, os.path.join(root, "tests", "privacy_reviewed.json")

    @staticmethod
    def entry(**over):
        e = {"rule": "P-1", "path": "LICENSE", "line": 1, "line_sha256": digest(ADDRESS),
             "reason": LICENSE_REASON}
        e.update(over)
        return e

    def write(self, reviewed, body):
        with open(reviewed, "w", encoding="utf-8") as fh:
            json.dump(body, fh, indent=1)

    def run_scanner(self, root, base):
        env = {"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "LC_ALL": "C.UTF-8"}
        try:
            proc = subprocess.run([sys.executable, "-I", self.scanner, "--root", root], env=env,
                                  capture_output=True, text=True, timeout=RUN_TIMEOUT)
        except subprocess.TimeoutExpired:
            self.fail("the scanner blocked instead of refusing an unsupported input")
        out = proc.stdout + proc.stderr
        self.assertNotIn("Traceback", out)
        self.assertNotIn(LICENSE_REASON, out, "a value from the reviewed-findings file reached the output")
        self.assertNotIn(OLD_REASON, out, "a value from the reviewed-findings file reached the output")
        self.assertNotIn(base, out, "a configured path reached the output")
        return proc.returncode, out

    def build(self, setup):
        """Return (root, base) for one case name."""
        two = [ADDRESS, "text", "text", OTHER_ADDRESS]
        if setup == "accepted_pair":
            base, root, reviewed = self.fresh(two)
            self.write(reviewed, [self.entry(),
                                  self.entry(line=4, line_sha256=digest(OTHER_ADDRESS))])
        elif setup == "other_path":
            base, root, reviewed = self.fresh([ADDRESS])
            with open(os.path.join(root, "docs.md"), "w", encoding="utf-8") as fh:
                fh.write(ADDRESS + "\n")
            self.write(reviewed, [self.entry(), self.entry(path="docs.md")])
        elif setup == "unrelated_rule":
            base, root, reviewed = self.fresh([ADDRESS])
            self.write(reviewed, [self.entry(rule="P-2")])
        elif setup == "other_line":
            base, root, reviewed = self.fresh([ADDRESS, "text"])
            self.write(reviewed, [self.entry(line=2)])
        elif setup == "changed_line":
            base, root, reviewed = self.fresh([ADDRESS])
            self.write(reviewed, [self.entry(line_sha256=digest(ADDRESS + " and more"))])
        elif setup == "absent_license":
            base, root, reviewed = self.fresh([ADDRESS])
            os.remove(os.path.join(root, "LICENSE"))
            self.write(reviewed, [self.entry()])
        elif setup == "reason_wrong_case":
            base, root, reviewed = self.fresh([ADDRESS])
            self.write(reviewed, [self.entry(reason=LICENSE_REASON.lower())])
        elif setup == "reason_unhashable":
            base, root, reviewed = self.fresh([ADDRESS])
            self.write(reviewed, [self.entry(reason=[])])
        elif setup == "private_rule":
            base, root, reviewed = self.fresh([ADDRESS])
            self.write(reviewed, [self.entry(rule="P-5")])
        elif setup == "old_reason":
            base, root, reviewed = self.fresh(["text"])
            with open(os.path.join(root, "probe.md"), "w", encoding="utf-8") as fh:
                fh.write(PROBE + "\n")
            self.write(reviewed, [{"rule": "P-2", "path": "probe.md", "line": 1,
                                   "line_sha256": digest(PROBE), "reason": OLD_REASON}])
        else:
            self.fail("unknown control setup in the oracle: %s" % setup)
        return root, base

    def test_oracle_cases(self):
        """Every frozen control, by its own expected exit code and diagnostic."""
        for frozen in ORACLE["cases"]:
            case = expected(frozen)
            with self.subTest(case=case["id"]):
                root, base = self.build(case["setup"])
                code, out = self.run_scanner(root, base)
                self.assertEqual(case["expected_exit"], code,
                                 "%s expected exit %d, got %d: %s" % (case["id"], case["expected_exit"], code, out))
                if case.get("expected_text"):
                    self.assertIn(case["expected_text"], out, case["id"])

    def test_every_frozen_case_runs(self):
        """No control is silently skipped, and every errata row names a frozen case."""
        self.assertEqual(10, len(ORACLE["cases"]))
        self.assertEqual(len({c["id"] for c in ORACLE["cases"]}), len(ORACLE["cases"]))
        self.assertTrue(set(ERRATA) <= {c["id"] for c in ORACLE["cases"]})
