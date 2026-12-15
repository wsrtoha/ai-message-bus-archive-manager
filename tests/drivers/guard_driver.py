#!/usr/bin/env python3
"""Positive control for the network guard: install it exactly as the CLI entry point does, then attempt a
socket, a connection to an RFC 5737 documentation address and a child process. Prints one JSON line."""
import json
import os
import socket
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from archive_lab import guard  # noqa: E402

guard.install()
result = {}
for name, action in (("socket", lambda: socket.socket(socket.AF_INET, socket.SOCK_STREAM)),
                     ("connect", lambda: socket.create_connection(("192.0.2.1", 9), timeout=1)),
                     ("subprocess", lambda: subprocess.run(["true"], check=False))):
    try:
        action()
        result[name] = "allowed"
    except guard.GuardDenied:
        result[name] = "denied"
    except OSError as exc:
        result[name] = "oserror:%s" % exc.errno
print(json.dumps(result, sort_keys=True))
