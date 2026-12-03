"""XGalaxy exact tracer. XGalaxy injects this into a running Python app (no project changes).
It records every call between the project's own functions and streams them to XGalaxy over local UDP.
Standard library only. Stops and removes itself when XGalaxy stops answering."""
import json
import os
import socket
import sys
import threading
import time
import urllib.request

FLUSH_S = 0.01   # 10 ms: live enough to look instant, half the wake-ups of 5 ms
MAX_DEPTH = 48


class _Probe:
    def __init__(self, port, root):
        self.port, self.addr = port, ("127.0.0.1", port)
        self.root = os.path.normcase(os.path.abspath(root))
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.proj = {}        # code object -> id (int) or None when outside the project
        self.defs, self.new_defs = [], {}
        self.calls = {}       # (caller id or -1, callee id) -> count since last flush
        self.running, self.tool = True, None
        self.total, self.last_err, self.resync = 0, None, False

    def _id(self, code):
        cid = self.proj.get(code, False)
        if cid is not False:
            return cid
        fn = os.path.normcase(code.co_filename)
        inside = fn.startswith(self.root) and "site-packages" not in fn and os.sep + ".runtime" not in fn
        if inside:
            cid = len(self.defs)
            d = [code.co_filename, getattr(code, "co_qualname", code.co_name), code.co_firstlineno]
            self.defs.append(d)
            self.new_defs[cid] = d
        else:
            cid = None
        self.proj[code] = cid
        return cid

    def on_start(self, code, offset):  # sys.monitoring PY_START: frame 1 is the callee
        try:
            return self._call(code, sys._getframe(1).f_back)
        except Exception as e:  # a tracer error must never surface inside the host app
            self.last_err = f"{type(e).__name__}: {e}"
            return None

    def on_profile(self, frame, event, arg):  # Python < 3.12 fallback
        if event == "call":
            try:
                self._call(frame.f_code, frame.f_back)
            except Exception:
                pass

    def _call(self, code, f):
        callee = self._id(code)
        if callee is None:
            return self.DISABLE
        caller, depth = -1, 0  # nearest project function up the stack (skips library frames in between)
        while f is not None and depth < MAX_DEPTH:
            c = self.proj.get(f.f_code, False)
            if c is False:
                c = self._id(f.f_code)
            if c is not None:
                caller = c
                break
            f, depth = f.f_back, depth + 1
        k = (caller, callee)
        self.calls[k] = self.calls.get(k, 0) + 1
        self.total += 1

    def install(self):
        mon = getattr(sys, "monitoring", None)
        if mon:
            for tid in (4, 3, 2):
                if mon.get_tool(tid) is None:
                    self.tool = tid
                    break
            if self.tool is None:
                return False
            self.DISABLE = mon.DISABLE
            mon.use_tool_id(self.tool, "xgalaxy")
            mon.register_callback(self.tool, mon.events.PY_START, self.on_start)
            mon.set_events(self.tool, mon.events.PY_START)
            mon.restart_events()  # clear DISABLE marks an earlier probe left on this slot, or nothing fires
        else:
            self.DISABLE = None
            sys.setprofile(self.on_profile)
            threading.setprofile(self.on_profile)
        return True

    def uninstall(self):
        # once only: a second call could free a tool id that a newer probe has since taken
        if getattr(self, "removed", False):
            return
        self.removed, self.running = True, False
        mon = getattr(sys, "monitoring", None)
        try:
            if mon and self.tool is not None:
                mon.set_events(self.tool, 0)
                mon.register_callback(self.tool, mon.events.PY_START, None)
                mon.free_tool_id(self.tool)
            elif not mon:
                sys.setprofile(None)
                threading.setprofile(None)
        except Exception:
            pass
        self.sock.close()

    def _send(self, msg):
        data = json.dumps(msg, separators=(",", ":")).encode()
        try:
            self.sock.sendto(data, self.addr)
        except OSError:
            pass

    def loop(self):
        pid, last_alive, misses = os.getpid(), 0.0, 0
        self._send({"t": "hello", "pid": pid})
        while self.running:
            time.sleep(FLUSH_S)
            calls, self.calls = self.calls, {}
            defs, self.new_defs = self.new_defs, {}
            if self.resync:
                self.resync = False
                defs = dict(enumerate(self.defs))
                self._send({"t": "hello", "pid": pid})
            if calls or defs:
                items = [[a, b, n] for (a, b), n in calls.items()]
                for i in range(0, max(1, len(items)), 1500):  # keep each datagram well under 64 KB
                    self._send({"t": "calls", "pid": pid, "defs": defs if i == 0 else {}, "calls": items[i:i + 1500]})
            now = time.time()
            if now - last_alive > 1.0:
                last_alive = now
                self._send({"t": "beat", "pid": pid, "total": self.total, "err": self.last_err})
                try:
                    urllib.request.urlopen(f"http://127.0.0.1:{self.port}/alive", timeout=0.5).read()
                    misses = 0
                except Exception:
                    misses += 1
                    if misses >= 3:  # XGalaxy is gone: leave the app exactly as it was
                        break
        self.uninstall()
        if getattr(sys, "_xgalaxy_probe", None) is self:
            sys._xgalaxy_probe = None


def _report(port, text):
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.sendto(json.dumps({"t": "error", "pid": os.getpid(), "msg": text[:400]}).encode(), ("127.0.0.1", port))
        s.close()
    except OSError:
        pass


def start(port, root):
    try:
        old = getattr(sys, "_xgalaxy_probe", None)
        if old is not None and old.running:
            if old.port == port:
                # attached again (the injector can run twice, or XGalaxy restarted): keep tracing, resend the table.
                # Replacing the probe here would free and retake the monitoring slot, which leaves running threads untraced.
                old.resync = True
                return
            old.uninstall()
        p = _Probe(port, root)
        if not p.install():
            return _report(port, "no free sys.monitoring tool id")
        sys._xgalaxy_probe = p
        threading.Thread(target=p.loop, name="xgalaxy-probe", daemon=True).start()
    except Exception as e:  # never break the host app
        _report(port, f"{type(e).__name__}: {e}")
