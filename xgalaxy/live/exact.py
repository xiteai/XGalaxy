"""Exact tracking: injects the probe into a running Python app (debugpy's attach injector, the same one
VS Code uses for "Attach to Process") and receives every project call over local UDP."""
import json
import os
import socket
import threading

PROBE_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "probe")


def available():
    try:
        from debugpy._vendored import force_pydevd  # noqa: F401  (makes pydevd importable)
        return True
    except Exception:
        try:
            import debugpy  # noqa: F401
            return True
        except Exception:
            return False


def inject(pid, port, root):
    """Runs the probe inside process `pid`. Returns True when the injector reported success."""
    import debugpy
    base = os.path.join(os.path.dirname(debugpy.__file__), "_vendored", "pydevd")
    import sys
    if base not in sys.path:
        sys.path.insert(0, base)
    attach = os.path.join(base, "pydevd_attach_to_process")
    if attach not in sys.path:
        sys.path.insert(0, attach)
    from add_code_to_python_process import run_python_code
    # the injector forbids single quotes in the code
    code = (f'import sys;sys.path.insert(0,r"{PROBE_DIR}");import importlib,xgalaxy_probe;importlib.reload(xgalaxy_probe);'
            f'xgalaxy_probe.start({int(port)},r"{os.path.abspath(root)}")')
    try:
        run_python_code(pid, code, connect_debugger_tracing=False, show_debug_info=0)
        return True
    except Exception:
        return False


class ExactReceiver:
    """Listens for probe datagrams; calls on_calls(pid, [(caller_node or None, callee_node, count)])."""

    def __init__(self, port, mapper, on_calls, on_hello):
        self.mapper, self.on_calls, self.on_hello = mapper, on_calls, on_hello
        self.defs = {}  # (pid, def id) -> node index or None
        self.errors = {}  # pid -> what went wrong inside that process
        self.beats = {}   # pid -> (calls seen by the probe, last swallowed error)
        self.stats = {"packets": 0, "calls": 0, "unmapped": 0}
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.sock.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 4 << 20)
        self.sock.bind(("127.0.0.1", port))
        self.stopped = False
        threading.Thread(target=self._loop, daemon=True).start()

    def stop(self):
        self.stopped = True
        try:
            self.sock.close()
        except OSError:
            pass

    def _loop(self):
        while not self.stopped:
            try:
                data, _ = self.sock.recvfrom(1 << 16)
                m = json.loads(data)
            except (OSError, ValueError):
                if self.stopped:
                    return
                continue
            pid = m.get("pid")
            self.stats["packets"] += 1
            if m.get("t") == "hello":
                self.on_hello(pid)
                continue
            if m.get("t") == "beat":
                self.beats[pid] = m
                continue
            if m.get("t") == "error":
                self.errors[pid] = m.get("msg")
                continue
            for cid, (fn, name, line) in (m.get("defs") or {}).items():
                self.defs[(pid, int(cid))] = self.mapper.node_for(fn, name, line, exact_def=True)
            out = []
            for a, b, n in m.get("calls") or ():
                self.stats["calls"] += n
                callee = self.defs.get((pid, b))
                if callee is None:
                    self.stats["unmapped"] += n
                    continue
                caller = self.defs.get((pid, a)) if a >= 0 else None
                out.append((caller, callee, n))
            if out:
                self.on_calls(pid, out)
