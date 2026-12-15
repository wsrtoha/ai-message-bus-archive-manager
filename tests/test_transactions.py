"""Real-process interruption and concurrency (acceptance rows A19, A20).

A separate driver process runs the same transaction functions as the CLI and pauses at a named boundary.
The test then sends SIGKILL to that exact child (A19), or runs a competing CLI process (A20)."""
import json
import os
import signal
import time
import unittest

from harness import cli, complete_thread, driver, message, private_dir, remove, snapshot_digest, write_source

ARCHIVE_BOUNDARIES = ("lock_acquired", "source_loaded", "stage_created", "data_file_written", "stage_files_written",
                      "stage_synced", "stage_verified", "source_rechecked", "before_promotion", "promoted",
                      "workspace_synced")
RESTORE_BOUNDARIES = ("lock_acquired", "bundle_verified", "stage_created", "data_file_written", "stage_files_written",
                      "stage_synced", "stage_verified", "before_promotion", "promoted", "workspace_synced")
AFTER_PROMOTION = ("promoted", "workspace_synced")
STAGED = ("stage_created", "data_file_written", "stage_files_written", "stage_synced", "stage_verified",
          "source_rechecked", "before_promotion")


def wait_for(path, proc, timeout=60):
    end = time.time() + timeout
    while not os.path.exists(path):
        if proc.poll() is not None:
            raise AssertionError("driver exited early: %r" % (proc.communicate(),))
        if time.time() > end:
            raise AssertionError("boundary not reached")
        time.sleep(0.01)


class Interruption(unittest.TestCase):
    def setUp(self):
        self.base = private_dir()
        self.addCleanup(remove, self.base)
        self.src = write_source(os.path.join(self.base, "src"), complete_thread("T000001", 1, 1)
                                + complete_thread("T000002", 11, 11)
                                + [message("M000021", "T000003", 30, "REQUEST", "east", "west")])

    def kill_at(self, boundary, argv, tag):
        marker, release = (os.path.join(self.base, "%s.%s" % (tag, s)) for s in ("marker", "release"))
        proc = driver("txn_driver.py", "pause", boundary, marker, release, "--", *argv)
        try:
            wait_for(marker, proc)
            with open(marker) as fh:
                child = int(fh.read())
            self.assertEqual(child, proc.pid, "the paused process is the driver child itself")
            os.kill(proc.pid, signal.SIGKILL)
            proc.communicate(timeout=60)
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.communicate()
        self.assertEqual(proc.returncode, -signal.SIGKILL, "REAL_PROCESS: child %d killed at %s" % (child, boundary))

    def test_archive_sigkill_at_every_boundary(self):
        before = snapshot_digest(self.src)
        for boundary in ARCHIVE_BOUNDARIES:
            with self.subTest(boundary=boundary):
                ws = os.path.join(self.base, "ws-" + boundary)
                os.mkdir(ws, 0o700)
                self.kill_at(boundary, ["archive", "--source", self.src, "--workspace", ws], "a-" + boundary)
                self.assertEqual(snapshot_digest(self.src), before, "source untouched")
                entries = sorted(os.listdir(ws))
                finals = [e for e in entries if e.startswith("bundle-")]
                stages = [e for e in entries if e.startswith(".stage-")]
                self.assertIn(".archive.lock", entries)
                if boundary in AFTER_PROMOTION:
                    self.assertEqual((len(finals), stages), (1, []), "complete final object after promotion")
                    code, out, _ = cli("verify", "--bundle", os.path.join(ws, finals[0]))
                    self.assertEqual(code, 0, out)
                else:
                    self.assertEqual(finals, [], "no final object before promotion")
                    self.assertEqual(len(stages), 1 if boundary in STAGED else 0)
                orphan = {s: snapshot_digest(os.path.join(ws, s)) for s in stages}
                code, out, err = cli("archive", "--source", self.src, "--workspace", ws)
                self.assertEqual((code, err), (0, b""), out)
                self.assertEqual(json.loads(out)["result"], "EXISTING" if finals else "CREATED")
                for s, digest in orphan.items():
                    self.assertEqual(snapshot_digest(os.path.join(ws, s)), digest, "orphan stage left isolated")

    def test_restore_sigkill_at_every_boundary(self):
        ws = os.path.join(self.base, "ws")
        os.mkdir(ws, 0o700)
        code, out, _ = cli("archive", "--source", self.src, "--workspace", ws)
        bundle = os.path.join(ws, "bundle-" + json.loads(out)["bundle_id"])
        frozen = snapshot_digest(bundle)
        for boundary in RESTORE_BOUNDARIES:
            with self.subTest(boundary=boundary):
                rws = os.path.join(self.base, "rws-" + boundary)
                os.mkdir(rws, 0o700)
                argv = ["restore", "--bundle", bundle, "--workspace", rws, "--target", "out"]
                self.kill_at(boundary, argv, "r-" + boundary)
                self.assertEqual(snapshot_digest(bundle), frozen, "bundle untouched")
                entries = os.listdir(rws)
                if boundary in AFTER_PROMOTION:
                    self.assertIn("out", entries)
                    self.assertEqual(len(os.listdir(os.path.join(rws, "out"))), 8)
                    self.assertEqual(cli(*argv)[0], 3, "existing target refused")
                else:
                    self.assertNotIn("out", entries)
                    code, out, err = cli(*argv)
                    self.assertEqual((code, err), (0, b""), out)
                    self.assertEqual(json.loads(out)["result"], "RESTORED")


class PathIdentity(unittest.TestCase):
    def test_workspace_replaced_before_promotion_is_detected(self):
        """Author-found D-2: the workspace path must still name the opened directory at promotion."""
        base = private_dir()
        self.addCleanup(remove, base)
        src = write_source(os.path.join(base, "src"), complete_thread("T000001", 1, 1))
        ws = os.path.join(base, "ws")
        os.mkdir(ws, 0o700)
        proc = driver("txn_driver.py", "swapws", ws, "--", "archive", "--source", src, "--workspace", ws)
        out, err = proc.communicate(timeout=60)
        rep = json.loads(out)
        self.assertEqual((rep["exit"], json.loads(rep["stdout"])), (3, {"error": {"code": "SNAPSHOT_CHANGED",
                                                                                   "detail_code": "DRIFT"}}), err)
        self.assertEqual(os.listdir(ws), [], "nothing published at the new path")
        moved = sorted(os.listdir(ws + ".moved"))
        self.assertEqual(moved, [".archive.lock"], "owned stage removed, nothing promoted")


class Concurrency(unittest.TestCase):
    def test_two_writers_one_wins_other_busy(self):
        base = private_dir()
        self.addCleanup(remove, base)
        src = write_source(os.path.join(base, "src"), complete_thread("T000001", 1, 1))
        ws, other = os.path.join(base, "ws"), os.path.join(base, "other")
        os.mkdir(ws, 0o700)
        os.mkdir(other, 0o700)
        marker, release = os.path.join(base, "m"), os.path.join(base, "r")
        proc = driver("txn_driver.py", "pause", "stage_created", marker, release, "--",
                      "archive", "--source", src, "--workspace", ws)
        try:
            wait_for(marker, proc)
            code, out, err = cli("archive", "--source", src, "--workspace", ws)
            self.assertEqual((code, json.loads(out), err),
                             (3, {"error": {"code": "BUSY", "detail_code": "LOCK_HELD"}}, b""))
            code, out, _ = cli("restore", "--bundle", os.path.join(base, "bundle-" + "0" * 64), "--workspace", ws,
                               "--target", "x")
            self.assertNotEqual(code, 0)
            code, out, _ = cli("archive", "--source", src, "--workspace", other)
            self.assertEqual((code, json.loads(out)["result"]), (0, "CREATED"), "a different workspace is independent")
            open(release, "w").close()
            out, _ = proc.communicate(timeout=60)
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.communicate()
        rep = json.loads(out)
        self.assertEqual((rep["exit"], json.loads(rep["stdout"])["result"]), (0, "CREATED"))
        finals = sorted(e for e in os.listdir(ws) if not e.startswith(".archive"))
        self.assertEqual(len(finals), 1, "one complete object, no mixed output")
        self.assertEqual(sorted(os.listdir(other)), sorted(os.listdir(ws)))


if __name__ == "__main__":
    unittest.main()
