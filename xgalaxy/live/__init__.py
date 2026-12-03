"""Live tracking: finds the watched app, tracks it, and emits neuron events about 30 times a second.

Exact mode: the probe is injected into the running app and reports every project call.
Sampled mode (Austin / py-spy) runs alongside: it covers apps the probe can't enter, and gives the
resting heartbeat of waiting threads."""
import os
import threading
import time

import psutil

from . import exact
from .mapper import NodeMapper
from .sources import best_source

FRAME_S = 1 / 30
REST_S = 2.4      # heartbeat of waiting threads
NEW_GAP_S = 0.3   # a call pair counts as a fresh signal if it hasn't fired for this long


class LiveTracker:
    def __init__(self, graph_json, root, watch, emit, port=None, use_exact=True):
        self.root = root
        self.root_nc = os.path.normcase(os.path.abspath(root)).rstrip("\\/")
        self.verdict = {}  # pid -> runs the watched script from the chosen folder?
        self.mapper = NodeMapper(graph_json, root)
        self.watch, self.emit, self.port = watch.lower(), emit, port
        self.source_cls = best_source()
        self.sources, self.on, self.stopped = {}, False, False
        self.lock = threading.Lock()
        self.window = {}        # (pid, thread) -> (latest busy chain, time)   [sampled]
        self.resting = {}       # (pid, thread) -> (latest waiting chain, time) [sampled]
        self.exact_pairs = {}   # (caller, callee) -> calls this frame          [exact]
        self.exact_fire = set()
        self.exact_calls = 0     # calls since the last frame [exact]
        self.exact_pids, self.injected, self.injecting = set(), set(), False
        self.receiver = None
        if use_exact and port and exact.available():
            try:
                self.receiver = exact.ExactReceiver(port, self.mapper, self._on_exact, self._on_hello)
            except OSError:
                self.receiver = None

    @property
    def source_name(self):
        base = self.source_cls.name if self.source_cls else "none"
        return f"exact + {base}" if self.exact_pids else base

    def exact_stats(self):
        r = self.receiver
        if not r:
            return {"on": False}
        return {"on": bool(self.exact_pids), "pids": sorted(self.exact_pids), "calls": r.stats["calls"],
                "unmapped": r.stats["unmapped"], "functions": len(r.defs), "errors": r.errors}

    def start(self):
        threading.Thread(target=self._finder, daemon=True).start()
        threading.Thread(target=self._ticker, daemon=True).start()

    def stop(self):
        self.stopped = True
        for s in list(self.sources.values()):
            s.stop()
        if self.receiver:
            self.receiver.stop()

    # ---- inputs ----
    def _on_hello(self, pid):
        self.exact_pids.add(pid)
        self.emit({"type": "live", "on": True, "pids": sorted(self._roots()), "source": self.source_name})

    def _on_exact(self, pid, calls):
        with self.lock:
            for caller, callee, n in calls:
                self.exact_calls += n
                self.exact_fire.add(callee)
                if caller is not None and caller != callee:
                    self.exact_fire.add(caller)
                    k = (caller, callee)
                    self.exact_pairs[k] = self.exact_pairs.get(k, 0) + n

    def _on_stack(self, pid, thread, idle, frames):
        key = (pid, thread)
        chain = self.mapper.chain(frames)
        exact_pid = pid in self.exact_pids
        with self.lock:
            # working threads drive bright signals (unless the exact probe already covers this process);
            # waiting ones (loops, watchdogs) keep a resting rhythm
            if chain and not idle and not exact_pid:
                self.window[key] = (chain, time.time())
                self.resting.pop(key, None)
            else:
                self.window.pop(key, None)
                if chain and idle:
                    self.resting[key] = (chain, time.time())

    # ---- output ----
    def _ticker(self):
        last_seen, sticky, last_rest, prev_sampled = {}, {}, 0.0, set()
        while not self.stopped:
            time.sleep(FRAME_S)
            now = time.time()
            cutoff = now - 0.4  # threads that stopped reporting (exited, or a dead child) drop out
            with self.lock:
                for k in [k for k, (_, t) in self.window.items() if t < cutoff]:
                    del self.window[k]
                for k in [k for k, (_, t) in self.resting.items() if t < cutoff - 2]:
                    del self.resting[k]
                chains = [c for c, _ in self.window.values()]
                xpairs, self.exact_pairs = self.exact_pairs, {}
                xfire, self.exact_fire = self.exact_fire, set()
                ncalls, self.exact_calls = self.exact_calls, 0
                rest = [c for c, _ in self.resting.values()] if now - last_rest > REST_S else None
            if rest:
                last_rest = now
                rp = {p for c in rest for p in zip(c, c[1:])}
                self.emit({"type": "rest", "fire": list({n for c in rest for n in c}), "pairs": [list(p) for p in rp]})

            fire, sampled = set(xfire), set()
            for c in chains:
                fire.update(c)
                sampled.update(zip(c, c[1:]))
            new = sampled - prev_sampled
            prev_sampled = sampled
            pairs = sampled | set(xpairs)
            for p in xpairs:
                if now - last_seen.get(p, 0) > NEW_GAP_S:
                    new.add(p)
                last_seen[p] = now
            steady = [p for p in pairs - new if now - sticky.get(p, 0) > 0.25]
            for p in steady:
                sticky[p] = now
            if fire or new:
                self.emit({"type": "pulse", "fire": list(fire), "travel": [list(p) for p in new],
                           "steady": [list(p) for p in steady], "calls": ncalls})
            if len(last_seen) > 50_000:
                last_seen = {p: t for p, t in last_seen.items() if now - t < 5}

    # ---- process discovery ----
    def _inside(self, path):
        path = os.path.normcase(os.path.abspath(path))
        return path == self.root_nc or path.startswith(self.root_nc + os.sep)

    @staticmethod
    def _script(cmd):
        """('s', script) or ('m', module) the interpreter runs, else (None, None)."""
        i = 1
        while i < len(cmd):
            a = cmd[i]
            if a == "-m" and i + 1 < len(cmd):
                return "m", cmd[i + 1]
            if a.startswith("-m") and len(a) > 2:
                return "m", a[2:]
            if a == "-c":
                return None, None
            if a in ("-X", "-W", "-Q"):
                i += 2
                continue
            if a.startswith("-"):
                i += 1
                continue
            return "s", a
        return None, None

    def _auto(self, cwd, cmd):
        """No watch text: the app counts when the script it runs (or the module, for -m) lives in the mapped folder."""
        kind, arg = self._script(cmd)
        if not kind or not cwd:
            return False
        if kind == "s":
            return self._inside(os.path.join(cwd, arg))
        top = os.path.join(cwd, arg.split(".")[0])
        return any(os.path.exists(c) and self._inside(c) for c in (top, top + ".py"))

    def _ours(self, p, cmd):
        """The watched name alone isn't enough (another project can have a script of the same name): the script must
        live in the chosen folder, or, for `python -m`, the app must run from it. Verdicts are cached per pid."""
        v = self.verdict.get((p.pid, self.watch))
        if v is None:
            try:
                cwd = p.cwd()
            except psutil.Error:
                cwd = None
            hits = [a for a in cmd if self.watch in a.lower()]
            if not self.watch:
                v = self._auto(cwd, cmd)
            elif cwd and any(self._inside(os.path.join(cwd, a)) for a in hits):
                v = True
            else:
                v = bool(cwd and self._inside(cwd) and not any(os.path.isabs(a) for a in hits))
            self.verdict[(p.pid, self.watch)] = v
        return v

    def _matches(self):
        me, found = {os.getpid(), os.getppid()}, {}
        live = set()
        for p in psutil.process_iter(["pid", "ppid", "name", "cmdline"]):
            try:
                cmd = p.info["cmdline"] or []
                if p.info["pid"] not in me and "python" in (p.info["name"] or "").lower() \
                        and self.watch in " ".join(cmd).lower():
                    live.add(p.pid)
                    if self._ours(p, cmd):
                        found[p.info["pid"]] = p.info["ppid"]
            except (psutil.Error, TypeError):
                pass
        self.verdict = {k: v for k, v in self.verdict.items() if k[0] in live}
        return found

    def _roots(self):
        found = self._matches()
        # the py launcher / venv shim and the real interpreter both match: keep only the outermost
        return {pid for pid, ppid in found.items() if ppid not in found}

    def _python_tree(self, roots):
        out = set(roots)
        for pid in roots:
            try:
                out.update(c.pid for c in psutil.Process(pid).children(recursive=True) if "python" in c.name().lower())
            except psutil.Error:
                pass
        return out

    def _finder(self):
        while not self.stopped:
            roots = self._roots()
            if self.source_cls:
                for pid in roots - set(self.sources):
                    src = self.source_cls(pid, self._on_stack, lambda pid=pid: not self.stopped and psutil.pid_exists(pid))
                    self.sources[pid] = src
                    threading.Thread(target=self._run_source, args=(pid, src), daemon=True).start()
            if self.receiver and not self.injecting:
                todo = sorted(self._python_tree(roots) - self.injected)
                if todo:
                    self.injected.update(todo)
                    self.injecting = True
                    threading.Thread(target=self._inject_all, args=(todo,), daemon=True).start()
            self.exact_pids &= {p for p in self.exact_pids if psutil.pid_exists(p)}
            if bool(roots) != self.on:
                self.on = bool(roots)
                self.emit({"type": "live", "on": self.on, "pids": sorted(roots), "source": self.source_name})
            time.sleep(1.5)

    def _inject_all(self, pids):
        try:
            for pid in pids:  # one at a time: the injector isn't safe to run in parallel
                if not self.stopped:
                    exact.inject(pid, self.port, self.root)
        finally:
            self.injecting = False

    def _run_source(self, pid, src):
        src.run()
        self.sources.pop(pid, None)
        with self.lock:
            for k in [k for k in self.window if k[0] == pid]:
                self.window.pop(k, None)
