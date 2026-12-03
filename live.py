"""Live neurons: finds the running app (run_lite.py by default) and samples its stacks with py-spy
from outside (non-blocking). Each frame maps to a graphify node index of the cosmic viewer."""
import json
import os
import re
import shutil
import subprocess
import threading
import time
from bisect import bisect_right

import psutil

NO_WINDOW = 0x08000000 if os.name == "nt" else 0
_LINE = re.compile(r"L(\d+)")


def _name(label):
    return label.strip().lstrip(".").split("(")[0].strip()


class Live:
    def __init__(self, graph_json, root, watch, emit):
        self.root = os.path.normcase(os.path.abspath(root))
        self.watch = watch.lower()
        self.emit = emit
        self.pyspy = shutil.which("py-spy")
        self.pids, self.on, self.stopped, self.interval = {}, False, False, 0.03
        with open(graph_json, encoding="utf-8") as f:
            nodes = json.load(f)["nodes"]
        # rel file (lowercase) -> sorted [(line, idx, name)], plus the file's own node for module-level frames
        self.by_file, self.file_node = {}, {}
        for i, n in enumerate(nodes):
            src = (n.get("source_file") or "").replace("\\", "/").lower()
            if not src:
                continue
            m = _LINE.match(n.get("source_location") or "")
            label = n.get("label") or ""
            if label.lower() == src.rsplit("/", 1)[-1]:
                self.file_node[src] = i
            if m:
                self.by_file.setdefault(src, []).append((int(m.group(1)), i, _name(label)))
        for v in self.by_file.values():
            v.sort()
        self.starts = {f: [x[0] for x in v] for f, v in self.by_file.items()}

    def start(self):
        threading.Thread(target=self._finder, daemon=True).start()

    def _finder(self):
        me = os.getpid()
        while not self.stopped:
            found = set()
            for p in psutil.process_iter(["pid", "name", "cmdline"]):
                try:
                    if p.info["pid"] == me or "python" not in (p.info["name"] or "").lower():
                        continue
                    if self.watch in " ".join(p.info["cmdline"] or []).lower():
                        found.add(p.info["pid"])
                except (psutil.Error, TypeError):
                    pass
            for pid in list(found):
                try:
                    found.update(c.pid for c in psutil.Process(pid).children(recursive=True) if "python" in c.name().lower())
                except psutil.Error:
                    pass
            for pid in found - set(self.pids):
                self.pids[pid] = True
                threading.Thread(target=self._sample, args=(pid,), daemon=True).start()
            if bool(found) != self.on:
                self.on = bool(found)
                self.emit({"type": "live", "on": self.on, "pids": sorted(found)})
            time.sleep(1.5)

    def node_for(self, filename, func, line):
        f = os.path.normcase(os.path.abspath(filename))
        if not f.startswith(self.root):
            return None
        rel = os.path.relpath(f, self.root).replace("\\", "/").lower()
        if func == "<module>" or rel not in self.by_file:
            return self.file_node.get(rel)
        defs, starts = self.by_file[rel], self.starts[rel]
        hi = bisect_right(starts, line) - 1
        for k in range(hi, -1, -1):  # nearest def above the line with the frame's own name
            if defs[k][2] == func:
                return defs[k][1]
        return defs[hi][1] if hi >= 0 else self.file_node.get(rel)

    def _sample(self, pid):
        prev, fails = set(), 0
        while not self.stopped and psutil.pid_exists(pid) and fails < 5:
            try:
                out = subprocess.run([self.pyspy, "dump", "--pid", str(pid), "--json", "--nonblocking"],
                                     capture_output=True, text=True, timeout=5, creationflags=NO_WINDOW)
                threads = json.loads(out.stdout) if out.returncode == 0 else None
            except Exception:
                threads = None
            if threads is None:
                fails += 1
                time.sleep(1)
                continue
            fails = 0
            pairs, fire = set(), set()
            for t in threads:
                if not t.get("active"):
                    continue
                chain = []
                for fr in reversed(t.get("frames") or []):  # outermost -> innermost
                    idx = self.node_for(fr["filename"], fr["name"], fr["line"])
                    if idx is not None and (not chain or chain[-1] != idx):
                        chain.append(idx)
                fire.update(chain)
                pairs.update(zip(chain, chain[1:]))
            new, prev = pairs - prev, pairs
            if fire or new:
                self.emit({"type": "pulse", "fire": list(fire), "travel": [list(p) for p in new]})
            time.sleep(self.interval)
        self.pids.pop(pid, None)
