#!/usr/bin/env python3
"""End-to-end bridge checks in a private session. See bridge_harness.py.

Usage: test-bridge.py [path/to/bridge-script]
"""
import itertools
import os
import signal
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor

from bridge_harness import GRAB, PNG, REQUEST, TEXT, Session

IMG_A, IMG_B = (b"\x89PNG\r\n\x1a\n" + bytes([n]) * 5000 for n in (1, 2))
failed = 0


def check(name, ok, detail=""):
    global failed
    failed += not ok
    print(("ok    " if ok else "FAIL  ") + name + ("" if ok else f"  {detail}"), flush=True)


def basics():
    s = Session(*sys.argv[1:2])
    try:
        for name, kind, data, mime in (("text", TEXT, b"from host", None),
                                       ("image", PNG, IMG_A, "image/png")):
            s.reset()
            s.host_copy(kind, data)
            time.sleep(2.5)
            check(f"host {name} is not sent back", s.count(GRAB) == 0, s.received)
            before = s.count(REQUEST)
            time.sleep(2.5)
            check(f"host {name} is not re-fetched while idle", s.count(REQUEST) == before)
            check(f"host {name} pastes in guest", s.guest_paste(mime) == data)

        for name, kind, data, mime in (("text", TEXT, "gäst".encode(), None),
                                       ("image", PNG, IMG_B, "image/png"),
                                       ("text after image", TEXT, b"later", None)):
            s.reset()
            s.guest_copy(data, mime)
            time.sleep(2)
            check(f"guest {name} reaches host once",
                  s.received == {kind: data} and s.count(GRAB) == 1, (s.received, s.count(GRAB)))

        s.host_copy(TEXT, b"other")
        time.sleep(2)
        s.reset()
        s.guest_copy(b"later")
        time.sleep(2)
        check("same guest text after a host copy reaches host", s.received == {TEXT: b"later"},
              s.received)

        # KWin mirrors a Wayland copy to X11 only while an X11 window has focus.
        # No D-Bus: it would start desktop portals, which crash in this session.
        window = s._spawn(["kdialog", "--msgbox", "x"], dict(s.env, QT_QPA_PLATFORM="xcb",
                                                              DBUS_SESSION_BUS_ADDRESS="disabled:"),
                          "window.log")
        time.sleep(2)
        s.reset()
        s.guest_copy(b"while x11 focused")
        time.sleep(2)
        window.terminate()
        time.sleep(1.5)
        check("copy made while an X11 window has focus survives focus loss",
              s.received == {TEXT: b"while x11 focused"}
              and s.x11_paste() == b"while x11 focused", (s.received, s.x11_paste()))

        s.bridge.terminate()
        s.bridge.wait(5)
        time.sleep(.3)
        left = subprocess.run(["pgrep", "-g", str(s.bridge.pid), "wl-paste"],
                              capture_output=True, text=True).stdout.split()
        check("stopping the bridge leaves no watchers", not left, left)
    finally:
        s.close()


def slow_owners():
    s = Session(*sys.argv[1:2], READ_TIMEOUT="1")
    try:
        s.guest_copy(b"GIF89a\x00binary", "image/gif")
        time.sleep(1)
        check("unsupported image is not sent as text", TEXT not in s.received, s.received)

        s.guest_copy(b"trailing newline\n")
        time.sleep(1)
        check("trailing newline is kept", s.received.get(TEXT) == b"trailing newline\n", s.received)

        for latency, gap in ((0, .02), (.3, .3), (.3, .5)):
            for kind, old, new, mime in ((TEXT, b"old", b"new", None),
                                         (PNG, IMG_A, IMG_B, "image/png")):
                s.latency = latency
                s.reset()
                s.host_copy(kind, old)
                time.sleep(gap)
                s.host_copy(kind, new)
                time.sleep(2.5)
                check(f"newer of two host copies wins (type {kind}, latency {latency}, gap {gap})",
                      s.guest_paste(mime) == new and s.count(GRAB) == 0, s.received)

        s.latency = 1.5  # longer than READ_TIMEOUT
        s.reset()
        s.host_copy(PNG, IMG_A)
        time.sleep(8)
        check("image slower than the timeout is neither mangled nor sent back",
              s.count(GRAB) == 0, s.received)
        s.latency = 0

        # Hold the bridge so the owner can be frozen before it is read.
        s.reset()
        os.kill(s.bridge.pid, signal.SIGSTOP)
        owner = s.spawn_owner(b"from a stalled app")
        time.sleep(.5)
        os.kill(owner.pid, signal.SIGSTOP)
        os.kill(s.bridge.pid, signal.SIGCONT)
        time.sleep(1.5)
        early = dict(s.received)
        os.kill(owner.pid, signal.SIGCONT)
        time.sleep(2.5)
        check("copy from an app that stalls is synced once it recovers",
              not early and s.received == {TEXT: b"from a stalled app"}, (early, s.received))
    finally:
        s.close()


def formats():
    s = Session(*sys.argv[1:2])
    try:
        plain = "text/plain;charset=utf-8"
        cases = {
            "formatted text": {plain: b"bold", "text/html": b"<b>bold</b>", "text/rtf": b"{\\b bold}"},
            "Dolphin file copy": {"text/uri-list": b"file:///tmp/a%20b.txt\r\n",
                                  plain: b"/tmp/a b.txt",
                                  "application/x-kde-cutselection": b"1"},
            "password hint": {plain: b"hunter2", "x-kde-passwordManagerHint": b"secret"},
            "spreadsheet cells": {plain: b"1\t2", "text/html": b"<table>", "image/png": IMG_A,
                                  'application/x-ole;windows_formatname="A=B"': b"ole"},
            "file copy without text": {"text/uri-list": b"file:///tmp/c\r\n"},
        }
        for name, offered in cases.items():
            s.reset()
            s.guest_copy_formats(offered)
            time.sleep(2)
            got = {mime: s.guest_paste(mime) for mime in offered}
            check(f"{name}: guest keeps every format", got == offered, (got, s.guest_types()))
            kind = PNG if "image/png" in offered else TEXT
            want = offered.get("image/png") or offered.get(plain) or offered["text/uri-list"]
            check(f"{name}: reaches host once", s.received == {kind: want} and s.count(GRAB) == 1,
                  (s.received, s.count(GRAB)))
        reads = itertools.count()
        s.reset()
        s.guest_copy_formats({"image/png": lambda: IMG_A + b"%d" % next(reads)})
        time.sleep(3.5)
        check("image encoded anew for every read reaches host",
              s.received.get(PNG, b"").startswith(IMG_A) and s.count(GRAB) == 1,
              (s.received, s.count(GRAB)))
        s.reset()
        s.guest_copy_formats({plain: b"text", "text/html": None})
        time.sleep(4.5)
        check("a format that never answers does not block the text",
              s.received == {TEXT: b"text"}, s.received)
        left = [f for d, _, files in os.walk(s.tmp) for f in files
                if os.path.basename(d).startswith("wayland-spice-clipboard.")]
        check("no clipboard data is left in files", not left, left)

        s.reset()
        s.guest_copy(b"plain again")
        time.sleep(2)
        check("old formats do not linger", "text/uri-list" not in s.guest_types(), s.guest_types())
    finally:
        s.close()


def large():
    """Transfers big enough to need X11's incremental protocol."""
    s = Session(*sys.argv[1:2])
    try:
        for name, kind, data, mime in (
                ("2 MB text", TEXT, b"0123456789abcde\n" * 131072, None),
                ("12 MB image", PNG, b"\x89PNG" + os.urandom(12_000_000), "image/png")):
            s.reset()
            s.guest_copy(data, mime)
            time.sleep(4)
            check(f"guest {name} reaches host once",
                  s.received == {kind: data} and s.count(GRAB) == 1, s.count(GRAB))
            check(f"guest {name} still pastes in guest", s.guest_paste(mime) == data)
            s.reset()
            s.host_copy(kind, data[::-1])
            time.sleep(4)
            check(f"host {name} pastes in guest and is not sent back",
                  s.guest_paste(mime) == data[::-1] and s.count(GRAB) == 0, s.count(GRAB))
        s.guest_copy(b"same")
        time.sleep(1)
        s.host_copy(TEXT, b"other")
        s.reset()
        s.guest_copy(b"same")
        time.sleep(2)
        check("same text copied again right after a host copy reaches host",
              s.received == {TEXT: b"same"}, s.received)
    finally:
        s.close()


def main():
    with ThreadPoolExecutor() as pool:
        for job in [pool.submit(basics), pool.submit(slow_owners),
                    pool.submit(formats), pool.submit(large)]:
            job.result()
    return bool(failed)


if __name__ == "__main__":
    sys.exit(main())
