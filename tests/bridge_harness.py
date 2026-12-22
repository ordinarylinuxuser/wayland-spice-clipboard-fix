"""Private KWin + Xwayland + spice-vdagent + bridge, with this process as host.

Everything runs in a throwaway XDG_RUNTIME_DIR, so the live session, clipboard
and agent are not touched. Needs: kwin_wayland, Xwayland, dbus-run-session,
wl-clipboard, xclip, gcc, spice-vdagent.
"""
import os
import shutil
import signal
import socket
import struct
import subprocess
import tempfile
import threading
import time

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
GRAB, REQUEST, DATA, RELEASE = 2, 3, 4, 5  # vdagentd-proto.h
TEXT, PNG = 1, 2  # VD_AGENT_CLIPBOARD_*


class WaylandSource:
    """Minimal data-control client; wl-copy can offer only one type.

    Values are bytes, a function returning them, or None to never answer.
    """

    def __init__(self, path, formats):
        self.formats = formats
        self.sock = socket.socket(socket.AF_UNIX)
        self.sock.connect(path)
        self.buf, self.fds = b"", []
        self._request(1, 1, struct.pack("=I", 2))  # wl_display.get_registry -> 2
        self._request(1, 0, struct.pack("=I", 3))  # wl_display.sync -> 3
        found = {}
        while True:
            obj, op, body = self._event()
            if obj == 3:
                break
            if obj == 2 and op == 0:
                name, size = struct.unpack("=2I", body[:8])
                found[body[8:8 + size - 1].decode()] = name
        manager = next(i for i in ("ext_data_control_manager_v1", "zwlr_data_control_manager_v1")
                       if i in found)
        for new_id, interface in ((4, "wl_seat"), (5, manager)):
            self._request(2, 0, struct.pack("=I", found[interface]) + self._string(interface)
                          + struct.pack("=2I", 1, new_id))
        self._request(5, 0, struct.pack("=I", 6))  # create_data_source -> 6
        for mime in formats:
            self._request(6, 0, self._string(mime))
        self._request(5, 1, struct.pack("=2I", 7, 4))  # get_data_device(seat) -> 7
        self._request(7, 0, struct.pack("=I", 6))  # set_selection

    @staticmethod
    def _string(text):
        raw = text.encode() + b"\0"
        return struct.pack("=I", len(raw)) + raw + b"\0" * (-len(raw) % 4)

    def _request(self, obj, op, body):
        self.sock.sendall(struct.pack("=2I", obj, (8 + len(body)) << 16 | op) + body)

    def _event(self):
        while len(self.buf) < 8 or len(self.buf) < struct.unpack("=I", self.buf[4:8])[0] >> 16:
            data, fds, _, _ = socket.recv_fds(self.sock, 65536, 16)
            if not data:
                raise EOFError
            self.buf += data
            self.fds += fds
        obj, head = struct.unpack("=2I", self.buf[:8])
        body, self.buf = self.buf[8:head >> 16], self.buf[head >> 16:]
        return obj, head & 0xFFFF, body

    def serve(self):
        try:
            while True:
                obj, op, body = self._event()
                if obj == 6 and op == 1:  # cancelled: someone else copied
                    break
                if obj == 6 and op == 0:
                    size = struct.unpack("=I", body[:4])[0]
                    data = self.formats[body[4:4 + size - 1].decode()]
                    fd = self.fds.pop(0)
                    if data is None:
                        continue  # never answer; keep the pipe open
                    with open(fd, "wb") as f:
                        f.write(data() if callable(data) else data)
        except (EOFError, OSError):
            pass
        self.sock.close()


class Session:
    def __init__(self, bridge=os.path.join(REPO, "scripts", "wayland-spice-clipboard"), shim=True,
                 **bridge_env):
        self.tmp = tempfile.mkdtemp(prefix="wsc-")
        self.procs, self.events, self.offer = [], [], {}
        self.received = {}
        self.latency = 0  # seconds the host takes to answer a request
        self.lock = threading.Lock()
        try:
            self._start(bridge, shim, bridge_env)
        except BaseException:
            self.close()
            raise

    def _spawn(self, args, env, log):
        out = open(os.path.join(self.tmp, log), "wb")
        p = subprocess.Popen(args, env=env, stdin=subprocess.DEVNULL, stdout=out, stderr=out,
                             start_new_session=True)
        self.procs.append(p)
        return p

    def _start(self, bridge, shim, bridge_env):
        base = {k: v for k, v in os.environ.items()
                if k not in ("DISPLAY", "WAYLAND_DISPLAY", "XAUTHORITY", "LD_PRELOAD",
                             "DBUS_SESSION_BUS_ADDRESS")}
        base.update(XDG_RUNTIME_DIR=self.tmp, XDG_CONFIG_HOME=self.tmp + "/config",
                    XDG_CACHE_HOME=self.tmp + "/cache", XDG_SESSION_TYPE="wayland",
                    TMPDIR=self.tmp)
        envfile = self.tmp + "/env"
        self._spawn(["dbus-run-session", "kwin_wayland", "--virtual", "--no-lockscreen",
                     "--no-global-shortcuts", "--xwayland", "--socket", "wayland-test",
                     "--exit-with-session", f"sh -c 'env -0 > {envfile}.new; "
                     f"mv {envfile}.new {envfile}; exec sleep 600'"], base, "kwin.log")
        self._wait(lambda: os.path.exists(envfile), 20, "kwin")
        pairs = (kv.split("=", 1) for kv in open(envfile).read().split("\0") if "=" in kv)
        self.env = dict(pairs)
        self.env["GDK_BACKEND"] = "x11"

        path = self.tmp + "/agent.sock"
        server = socket.socket(socket.AF_UNIX)
        server.bind(path)
        server.listen(1)
        server.settimeout(15)
        env = dict(self.env)
        if shim:
            so = self.tmp + "/shim.so"
            subprocess.run(["gcc", "-shared", "-fPIC", "-o", so,
                            REPO + "/src/vdagent-no-primary.c", "-ldl"], check=True)
            env["LD_PRELOAD"] = so
        self._spawn(["spice-vdagent", "-x", "-d", "-S", path, "-s", "/dev/null"], env, "agent.log")
        self.conn, _ = server.accept()
        threading.Thread(target=self._serve, daemon=True).start()
        time.sleep(1)
        offer = self.tmp + "/x11-offer"
        gtk = subprocess.run(["pkg-config", "--cflags", "--libs", "gtk+-3.0"],
                             check=True, capture_output=True, text=True).stdout.split()
        subprocess.run(["gcc", "-Wall", "-Wextra", "-Werror", "-o", offer,
                        REPO + "/src/x11-offer.c", *gtk], check=True)
        bridge_env = dict(self.env, X11_OFFER=offer, **bridge_env)
        self.bridge = self._spawn([bridge], bridge_env, "bridge.log")
        time.sleep(2)

    @staticmethod
    def _wait(cond, seconds, what):
        end = time.time() + seconds
        while not cond():
            if time.time() > end:
                raise RuntimeError(f"timed out waiting for {what}")
            time.sleep(.05)

    def _send(self, kind, arg1, arg2, data=b""):
        try:
            with self.lock:
                self.conn.sendall(struct.pack("=4I", kind, arg1, arg2, len(data)) + data)
        except OSError:
            pass  # session closed while a delayed answer was pending

    def _serve(self):
        buf = b""
        while True:
            try:
                chunk = self.conn.recv(1 << 20)
            except OSError:
                return
            if not chunk:
                return
            buf += chunk
            while len(buf) >= 16:
                kind, arg1, arg2, size = struct.unpack("=4I", buf[:16])
                if len(buf) < 16 + size:
                    break
                body, buf = buf[16:16 + size], buf[16 + size:]
                self.events.append((kind, arg1, arg2, body))
                if kind == REQUEST:
                    threading.Timer(self.latency, self._send,
                                    (DATA, arg1, arg2, self.offer.get(arg2, b""))).start()
                elif kind == GRAB and arg1 == 0:  # fetch it, as a host paste would
                    types = struct.unpack(f"={size // 4}I", body)
                    self._send(REQUEST, 0, PNG if PNG in types else TEXT)
                elif kind == DATA:
                    self.received[arg2] = body

    def host_copy(self, kind, data):
        self.offer = {kind: data}
        self._send(GRAB, 0, 0, struct.pack("=I", kind))

    def guest_copy(self, data, mime=None):
        subprocess.run(["wl-copy", *(["--type", mime] if mime else [])], input=data, env=self.env,
                       check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    def spawn_owner(self, data):
        """Guest copy whose owner process the test can freeze."""
        path = self.tmp + "/owner-data"
        with open(path, "wb") as f:
            f.write(data)
        with open(path, "rb") as f:
            p = subprocess.Popen(["wl-copy", "--foreground"], stdin=f, env=self.env,
                                 stderr=subprocess.DEVNULL, start_new_session=True)
        self.procs.append(p)
        return p

    def guest_copy_formats(self, formats):
        """Native Wayland copy offering several MIME types, as desktop apps do."""
        source = WaylandSource(os.path.join(self.tmp, self.env["WAYLAND_DISPLAY"]), formats)
        threading.Thread(target=source.serve, daemon=True).start()

    def guest_types(self):
        return subprocess.run(["wl-paste", "--list-types"], env=self.env, capture_output=True,
                              text=True).stdout.split("\n")

    def guest_paste(self, mime=None):
        args = ["wl-paste", "--no-newline", *(["--type", mime] if mime else [])]
        return subprocess.run(args, env=self.env, capture_output=True, timeout=10).stdout

    def x11_paste(self, target="UTF8_STRING"):
        return subprocess.run(["xclip", "-selection", "clipboard", "-o", "-t", target],
                              env=self.env, capture_output=True, timeout=10).stdout

    def reset(self):
        self.events.clear()
        self.received.clear()

    def count(self, kind):
        return sum(e[0] == kind and e[1] == 0 for e in self.events)

    def log(self, name):
        with open(f"{self.tmp}/{name}.log", errors="replace") as f:
            return f.read()

    def close(self):
        for p in reversed(self.procs):
            try:
                os.killpg(p.pid, signal.SIGTERM)
            except ProcessLookupError:
                pass
        for p in self.procs:
            try:
                p.wait(5)
            except subprocess.TimeoutExpired:
                os.killpg(p.pid, signal.SIGKILL)
                p.wait()
        # D-Bus services of the session may still be writing as they exit.
        for _ in range(10):
            shutil.rmtree(self.tmp, ignore_errors=True)
            time.sleep(.2)
            if not os.path.exists(self.tmp):
                break
