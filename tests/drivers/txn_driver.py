#!/usr/bin/env python3
"""Test-only driver. It runs the same command functions as the shipped CLI in its own process and adds
synchronization or fault injection at named transaction boundaries. The shipped CLI has no such switch.

Usage: txn_driver.py MODE [MODE ARGS] -- COMMAND ARGS
  pause BOUNDARY MARKER RELEASE   at the first BOUNDARY: create MARKER, then wait until RELEASE exists
  errno NAME                      renameat2 reports errno NAME (ENOSYS, EINVAL, EXDEV, EOPNOTSUPP, EEXIST, ENOTEMPTY)
  nosymbol                        the renameat2 lookup fails as if the symbol were missing
  fsync_before                    the first fsync fails (before promotion)
  fsync_after                     the workspace fsync after promotion fails
  late_dir                        an empty directory appears at the final name just before promotion
  mutate FILE                     at "source_loaded", append a space to FILE
  addfile DIR                     at "source_loaded", create DIR/M999999.json
  swapws DIR                      at "before_promotion", rename the workspace DIR away and put an empty
                                  private directory at its path
  stageopen                       opening a newly created .stage-* directory fails with EIO
  fdleak KIND COUNT               run the command COUNT times with an injected EIO (KIND: lock_fchmod, lock_fstat,
                                  any_fstat) and report descriptor counts, umask and lock identity around each call
  opencount                       count opened message files (audit hook) and report the number
Prints one JSON line: {"exit": int, "stdout": str, "renames": int, "opened": int, "pid": int}.
"""
import ctypes
import errno
import json
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from archive_lab import cli, fsops  # noqa: E402

state = {"renames": 0, "opened": 0}


def main():
    sep = sys.argv.index("--")
    mode, margs, args = sys.argv[1], sys.argv[2:sep], sys.argv[sep + 1:]
    real_rename, real_replace = os.rename, os.replace

    def counting(*a, **k):
        state["renames"] += 1
        return real_rename(*a, **k)

    def counting_replace(*a, **k):
        state["renames"] += 1
        return real_replace(*a, **k)
    os.rename, os.replace = counting, counting_replace

    if mode == "pause":
        target, marker, release = margs
        fired = []

        def hook(name):
            if name == target and not fired:
                fired.append(name)
                with open(marker + ".tmp", "w") as fh:
                    fh.write(str(os.getpid()))
                real_rename(marker + ".tmp", marker)      # the marker appears complete or not at all
                while not os.path.exists(release):
                    time.sleep(0.01)
        fsops._test_hook = hook
    elif mode == "errno":
        code = getattr(errno, margs[0])

        def fake():
            def fn(*_a):
                ctypes.set_errno(code)
                return -1
            return fn
        fsops._load_renameat2 = fake
    elif mode == "nosymbol":
        def missing():
            raise AttributeError("renameat2")
        fsops._load_renameat2 = missing
    elif mode == "fsync_before":
        def failing(_fd):
            raise OSError(errno.EIO, "injected")
        fsops._fsync = failing
    elif mode == "fsync_after":
        real = os.fsync
        seen = []

        def hook(name):
            if name == "promoted":
                seen.append(name)

        def maybe(fd):
            if seen:
                raise OSError(errno.EIO, "injected")
            return real(fd)
        fsops._test_hook = hook
        fsops._fsync = maybe
    elif mode == "late_dir":
        original = fsops.Stage.promote

        def promote(self, final, ws_path):
            os.mkdir(final, 0o700, dir_fd=self.ws_fd)
            return original(self, final, ws_path)
        fsops.Stage.promote = promote
    elif mode in ("mutate", "addfile"):
        def hook(name):
            if name == "source_loaded":
                if mode == "mutate":
                    with open(margs[0], "ab") as fh:
                        fh.write(b" ")
                else:
                    with open(os.path.join(margs[0], "M999999.json"), "wb") as fh:
                        fh.write(b"{}")
        fsops._test_hook = hook
    elif mode == "swapws":
        def hook(name):
            if name == "before_promotion":
                os.rename(margs[0], margs[0] + ".moved")
                os.mkdir(margs[0], 0o700)
        fsops._test_hook = hook
    elif mode == "stageopen":
        real_open = os.open

        def failing_open(path, *a, **k):
            if isinstance(path, str) and path.startswith(".stage-"):
                raise OSError(errno.EIO, "injected")
            return real_open(path, *a, **k)
        os.open = failing_open
    elif mode == "fdleak":
        kind, count = margs[0], int(margs[1])
        real_fchmod, real_fstat = os.fchmod, os.fstat

        def is_lock(fd):
            try:
                return os.readlink("/proc/self/fd/%d" % fd).endswith(".archive.lock")
            except OSError:
                return False

        def fchmod(fd, m):
            if kind == "lock_fchmod" and is_lock(fd):
                raise OSError(errno.EIO, "injected")
            return real_fchmod(fd, m)

        def fstat(fd):
            if kind == "any_fstat" or (kind == "lock_fstat" and is_lock(fd)):
                raise OSError(errno.EIO, "injected")
            return real_fstat(fd)
        ws = args[args.index("--workspace") + 1]
        lock = os.path.join(ws, ".archive.lock")
        calls = []
        for _ in range(count):
            if kind == "lock_fchmod" and os.path.exists(lock):
                os.unlink(lock)                 # every repetition starts with a missing lock, as the case names
            before = len(os.listdir("/proc/self/fd"))
            mask = os.umask(0o022)
            os.umask(mask)
            st = os.stat(lock) if os.path.exists(lock) else None
            os.fchmod, os.fstat = fchmod, fstat
            try:
                code, out = cli.run(args)
            finally:
                os.fchmod, os.fstat = real_fchmod, real_fstat
            after_mask = os.umask(0o022)
            os.umask(after_mask)
            st2 = os.stat(lock) if os.path.exists(lock) else None
            calls.append({"exit": code, "stdout": out.decode("ascii"), "fds_before": before,
                          "fds_after": len(os.listdir("/proc/self/fd")), "umask_kept": mask == after_mask,
                          "lock_kept": st is None or (st2 is not None and (st.st_ino, st.st_size, st.st_mode) ==
                                                      (st2.st_ino, st2.st_size, st2.st_mode)),
                          "entries": sorted(os.listdir(ws))})
        print(json.dumps({"calls": calls}))
        return
    elif mode == "opencount":
        import re
        pat = re.compile(r"M[0-9]{6}\.json$")

        def audit(event, a):
            if event == "open" and isinstance(a[0], str) and pat.search(a[0]):
                state["opened"] += 1
        sys.addaudithook(audit)
    else:
        raise SystemExit("unknown mode")
    code, out = cli.run(args)
    print(json.dumps({"exit": code, "stdout": out.decode("ascii"), "pid": os.getpid(), **state}))


if __name__ == "__main__":
    main()
