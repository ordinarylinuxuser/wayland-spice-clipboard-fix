#!/usr/bin/env python3
"""Check which X11 selections spice-vdagent reports, with and without the shim.

Runs a private agent on a private Xvfb display against a fake spice-vdagentd
socket, so the live agent and clipboard are not touched.
Needs: Xvfb, xclip, gcc, spice-vdagent.
"""
import os
import socket
import struct
import subprocess
import sys
import tempfile
import time

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CLIPBOARD_GRAB = 2  # VDAGENTD_CLIPBOARD_GRAB in vdagentd-proto.h
NAMES = {0: "clipboard", 1: "primary"}


def grabs(conn, seconds):
    """Selections the agent announces within `seconds`."""
    found, buf, end = set(), b"", time.time() + seconds
    while (left := end - time.time()) > 0:
        conn.settimeout(left)
        try:
            chunk = conn.recv(65536)
        except socket.timeout:
            break
        if not chunk:
            raise RuntimeError("agent disconnected")
        buf += chunk
        while len(buf) >= 16:
            kind, arg1, _, size = struct.unpack("=4I", buf[:16])
            if len(buf) < 16 + size:
                break
            buf = buf[16 + size:]
            if kind == CLIPBOARD_GRAB:
                found.add(NAMES.get(arg1, arg1))
    return found


def run(tmp, env, preload):
    path = os.path.join(tmp, "agent.sock")
    if os.path.exists(path):
        os.unlink(path)
    server = socket.socket(socket.AF_UNIX)
    server.bind(path)
    server.listen(1)
    server.settimeout(10)
    agent_env = dict(env, LD_PRELOAD=preload) if preload else env
    agent = subprocess.Popen(["spice-vdagent", "-x", "-S", path, "-s", "/dev/null"],
                             env=agent_env, stderr=subprocess.DEVNULL)
    owners = []
    try:
        conn, _ = server.accept()
        grabs(conn, 1.5)  # let start-up settle
        result = {}
        for selection in ("primary", "clipboard"):
            owner = subprocess.Popen(["xclip", "-quiet", "-selection", selection, "-i"],
                                     stdin=subprocess.PIPE, stdout=subprocess.DEVNULL,
                                     stderr=subprocess.DEVNULL, env=env)
            owners.append(owner)
            owner.stdin.write(b"test")
            owner.stdin.close()
            result[selection] = grabs(conn, 1.5)
        return result
    finally:
        for proc in [*owners, agent]:
            proc.terminate()
            proc.wait()
        server.close()


def main():
    with tempfile.TemporaryDirectory() as tmp:
        shim = os.path.join(tmp, "shim.so")
        subprocess.run(["gcc", "-Wall", "-Wextra", "-Werror", "-shared", "-fPIC", "-o", shim,
                        os.path.join(REPO, "src", "vdagent-no-primary.c"), "-ldl"], check=True)
        r, w = os.pipe()
        # -noreset: otherwise Xvfb restarts between the two runs, when the last
        # client leaves, and an agent starting at that moment fails to connect.
        xvfb = subprocess.Popen(["Xvfb", "-displayfd", str(w), "-nolisten", "tcp", "-noreset"],
                                pass_fds=(w,), stderr=subprocess.DEVNULL)
        os.close(w)
        try:
            display = ":" + os.read(r, 16).decode().strip()
            env = {k: v for k, v in os.environ.items()
                   if k not in ("WAYLAND_DISPLAY", "XAUTHORITY", "LD_PRELOAD")}
            env.update(DISPLAY=display, GDK_BACKEND="x11", XDG_SESSION_TYPE="x11")
            stock = run(tmp, env, None)
            fixed = run(tmp, env, shim)
        finally:
            xvfb.terminate()
            xvfb.wait()

    print("stock agent:", stock)
    print("with shim:  ", fixed)
    ok = (stock == {"primary": {"primary"}, "clipboard": {"clipboard"}}
          and fixed == {"primary": set(), "clipboard": {"clipboard"}})
    print("PASS" if ok else "FAIL")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
