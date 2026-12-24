"""Privileged launcher. Only the relay UID can request either fixed display mode."""
import os
import pwd
import re
import select
import socket
import subprocess
import sys
import time
from pathlib import Path

SOCKET = "/run/relay-display.sock"


def serve(conn):
    conn.settimeout(4)
    mode = conn.recv(16)
    if mode not in (b'preview', b'signin'):
        return
    args = [sys.executable, '-m', 'relay.desktop', '--embedded']
    if mode == b'preview':
        args.append('--preview')
    with subprocess.Popen(args, stdin=subprocess.PIPE if mode==b"preview" else subprocess.DEVNULL, stdout=subprocess.PIPE, bufsize=0) as proc:
        try:
            deadline = time.monotonic() + 930
            while time.monotonic() < deadline:
                ready, _, _ = select.select([conn, proc.stdout], [], [], 1)
                if proc.stdout in ready:
                    line = proc.stdout.readline(8192)
                    if not line:
                        return
                    if re.fullmatch(rb'(RELAY_DISPLAY [A-Za-z0-9]{8}|Relay connected @[A-Za-z0-9_.]+|Preview closed\.)\n', line):
                        conn.sendall(line)
                    elif mode==b'preview' and line.startswith(b'NET ') and line.endswith(b'\n'):
                        conn.sendall(line)
                if conn in ready:
                    data=conn.recv(4096)
                    if not data or mode!=b'preview':
                        return
                    proc.stdin.write(data)
        finally:
            if proc.poll() is None:
                proc.terminate()
                proc.wait(timeout=12)


def main():
    os.umask(0o077)
    Path(SOCKET).unlink(missing_ok=True)
    with socket.socket(socket.AF_UNIX) as listener:
        listener.bind(SOCKET)
        os.chown(SOCKET, pwd.getpwnam('relay').pw_uid, -1)
        listener.listen(1)
        while True:
            conn, _ = listener.accept()
            with conn:
                try:
                    serve(conn)
                except (OSError, subprocess.TimeoutExpired):
                    pass


if __name__ == '__main__':
    main()
