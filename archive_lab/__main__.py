"""Entry point for python -m archive_lab. Installs the network guard before any command runs."""
import os
import sys

from . import guard


def main():
    guard.install()
    from . import cli
    status, out = cli.run(sys.argv[1:])
    try:
        view = memoryview(out)
        while view:
            view = view[os.write(1, view):]
    except OSError:
        status = 1                 # stdout closed or broken: no complete object can be promised
    sys.stdout = None              # nothing is buffered, so interpreter shutdown has nothing to flush
    return status


if __name__ == "__main__":
    sys.exit(main())
