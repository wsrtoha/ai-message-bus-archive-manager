"""Versioned regression oracle (tests/oracle/regressions-v0.1.4.json) for the re-review of v0.1.3.

Earlier oracle files stay unchanged. Every expected value comes from the JSON file. Every case builds its own
synthetic tree. Each scanner run has a short timeout: a case that blocks is a failure, not a hung suite."""
import hashlib
import json
import os
import subprocess
import sys
import unittest
from pathlib import Path

from harness import REPO, private_dir, remove

with open(os.path.join(REPO, "tests", "oracle", "regressions-v0.1.4.json"), encoding="utf-8") as _fh:
    ORACLE = json.load(_fh)

MAIL = "someone" + "@" + "example.org"
TERM = "zebra" + "finch"
DIGEST = hashlib.sha256(b"contact " + MAIL.encode()).hexdigest()
RUN_TIMEOUT = 20


class RegressionsV014(unittest.TestCase):
    """F-14 non-regular files, F-15 the reviewed-findings schema."""

    def setUp(self):
        self.base = private_dir()
        self._restore = []
        self.addCleanup(remove, self.base)
        self.scanner = os.path.join(REPO, "tests", "privacy_scan.py")
        self.tree = self.p("tree")
        os.makedirs(self.tree, exist_ok=True)

    def p(self, *parts):
        return os.path.join(self.base, *parts)

    def write(self, rel, text, root="tree"):
        path = self.p(root, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(text)
        return path

    def plain(self):
        """One ordinary file so the tree is never empty."""
        return self.write("plain.md", "ordinary text\n")

    def hit(self):
        """One file that produces exactly one finding."""
        return self.write("hit.md", "contact %s\n" % MAIL)

    def fifo(self, path):
        os.mkfifo(path)
        return path

    def reviewed(self, body):
        """Write the reviewed-findings file as raw text, so invalid JSON can be tested too."""
        path = self.p("tree", "tests", "privacy_reviewed.json")
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(body)
        return path

    @staticmethod
    def entry(**over):
        e = {"rule": "P-2", "path": "hit.md", "line": 1, "line_sha256": DIGEST,
             "reason": "SCANNER_REGRESSION_PROBE"}
        e.update(over)
        return e

    def run_scanner(self, root, config=None):
        env = {"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "LC_ALL": "C.UTF-8"}
        env.update(config or {})
        try:
            proc = subprocess.run([sys.executable, "-I", self.scanner, "--root", str(root)], env=env,
                                  capture_output=True, text=True, timeout=RUN_TIMEOUT)
        except subprocess.TimeoutExpired:
            self.fail("the scanner blocked instead of refusing an unsupported input")
        out = proc.stdout + proc.stderr
        self.assertNotIn("Traceback", out)
        self.assertNotIn(TERM, out)
        self.assertNotIn(str(self.base), out, "a configured path reached the output")
        return proc.returncode, out

    def git_tree(self):
        """A real git work tree, so the tracked-path branch of the scanner is exercised."""
        env = {"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "HOME": self.base,
               "GIT_CONFIG_GLOBAL": os.path.join(self.base, "gitconfig"),
               "GIT_CONFIG_NOSYSTEM": "1"}
        for args in (["init", "-q"], ["add", "-A"],
                     ["-c", "user.name=t", "-c", "user.email=t@invalid", "commit", "-qm", "f"]):
            subprocess.run(["git", "-C", self.tree] + args, env=env, check=True,
                           capture_output=True, timeout=RUN_TIMEOUT)

    def build(self, setup):
        """Return (root, configuration environment) for one case."""
        if setup == "fifo_in_root":
            self.plain()
            self.fifo(self.p("tree", "pipe"))
            return self.tree, {}
        if setup == "fifo_in_subdir":
            self.plain()
            os.makedirs(self.p("tree", "sub"), exist_ok=True)
            self.fifo(self.p("tree", "sub", "pipe"))
            return self.tree, {}
        if setup == "fifo_plus_hit_elsewhere":
            self.hit()
            self.fifo(self.p("tree", "pipe"))
            return self.tree, {}
        if setup == "fifo_as_denylist":
            self.plain()
            return self.tree, {"PRIVACY_DENYLIST": self.fifo(self.p("deny.fifo"))}
        if setup == "fifo_as_patterns":
            self.plain()
            return self.tree, {"PRIVACY_PATTERNS": self.fifo(self.p("pat.fifo"))}
        if setup == "fifo_as_reviewed":
            self.plain()
            os.makedirs(self.p("tree", "tests"), exist_ok=True)
            self.fifo(self.p("tree", "tests", "privacy_reviewed.json"))
            return self.tree, {}
        if setup == "symlink_to_fifo_in_root":
            self.plain()
            self.fifo(self.p("pipe"))
            os.symlink(self.p("pipe"), self.p("tree", "link"))
            return self.tree, {}
        if setup == "symlink_to_regular_in_root":
            self.plain()
            os.symlink(self.p("tree", "plain.md"), self.p("tree", "link"))
            return self.tree, {}
        if setup == "dir_as_denylist":
            self.plain()
            return self.tree, {"PRIVACY_DENYLIST": self.base}
        if setup == "dir_as_patterns":
            self.plain()
            return self.tree, {"PRIVACY_PATTERNS": self.base}
        if setup == "symlink_denylist_to_fifo":
            self.plain()
            self.fifo(self.p("real.fifo"))
            os.symlink(self.p("real.fifo"), self.p("deny.link"))
            return self.tree, {"PRIVACY_DENYLIST": self.p("deny.link")}
        if setup == "oversize_denylist":
            self.plain()
            path = self.p("big.txt")
            with open(path, "w", encoding="utf-8") as fh:
                fh.write("term\n" * 300000)
            return self.tree, {"PRIVACY_DENYLIST": path}
        if setup == "git_tracked_fifo":
            self.plain()
            self.write("tracked.md", "ordinary\n")
            self.git_tree()
            os.remove(self.p("tree", "tracked.md"))
            self.fifo(self.p("tree", "tracked.md"))
            return self.tree, {}
        if setup == "git_tracked_symlink":
            self.plain()
            os.symlink("plain.md", self.p("tree", "tracked_link"))
            self.git_tree()
            return self.tree, {}

        bodies = {
            "reviewed_top_level_object": "{}",
            "reviewed_top_level_null": "null",
            "reviewed_top_level_number": "7",
            "reviewed_top_level_string": '"entries"',
            "reviewed_entry_not_object": '["nope"]',
            "reviewed_not_json": "{",
            "reviewed_empty_list": "[]",
        }
        if setup in bodies:
            self.plain()
            self.reviewed(bodies[setup])
            return self.tree, {}
        overrides = {
            "reviewed_line_list": {"line": []},
            "reviewed_line_string": {"line": "1"},
            "reviewed_line_bool": {"line": True},
            "reviewed_line_negative": {"line": -1},
            "reviewed_line_float": {"line": 1.5},
            "reviewed_rule_unknown": {"rule": "P-99"},
            "reviewed_rule_not_string": {"rule": 2},
            "reviewed_path_not_string": {"path": 5},
            "reviewed_path_absolute": {"path": "/etc/passwd"},
            "reviewed_path_parent_escape": {"path": "../outside.md"},
            "reviewed_digest_not_hex": {"line_sha256": "x" * 64},
            "reviewed_digest_uppercase": {"line_sha256": DIGEST.upper()},
            "reviewed_reason_unknown": {"reason": "BECAUSE"},
            "reviewed_private_rule": {"rule": "P-5"},
        }
        if setup in overrides:
            self.hit()
            self.reviewed(json.dumps([self.entry(**overrides[setup])]))
            return self.tree, {}
        if setup == "reviewed_missing_field":
            self.hit()
            e = self.entry()
            del e["reason"]
            self.reviewed(json.dumps([e]))
            return self.tree, {}
        if setup == "reviewed_extra_field":
            self.hit()
            self.reviewed(json.dumps([self.entry(extra=1)]))
            return self.tree, {}
        if setup == "reviewed_duplicate_entry":
            self.hit()
            self.reviewed(json.dumps([self.entry(), self.entry()]))
            return self.tree, {}
        if setup == "reviewed_valid_pinned_entry":
            self.hit()
            self.reviewed(json.dumps([self.entry()]))
            return self.tree, {}
        if setup == "reviewed_valid_entry_stale":
            self.plain()
            self.reviewed(json.dumps([self.entry()]))
            return self.tree, {}
        if setup == "reviewed_absent":
            self.plain()
            return self.tree, {}
        raise AssertionError("unknown setup %r" % setup)

    def test_oracle_cases(self):
        """Every frozen case, each in its own directory, each with its own timeout."""
        if os.geteuid() == 0:
            self.skipTest("the named-pipe and ownership cases need an unprivileged user")
        for case in ORACLE["cases"]:
            with self.subTest(case=case["id"], finding=case["finding"], setup=case["setup"]):
                self.setUp_case()
                root, config = self.build(case["setup"])
                code, out = self.run_scanner(root, config)
                self.assertEqual(code, case["expected_exit"],
                                 "%s (%s): %s\n%s" % (case["id"], case["setup"], case["note"], out))

    def setUp_case(self):
        """A fresh tree for the next case inside the same test method."""
        self.base = private_dir()
        self.addCleanup(remove, self.base)
        self.tree = self.p("tree")
        os.makedirs(self.tree, exist_ok=True)

    def test_every_frozen_case_runs(self):
        """The oracle and this file stay in step."""
        self.assertEqual(len(ORACLE["cases"]), 41)
        self.assertEqual(sorted(c["id"] for c in ORACLE["cases"]),
                         sorted("R%d" % n for n in range(301, 342)))
        for case in ORACLE["cases"]:
            self.assertIn(case["finding"], ("F-14", "F-15"))
            self.assertIn(case["expected_exit"], (0, 1, 2, 3))

    def test_reviewed_contract_is_documented(self):
        """SECURITY.md states the reviewed-findings contract the schema enforces."""
        text = Path(REPO, "SECURITY.md").read_text(encoding="utf-8")
        self.assertIn("reviewed-findings file", text)
