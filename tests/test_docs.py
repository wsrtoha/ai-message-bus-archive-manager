"""The README diagram is the committed source, byte for byte."""
import os
import re
import unittest

from harness import REPO


class Docs(unittest.TestCase):
    def test_readme_mermaid_equals_source(self):
        with open(os.path.join(REPO, "README.md"), encoding="utf-8") as fh:
            readme = fh.read()
        with open(os.path.join(REPO, "architecture", "components.mmd"), encoding="utf-8") as fh:
            source = fh.read()
        blocks = re.findall(r"```mermaid\n(.*?)```", readme, re.S)
        self.assertEqual(blocks, [source])

    def test_no_em_dash_in_public_text(self):
        for root, dirs, files in os.walk(REPO):
            dirs[:] = [d for d in dirs if d not in (".git", "__pycache__", "corpus")]
            for name in files:
                if name.endswith((".md", ".py", ".mmd", ".yml", ".json")):
                    with open(os.path.join(root, name), encoding="utf-8") as fh:
                        self.assertNotIn(chr(0x2014), fh.read(), name)


if __name__ == "__main__":
    unittest.main()
