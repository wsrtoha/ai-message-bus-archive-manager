"""Filesystem primitives: safe directory opening, bounded listings, bounded reads, the workspace lock,
private staging and no-clobber promotion with Linux renameat2(RENAME_NOREPLACE).

Test drivers may set _test_hook (called at named transaction boundaries) and replace _fsync or
_load_renameat2 in their own process. The CLI never sets them and offers no way to do so.
"""
import ctypes
import errno
import os
import secrets
import stat

from .errors import LabError

MAX_PATH_BYTES = 4096
MAX_BASENAME_BYTES = 128
MAX_WORKSPACE_ENTRIES = 4096
LOCK_NAME = ".archive.lock"
STAGE_PREFIX = ".stage-"
RENAME_NOREPLACE = 1
_DIR_FLAGS = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC
_PATH_ERRNOS = (errno.ENOENT, errno.ENOTDIR, errno.ELOOP, errno.ENAMETOOLONG, errno.EACCES)

_test_hook = None
_fsync = os.fsync


def boundary(name):
    if _test_hook is not None:
        _test_hook(name)


def _load_renameat2():
    libc = ctypes.CDLL(None, use_errno=True)
    fn = libc.renameat2                      # AttributeError when the symbol is missing
    fn.argtypes = (ctypes.c_int, ctypes.c_char_p, ctypes.c_int, ctypes.c_char_p, ctypes.c_uint)
    fn.restype = ctypes.c_int
    return fn


def check_basename(name):
    if len(name.encode("utf-8", "surrogateescape")) > MAX_BASENAME_BYTES:
        raise LabError("INPUT_PATH")


def resolve(arg):
    """Absolute, lexically normalized path of a caller argument, or INPUT_PATH."""
    if not isinstance(arg, str) or arg == "" or "\0" in arg:
        raise LabError("INPUT_PATH")
    try:
        arg.encode("utf-8")
    except UnicodeEncodeError:
        raise LabError("INPUT_PATH") from None
    path = os.path.abspath(arg)
    if len(path.encode("utf-8")) > MAX_PATH_BYTES:
        raise LabError("INPUT_PATH")
    return path


def open_dir(path):
    """Open an existing directory whose path has no symlink component. Return (fd, stat)."""
    current = "/"
    st = None
    for comp in [c for c in path.split("/") if c]:
        current = os.path.join(current, comp)
        try:
            st = os.lstat(current)
        except OSError as exc:
            if exc.errno in _PATH_ERRNOS:
                raise LabError("INPUT_PATH") from None
            raise LabError("IO_ERROR") from None
        if stat.S_ISLNK(st.st_mode):
            raise LabError("INPUT_PATH")
    if st is None:
        st = os.lstat("/")
    if not stat.S_ISDIR(st.st_mode):
        raise LabError("INPUT_PATH")
    try:
        fd = os.open(path, _DIR_FLAGS)
    except OSError as exc:
        if exc.errno in _PATH_ERRNOS:
            raise LabError("INPUT_PATH") from None
        raise LabError("IO_ERROR") from None
    try:                                   # the descriptor is ours from here on: close it on any failure
        fst = os.fstat(fd)
        if (fst.st_dev, fst.st_ino) != (st.st_dev, st.st_ino):
            raise LabError("INPUT_PATH")
    except BaseException:
        os.close(fd)
        raise
    return fd, fst


def open_subdir(dir_fd, name):
    try:
        fd = os.open(name, _DIR_FLAGS, dir_fd=dir_fd)
    except OSError as exc:
        if exc.errno in (errno.ENOENT, errno.ENOTDIR, errno.ELOOP):
            return None
        raise
    return fd


def overlaps(a, b):
    a, b = a.rstrip("/") + "/", b.rstrip("/") + "/"
    return a.startswith(b) or b.startswith(a)


def list_bounded(dir_fd, limit):
    """Names in a directory; INPUT_LIMIT as soon as more than limit entries are seen (I-3)."""
    names = []
    with os.scandir(dir_fd) as it:
        for entry in it:
            names.append(entry.name)
            if len(names) > limit:
                raise LabError("INPUT_LIMIT")
    return names


def list_bounded_raw(dir_fd, limit):
    """Like list_bounded, but return None instead of raising when the limit is passed."""
    try:
        return list_bounded(dir_fd, limit)
    except LabError:
        return None


def read_regular(dir_fd, name, limit, too_big_code):
    """Read a regular, single-link file without following links. Return (bytes, stat) or raise.
    Returns None when the entry is not a regular single-link file without special mode bits."""
    st = os.stat(name, dir_fd=dir_fd, follow_symlinks=False)
    if not stat.S_ISREG(st.st_mode) or st.st_nlink != 1 or st.st_mode & 0o7000:
        return None
    if st.st_size > limit:
        raise LabError(too_big_code)
    fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC, dir_fd=dir_fd)
    try:
        before = os.fstat(fd)
        if (before.st_dev, before.st_ino) != (st.st_dev, st.st_ino) or not stat.S_ISREG(before.st_mode):
            raise LabError("SNAPSHOT_CHANGED")
        chunks, total = [], 0
        while total <= limit:
            chunk = os.read(fd, limit + 1 - total)
            if not chunk:
                break
            chunks.append(chunk)
            total += len(chunk)
        after = os.fstat(fd)
    finally:
        os.close(fd)
    data = b"".join(chunks)
    if len(data) > limit:
        raise LabError(too_big_code)
    if (len(data) != before.st_size or after.st_size != before.st_size
            or after.st_mtime_ns != before.st_mtime_ns or after.st_nlink != 1):
        raise LabError("SNAPSHOT_CHANGED")
    return data, before


def write_new(dir_fd, name, data):
    fd = os.open(name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600, dir_fd=dir_fd)
    try:
        os.fchmod(fd, 0o600)                     # the documented mode, whatever the umask
        view = memoryview(data)
        while view:
            written = os.write(fd, view)
            view = view[written:]
        _fsync(fd)
    finally:
        os.close(fd)


def workspace(path):
    """Open and validate a caller-owned private workspace. Return its fd."""
    fd, st = open_dir(path)
    if st.st_uid != os.geteuid() or stat.S_IMODE(st.st_mode) != 0o700:
        os.close(fd)
        raise LabError("INPUT_PATH")
    return fd


def _lock_ok(st):
    """The persistent lock: a regular, single-link, empty file owned by the caller, without special mode bits."""
    return (stat.S_ISREG(st.st_mode) and st.st_nlink == 1 and st.st_uid == os.geteuid() and st.st_size == 0
            and not st.st_mode & 0o7000)


def count_entries(ws_fd):
    """Direct workspace entries, counted up to one past the bound. Return None when the bound is exceeded."""
    names = list_bounded_raw(ws_fd, MAX_WORKSPACE_ENTRIES)
    return None if names is None else len(names)


def lock(ws_fd):
    """Take the exclusive nonblocking workspace lock. Return the lock fd (released on close or process death).

    An existing lock is checked before it is opened and again on the opened descriptor; it is never written,
    truncated or re-moded. A missing lock is created only if that alone keeps the workspace within the bound.
    Under the lock, a workspace that already exceeds the bound is refused. Room for a new entry is reserved
    later, only by the commands that allocate one (see reserve)."""
    import fcntl
    flags = os.O_RDWR | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC
    fd = None
    try:
        st = os.stat(LOCK_NAME, dir_fd=ws_fd, follow_symlinks=False)
    except FileNotFoundError:
        st = None
    if st is None:
        count = count_entries(ws_fd)
        if count is None or count + 1 > MAX_WORKSPACE_ENTRIES:
            raise LabError("INPUT_LIMIT")
        try:
            fd = os.open(LOCK_NAME, flags | os.O_CREAT | os.O_EXCL, 0o600, dir_fd=ws_fd)
        except FileExistsError:
            st = os.stat(LOCK_NAME, dir_fd=ws_fd, follow_symlinks=False)     # created meanwhile: treat as existing
        else:
            try:
                os.fchmod(fd, 0o600)
            except BaseException:
                os.close(fd)                   # the new empty lock stays; it is valid for the next run
                raise
    if fd is None:
        if not _lock_ok(st):
            raise LabError("INPUT_PATH")
        try:
            fd = os.open(LOCK_NAME, flags, dir_fd=ws_fd)
        except OSError as exc:
            if exc.errno in (errno.ELOOP, errno.EISDIR, errno.ENXIO, errno.EACCES, errno.ENOENT):
                raise LabError("INPUT_PATH") from None
            raise
        try:
            fst = os.fstat(fd)
            if (fst.st_dev, fst.st_ino) != (st.st_dev, st.st_ino) or not _lock_ok(fst):
                raise LabError("INPUT_PATH")
        except BaseException:
            os.close(fd)
            raise
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise LabError("BUSY") from None
        if count_entries(ws_fd) is None:
            raise LabError("INPUT_LIMIT")
    except BaseException:
        os.close(fd)
        raise
    return fd


def reserve(ws_fd):
    """Check, under the lock and right before a stage is created, that one new entry fits within the bound."""
    count = count_entries(ws_fd)
    if count is None or count + 1 > MAX_WORKSPACE_ENTRIES:
        raise LabError("INPUT_LIMIT")


class Stage:
    """A private staging directory in the workspace, owned by this process until promoted."""

    def __init__(self, ws_fd):
        self.ws_fd = ws_fd
        self.name = STAGE_PREFIX + secrets.token_hex(8)
        self.fd = None
        self.created = []           # (subdirectory name or None for the stage itself, name, is_dir)
        self.subdirs = {}
        self.promoted = False
        check_basename(self.name)
        os.mkdir(self.name, 0o700, dir_fd=ws_fd)
        try:                         # from here on the stage is ours; remove it if it cannot be opened safely
            self.fd = os.open(self.name, _DIR_FLAGS, dir_fd=ws_fd)
            st = os.fstat(self.fd)
            if not stat.S_ISDIR(st.st_mode) or st.st_uid != os.geteuid():
                raise LabError("IO_ERROR")
            os.fchmod(self.fd, 0o700)
        except BaseException:
            self.discard()
            raise

    def mkdir(self, name):
        self.created.append((None, name, True))
        os.mkdir(name, 0o700, dir_fd=self.fd)
        self.subdirs[name] = os.open(name, _DIR_FLAGS, dir_fd=self.fd)
        os.fchmod(self.subdirs[name], 0o700)
        return self.subdirs[name]

    def write(self, name, data, sub=None):
        dir_fd = self.fd if sub is None else self.subdirs[sub]
        self.created.append((sub, name, False))      # recorded first, so a failed write is still cleaned up
        write_new(dir_fd, name, data)
        boundary("data_file_written")

    def sync(self):
        for fd in self.subdirs.values():
            _fsync(fd)
        _fsync(self.fd)

    def promote(self, final, ws_path):
        """No-clobber atomic rename to final (I-5 errno map). Never falls back to rename()."""
        check_basename(final)
        boundary("before_promotion")
        try:
            st = os.stat(ws_path, follow_symlinks=False)
        except OSError:
            raise LabError("SNAPSHOT_CHANGED") from None
        fst = os.fstat(self.ws_fd)
        if (st.st_dev, st.st_ino) != (fst.st_dev, fst.st_ino):
            raise LabError("SNAPSHOT_CHANGED")           # the workspace path no longer names the opened directory
        try:
            fn = _load_renameat2()
        except (AttributeError, OSError):
            raise LabError("IO_ERROR") from None
        rc = fn(self.ws_fd, self.name.encode(), self.ws_fd, final.encode(), RENAME_NOREPLACE)
        if rc != 0:
            err = ctypes.get_errno()
            if err in (errno.EEXIST, errno.ENOTEMPTY):
                raise LabError("TARGET_EXISTS")
            raise LabError("IO_ERROR")
        self.promoted = True
        boundary("promoted")
        _fsync(self.ws_fd)
        boundary("workspace_synced")

    def close(self):
        for fd in self.subdirs.values():
            os.close(fd)
        self.subdirs = {}
        if self.fd is not None:
            os.close(self.fd)
            self.fd = None

    def discard(self):
        """Best-effort removal of what this process created in its own stage; never touches anything else."""
        if self.promoted:
            self.close()
            return
        try:
            for sub, name, is_dir in reversed(self.created):
                dir_fd = self.fd if sub is None else self.subdirs.get(sub)
                try:
                    if is_dir:
                        if name in self.subdirs:
                            os.close(self.subdirs.pop(name))
                        os.rmdir(name, dir_fd=self.fd)
                    else:
                        os.unlink(name, dir_fd=dir_fd)
                except OSError:
                    pass
            self.close()
            os.rmdir(self.name, dir_fd=self.ws_fd)
        except OSError:
            pass
        finally:
            self.close()


def entry_kind(dir_fd, name):
    """None if absent, else "dir", "symlink" or "other" (no link following)."""
    try:
        st = os.stat(name, dir_fd=dir_fd, follow_symlinks=False)
    except FileNotFoundError:
        return None
    if stat.S_ISLNK(st.st_mode):
        return "symlink"
    return "dir" if stat.S_ISDIR(st.st_mode) else "other"
