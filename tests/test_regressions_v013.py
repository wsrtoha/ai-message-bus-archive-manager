"""Versioned regression oracle (tests/oracle/regressions-v0.1.3.json) for the re-review of v0.1.2.

Earlier oracle files stay unchanged. Every expected value comes from the JSON file. Every case builds its own
synthetic tree; the private values below appear only here and in temporary files, never in any output."""
import importlib
import json
import os
import subprocess
import sys
import unittest
from pathlib import Path

from harness import REPO, private_dir, remove

with open(os.path.join(REPO, "tests", "oracle", "regressions-v0.1.3.json"), encoding="utf-8") as _fh:
    ORACLE = json.load(_fh)
TERM = "zebra" + "finch"
PHRASE2, PHRASE3 = "azure heron", "azure heron song"
PATTERN, PATTERN_HIT = "QX" + "-INTERNAL-[0-9]+", "QX" + "-INTERNAL-42"
MAIL = "someone" + "@" + "example.org"
SECRETS = (TERM, PHRASE2, PHRASE3, PATTERN, PATTERN_HIT)


class RegressionsV013(unittest.TestCase):
    def setUp(self):
        self.base = private_dir()
        self._restore = []
        self.addCleanup(remove, self.base)
        self.scanner = os.path.join(REPO, "tests", "privacy_scan.py")

    def restore(self, path, mode):
        """Permissions to put back before the case directory is removed."""
        self._restore.append((path, mode))

    def p(self, *parts):
        return os.path.join(self.base, *parts)

    def write(self, rel, text, root="tree"):
        path = self.p(root, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(text)
        return path

    def run_scanner(self, root, env=None, config=None):
        e = {"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "LC_ALL": "C.UTF-8"}
        e.update(config or {})
        proc = subprocess.run([sys.executable, "-I", self.scanner, "--root", str(root)], env=e,
                              capture_output=True, text=True, timeout=120)
        out = proc.stdout + proc.stderr
        self.assertNotIn("Traceback", out)
        for secret in SECRETS:
            self.assertNotIn(secret, out, "a configured value reached the output")
        self.assertNotIn(str(self.base), out, "a configured path reached the output")
        return proc.returncode, out

    def deny(self, *terms):
        path = self.p("cfg-deny.txt")
        os.makedirs(self.p(), exist_ok=True)
        with open(path, "w", encoding="utf-8") as fh:
            fh.write("".join(t + "\n" for t in terms))
        return {"PRIVACY_DENYLIST": path}

    def patterns(self, *lines):
        path = self.p("cfg-pat.txt")
        with open(path, "w", encoding="utf-8") as fh:
            fh.write("".join(l + "\n" for l in lines))
        return {"PRIVACY_PATTERNS": path}

    def build(self, case):
        """Return (root, config environment) for one case."""
        setup = case["setup"]
        if setup == "root_nonexistent":
            return self.p("absent"), {}
        if setup == "root_regular_file":
            return self.write("plain.txt", "x\n"), {}
        if setup == "root_is_symlink":
            self.write("plain.txt", "x\n")
            link = self.p("link")
            os.symlink(self.p("tree"), link)
            return link, {}
        if setup == "root_unreadable":
            self.write("plain.txt", "x\n")
            os.chmod(self.p("tree"), 0o000)
            self.restore(self.p("tree"), 0o700)
            return self.p("tree"), {}
        if setup == "nested_dir_unreadable_with_hit":
            self.write("plain.txt", "nothing\n")
            self.write("sub/hidden.md", "contact %s\n" % MAIL)
            os.chmod(self.p("tree", "sub"), 0o000)
            self.restore(self.p("tree", "sub"), 0o700)
            return self.p("tree"), {}
        if setup == "file_unreadable":
            self.write("plain.txt", "nothing\n")
            target = self.write("locked.md", "plain\n")
            os.chmod(target, 0o000)
            self.restore(target, 0o600)
            return self.p("tree"), {}
        if setup == "only_file_unreadable":
            target = self.write("locked.md", "plain\n")
            os.chmod(target, 0o000)
            self.restore(target, 0o600)
            return self.p("tree"), {}
        if setup == "root_empty":
            os.makedirs(self.p("tree"))
            return self.p("tree"), {}
        if setup == "git_tracked_path_missing":
            self.write("plain.txt", "nothing\n")
            self.write("gone.md", "plain\n")
            root = self.p("tree")
            who = "t" + "@" + "example.invalid"        # assembled so this file does not match rule P-2
            env = {"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "HOME": self.base,
                   "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": who,
                   "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": who}
            subprocess.run(["git", "init", "-q", root], env=env, check=True, capture_output=True)
            subprocess.run(["git", "-C", root, "add", "-A"], env=env, check=True, capture_output=True)
            os.unlink(self.p("tree", "gone.md"))
            return root, {}
        if setup == "clean_tree":
            self.write("plain.txt", "nothing here\n")
            return self.p("tree"), {}
        if setup == "tree_with_one_hit":
            self.write("plain.txt", "contact %s\n" % MAIL)
            return self.p("tree"), {}
        if setup == "symlink_name_carries_private_term":
            self.write("plain.txt", "nothing\n")
            os.symlink("plain.txt", self.p("tree", TERM + ".lnk"))
            return self.p("tree"), self.deny(TERM)
        if setup.startswith("text_"):
            text = {"text_arabic_indic_quad": "address " + ".".join(["١", "٢", "٣", "٤"]),
                    "text_mixed_digit_quad": "address " + ".".join(["١", "2", "3", "4"]),
                    "text_documentation_range": "address " + ".".join(["198", "51", "100", "7"]),
                    "text_out_of_range": "address " + ".".join(["999", "1", "2", "3"]),
                    "text_leading_zero": "address " + ".".join(["010", "1", "2", "3"])}[setup]
            self.write("plain.txt", text + "\n")
            return self.p("tree"), {}
        if setup.startswith("deny_") or setup.startswith("patterns_"):
            bodies = {"deny_numeric_only": (["1234567"], "value 1234567 here"),
                      "deny_punctuation": (["alpha_beta!"], "alpha_beta! here"),
                      "deny_four_words": (["one two three four"], "one two three four"),
                      "deny_two_words_double_space": ([PHRASE2], "the azure  heron appeared"),
                      "deny_one_word_present": ([TERM], "the %s project" % TERM),
                      "deny_three_words_present": ([PHRASE3], "an %s was heard" % PHRASE3),
                      "deny_mixed_usable_and_not": ([TERM, "1234567"], "nothing"),
                      "patterns_repetition_overflow": (["a{4294967296}"], "nothing"),
                      "patterns_malformed": (["(["], "nothing")}[setup]
            entries, text = bodies
            self.write("plain.txt", text + "\n")
            cfg = self.patterns(*entries) if setup.startswith("patterns_") else self.deny(*entries)
            return self.p("tree"), cfg
        if setup == "private_term_in_filename":
            self.write(TERM + ".txt", "plain\n")
            return self.p("tree"), self.deny(TERM)
        if setup == "private_term_in_content":
            self.write("public.md", "the %s project\n" % TERM)
            return self.p("tree"), self.deny(TERM)
        if setup == "private_pattern_in_filename":
            self.write("note-%s.txt" % PATTERN_HIT, "plain\n")
            return self.p("tree"), self.patterns(PATTERN)
        if setup == "private_term_in_path_and_content":
            self.write("%s/inner.md" % TERM, "the %s project\n" % TERM)
            return self.p("tree"), self.deny(TERM)
        if setup == "reviewed_entry_with_private_rule":
            self.write("public.md", "the %s project\n" % TERM)
            self.write("tests/privacy_reviewed.json", json.dumps(
                [{"rule": "P-5", "path": "public.md", "line": 1, "line_sha256": "0" * 64,
                  "reason": "SCANNER_REGRESSION_PROBE"}]))
            return self.p("tree"), self.deny(TERM)
        raise KeyError(setup)

    def test_regression_oracle(self):
        if os.geteuid() == 0:
            self.skipTest("the permission cases need an unprivileged user; the acceptance run records them")
        sys.path.insert(0, os.path.join(REPO, "tests"))
        scanner = importlib.import_module("privacy_scan")
        for case in ORACLE["cases"]:
            with self.subTest(case=case["id"], setup=case["setup"]):
                self.base = private_dir()
                self._restore = []
                try:
                    root, cfg = self.build(case)
                    code, out = self.run_scanner(root, config=cfg)
                    self.assertEqual(code, case["expected_exit"], (case["id"], out))
                    if "rules" in case:
                        with open(os.path.join(root, "plain.txt"), encoding="utf-8") as fh:
                            text = fh.read().strip()
                        got = [r for r in scanner.check_text(text, set(), []) if r == "P-3"]
                        self.assertEqual(got, case["rules"], case["id"])
                finally:
                    for path, mode in self._restore:
                        try:
                            os.chmod(path, mode)
                        except OSError:
                            pass
                    remove(self.base)


if __name__ == "__main__":
    unittest.main()
