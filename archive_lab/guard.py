"""In-process audit-hook guard for the real CLI process. It blocks network and process creation calls
made through Python. It is not an operating-system sandbox."""
import sys

GUARDED = frozenset(("socket.__new__", "socket.connect", "socket.bind", "socket.getaddrinfo",
                     "socket.sendto", "subprocess.Popen", "os.system", "os.exec", "os.posix_spawn",
                     "os.fork", "os.forkpty", "os.spawn"))


class GuardDenied(PermissionError):
    pass


def _hook(event, _args):
    if event in GUARDED:
        raise GuardDenied(event)


def install():
    """Install once per process; an audit hook cannot be removed afterward."""
    sys.addaudithook(_hook)
