"""Frozen literal classification oracle (tests/oracle/classification.json) against the real CLI."""
import json
import os
import unittest

from harness import REPO, cli_json, encode, from_row, private_dir, remove, snapshot_digest, write_source

with open(os.path.join(REPO, "tests", "oracle", "classification.json"), encoding="utf-8") as _fh:
    ORACLE = json.load(_fh)


class ClassificationOracle(unittest.TestCase):
    def test_every_case(self):
        for case in ORACLE["cases"]:
            with self.subTest(case=case["id"]):
                base = private_dir()
                try:
                    src = write_source(os.path.join(base, "src"), [from_row(r) for r in case["messages"]])
                    before = snapshot_digest(src)
                    code, out, err = cli_json("plan", "--source", src)
                    self.assertEqual((code, err), (0, b""), out)
                    self.assertEqual(out["eligible"], case["expected"]["eligible"])
                    self.assertEqual(out["retained"], case["expected"]["retained"])
                    threads = {r[1] for r in case["messages"]}
                    self.assertEqual(out["counts"]["threads"], len(threads))
                    chosen = [r for r in case["messages"] if r[1] in set(out["eligible"])]
                    self.assertEqual(out["counts"]["messages_selected"], len(chosen))
                    self.assertEqual(out["bytes_selected"], sum(len(encode(from_row(r))) for r in chosen))
                    self.assertEqual(snapshot_digest(src), before)
                finally:
                    remove(base)

    def test_every_reason_has_isolated_positive_and_negative(self):
        reasons = set()
        for case in ORACLE["cases"]:
            for t in case["expected"]["retained"]:
                reasons.update(t["reasons"])
        self.assertEqual(len(reasons), 14)
        self.assertTrue(any(c["expected"]["eligible"] and not c["expected"]["retained"] for c in ORACLE["cases"]))


if __name__ == "__main__":
    unittest.main()
