"""Maps a running stack frame (file, function, line) to the galaxy node index it belongs to."""
import json
import os
import re
from bisect import bisect_right

_LINE = re.compile(r"L(\d+)")


def _name(label):
    return label.strip().lstrip(".").split("(")[0].strip()


class NodeMapper:
    def __init__(self, graph_json, root):
        self.root = os.path.normcase(os.path.abspath(root))
        with open(graph_json, encoding="utf-8") as f:
            nodes = json.load(f)["nodes"]
        # rel file (lowercase) -> sorted [(line, idx, name)], plus the file's own node for module-level frames
        self.by_file, self.file_node = {}, {}
        for i, n in enumerate(nodes):
            src = (n.get("source_file") or "").replace("\\", "/").lower()
            if not src:
                continue
            label = n.get("label") or ""
            if label.lower() == src.rsplit("/", 1)[-1]:
                self.file_node[src] = i
            m = _LINE.match(n.get("source_location") or "")
            if m:
                self.by_file.setdefault(src, []).append((int(m.group(1)), i, _name(label)))
        for v in self.by_file.values():
            v.sort()
        self.starts = {f: [x[0] for x in v] for f, v in self.by_file.items()}
        self._cache = {}

    def node_for(self, filename, func, line, exact_def=False):
        key = (filename, func, line, exact_def)
        if key in self._cache:
            return self._cache[key]
        idx = self._lookup(filename, func.rsplit(".", 1)[-1], line, exact_def)
        if len(self._cache) < 200_000:
            self._cache[key] = idx
        return idx

    def _lookup(self, filename, func, line, exact_def):
        f = os.path.normcase(os.path.abspath(filename))
        if not f.startswith(self.root):
            return None
        rel = os.path.relpath(f, self.root).replace("\\", "/").lower()
        if func == "<module>" or rel not in self.by_file:
            return self.file_node.get(rel)
        defs, starts = self.by_file[rel], self.starts[rel]
        if exact_def:
            # a traced call knows its own def line (decorators can shift it by a few): closest same-name def wins
            same = [d for d in defs if d[2] == func]
            if same:
                return min(same, key=lambda d: abs(d[0] - line))[1]
        hi = bisect_right(starts, line) - 1
        for k in range(hi, -1, -1):  # nearest def above the line with the frame's own name
            if defs[k][2] == func:
                return defs[k][1]
        return defs[hi][1] if hi >= 0 else self.file_node.get(rel)

    def chain(self, frames):
        """frames outermost -> innermost as (filename, function, line); returns node indices without repeats."""
        out = []
        for fn, func, line in frames:
            idx = self.node_for(fn, func, line)
            if idx is not None and (not out or out[-1] != idx):
                out.append(idx)
        return out
