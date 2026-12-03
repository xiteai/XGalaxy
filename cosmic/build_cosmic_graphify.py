import collections
import html as htmlmod
import json
import math
import os
import re
import subprocess
import sys
import time
import numpy as np

# Set by XGalaxy (xgalaxy/app.py), or from the command line: build_cosmic_graphify.py graph.json out.html [project folder]
GRAPH_JSON = None
OUT_HTML = None
PROJECT_ROOT = None      # the mapped folder: names and repo facts come from it
PROJECT_NAME = None      # shown in the header; defaults to the folder name
LAYER_RULES = None       # optional [[path prefix, colour slot], ...], first match wins; default: the project's own folders
HERO_PREFIXES = None     # optional: path prefixes the brightest hub stars may come from
HERO_MIN_DEGREE = None   # optional: links a hub needs to flare; default: the top 0.5% of the project

PALETTE = [
    "#ff5533",
    "#3898ff",
    "#26d97f",
    "#f5c542",
    "#b87aff",
    "#ff8c38",
    "#ff3b6b",
    "#8ea8c3",  # 7: root files, small folders, external / stdlib
]
GROUP_SLOTS = [3, 1, 6, 4, 0, 2, 5]  # colour slot for the largest folder, the next, ...
SKIP_PARTS = {"vendor", "node_modules", "dist", "build", "public", "site-packages", "__pycache__", "third_party"}
CODE_EXT = {".py", ".pyi", ".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs", ".go", ".rs", ".java", ".kt", ".c", ".h",
            ".cc", ".cpp", ".hpp", ".cs", ".rb", ".php", ".swift", ".scala", ".lua", ".sh", ".css", ".scss", ".vue",
            ".svelte", ".dart", ".m", ".mm", ".r", ".jl", ".ex", ".exs", ".zig"}


def area_of(src, split):
    """A file's subsystem: its top-level folder, or top/sub when that folder holds over a third of the code."""
    parts = src.split("/")
    if len(parts) == 1:
        return None
    if parts[0] in split and len(parts) > 2:
        return parts[0] + "/" + parts[1]
    return parts[0]


def folder_groups(raw_nodes):
    paths = [(n.get("source_file") or "").replace("\\", "/") for n in raw_nodes if n.get("source_file") and not n.get("external")]
    top = collections.Counter(q.split("/")[0] for q in paths if "/" in q)
    split = {d for d, c in top.items() if c > max(1, len(paths)) / 3}
    counts = collections.Counter(a for a in (area_of(q, split) for q in paths) if a)
    slots = {a: GROUP_SLOTS[k] for k, (a, _) in enumerate(counts.most_common(len(GROUP_SLOTS)))}
    return slots, split


def classify_layer(src: str, is_ext: bool, slots, split) -> int:
    if is_ext or not src:
        return 7
    s = src.replace("\\", "/")
    if LAYER_RULES:
        for prefix, slot in LAYER_RULES:
            if s.startswith(prefix):
                return int(slot)
        return 7
    return slots.get(area_of(s, split), 7)


def _git(root, *args):
    try:
        r = subprocess.run(["git", "-C", root, *args], capture_output=True, timeout=120,
                           creationflags=0x08000000 if os.name == "nt" else 0)
        return r.stdout.decode("utf-8", "ignore") if r.returncode == 0 else None
    except Exception:
        return None


def list_files(root):
    out = _git(root, "ls-files", "-co", "--exclude-standard", "-z")
    if out is not None:
        return [f for f in out.split("\0") if f]
    files = []
    for dp, dns, fns in os.walk(root):
        dns[:] = [d for d in dns if not d.startswith(".") and d not in SKIP_PARTS and d not in {"venv", ".venv", "env"}]
        files += [os.path.relpath(os.path.join(dp, f), root).replace("\\", "/") for f in fns]
    return files


def _tokens(chars):
    t = chars / 4  # rough: about four characters per token
    return f"{t / 1e6:.2f}M" if t >= 1e6 else f"{t / 1e3:.0f}K"


def repo_facts(root):
    """Real numbers from the project's files and git history (per-file line counts are returned for the report)."""
    R = collections.Counter()
    lines_of, dirs, chars = {}, set(), 0
    files = list_files(root) if root else []
    for rel in files:
        R["total_files"] += 1
        d = os.path.dirname(rel)
        while d:
            dirs.add(d)
            d = os.path.dirname(d)
        try:
            with open(os.path.join(root, rel), "rb") as f:
                raw = f.read(4_000_001)
        except OSError:
            continue
        if len(raw) > 4_000_000 or b"\0" in raw[:8192]:
            continue
        text = raw.decode("utf-8", "ignore")
        R["text_files"] += 1
        n = text.count("\n") + (1 if text and not text.endswith("\n") else 0)
        lines_of[rel] = n
        R["total_lines"] += n
        chars += len(text)
        ext = os.path.splitext(rel)[1].lower()
        low = rel.lower()
        if ext in CODE_EXT:
            R["code_files"] += 1
            R["code_lines"] += sum(1 for ln in text.splitlines() if ln.strip())
        name = os.path.basename(low)
        if ext == ".py":
            R["python_files"] += 1
            R["python_lines"] += n
            R["python_classes"] += len(re.findall(r"(?m)^[ \t]*class\s", text))
            R["python_functions"] += len(re.findall(r"(?m)^[ \t]*(?:async\s+)?def\s", text))
            R["python_tests"] += len(re.findall(r"(?m)^[ \t]*(?:async\s+)?def\s+test", text))
        elif ext in (".ts", ".tsx"):
            R["ts_files"] += 1
            R["ts_lines"] += n
            R["tsx_files"] += ext == ".tsx"
        elif ext in (".css", ".scss"):
            R["css_files"] += 1
            R["css_lines"] += n
        elif ext in (".md", ".mdx", ".rst"):
            R["md_files"] += 1
            R["md_lines"] += n
        if ext in CODE_EXT and ("test" in low.split("/")[:-1] or "tests" in low.split("/")[:-1] or name.startswith("test_")
                                or re.search(r"[._-](test|spec)\.", name)):
            R["test_files"] += 1
    commits = (_git(root, "rev-list", "--count", "HEAD") or "").strip() if root else ""
    first = (_git(root, "log", "--reverse", "--format=%as", "--max-parents=0") or "").split() if root else []
    facts = {k: int(R[k]) for k in ("total_files", "text_files", "total_lines", "code_files", "code_lines", "python_files",
                                    "python_lines", "python_classes", "python_functions", "python_tests", "ts_files",
                                    "ts_lines", "tsx_files", "css_files", "css_lines", "md_files", "md_lines", "test_files")}
    facts.update(directories=len(dirs), tokens=_tokens(chars), commits=int(commits) if commits.isdigit() else 0,
                 started=first[0] if first else "—")
    return facts, lines_of


def main():
    t0 = time.time()
    with open(GRAPH_JSON, encoding="utf-8") as f:
        g = json.load(f)

    raw_nodes = g["nodes"]
    raw_links = g["links"]
    n_count = len(raw_nodes)

    id_to_idx = {n["id"]: i for i, n in enumerate(raw_nodes)}
    deg = np.zeros(n_count, dtype=np.int32)
    indeg = np.zeros(n_count, dtype=np.int32)
    is_ext_arr = np.array([1 if n.get("external") or not n.get("source_file") else 0 for n in raw_nodes], dtype=np.int8)

    src_idx, tgt_idx, edge_w = [], [], []
    extr_count = inf_count = 0

    REL_WEIGHTS = {
        "contains": 3.4, "method": 3.0, "declares": 2.6, "rationale_for": 2.4,
        "inherits": 2.0, "calls": 1.4, "re_exports": 1.1, "references": 1.0,
        "uses": 0.9, "indirect_call": 0.85, "imports_from": 0.55,
        "imports": 0.45, "dynamic_import": 0.35, "cites": 0.4,
    }

    for e in raw_links:
        si = id_to_idx.get(e["source"])
        ti = id_to_idx.get(e["target"])
        if si is None or ti is None or si == ti:
            continue
        deg[si] += 1
        deg[ti] += 1
        indeg[ti] += 1
        rel = e.get("relation") or "related"
        w = REL_WEIGHTS.get(rel, 1.0)
        if is_ext_arr[si] or is_ext_arr[ti]:
            w *= 0.12
        src_idx.append(si)
        tgt_idx.append(ti)
        edge_w.append(w)
        if e.get("confidence") == "INFERRED":
            inf_count += 1
        else:
            extr_count += 1

    src_arr = np.array(src_idx, dtype=np.int32)
    tgt_arr = np.array(tgt_idx, dtype=np.int32)
    w_arr = np.array(edge_w, dtype=np.float32)

    layers = np.zeros(n_count, dtype=np.int32)
    comms = np.zeros(n_count, dtype=np.int32)
    comm_nodes = collections.defaultdict(list)
    slots, split = folder_groups(raw_nodes)
    for i, n in enumerate(raw_nodes):
        s = (n.get("source_file") or "").replace("\\", "/")
        layers[i] = classify_layer(s, bool(n.get("external")), slots, split)
        c = int(n.get("community", 0))
        comms[i] = c
        comm_nodes[c].append(i)

    rng = np.random.default_rng(23)
    layer_angles = np.array([0.12, -1.62, -2.55, 0.85, 2.25, 1.50, -0.78, 2.95], dtype=np.float32)
    comm_ids = sorted(comm_nodes.keys())
    comm_center = {}
    for rank, c in enumerate(comm_ids):
        idxs = comm_nodes[c]
        dom_l = collections.Counter(int(layers[i]) for i in idxs).most_common(1)[0][0]
        ang = layer_angles[dom_l] + rng.normal(0.0, 0.58)
        rad = 260.0 + math.sqrt(rank + 1) * 92.0 + rng.uniform(-95, 95)
        comm_center[c] = (math.cos(ang) * rad * 1.48, math.sin(ang) * rad * 0.96)

    pos = np.zeros((n_count, 2), dtype=np.float32)
    for i in range(n_count):
        cx, cy = comm_center[int(comms[i])]
        jitter = 24.0 if deg[i] > 3 else 78.0
        ang = rng.uniform(0, 2 * math.pi)
        r = abs(rng.normal(0, jitter))
        pos[i, 0] = cx + math.cos(ang) * r
        pos[i, 1] = cy + math.sin(ang) * r

    vel = np.zeros_like(pos)
    deg_mass = 1.0 + np.log1p(deg).astype(np.float32) * 1.15
    hub_damp = 1.0 / (1.0 + 0.06 * np.maximum(deg[src_arr], deg[tgt_arr]))
    eff_w = w_arr * hub_damp

    G_RES = 140
    for step in range(180):
        forces = np.zeros_like(pos)
        diff = pos[tgt_arr] - pos[src_arr]
        dist = np.sqrt(diff[:, 0] ** 2 + diff[:, 1] ** 2) + 1e-4
        rest = np.where(w_arr > 1.8, 16.0, 64.0)
        stretch = (dist - rest) / dist
        f_edge = diff * (stretch * eff_w * 0.068)[:, None]
        np.add.at(forces, src_arr, f_edge)
        np.add.at(forces, tgt_arr, -f_edge)

        pmin = pos.min(axis=0) - 40.0
        pmax = pos.max(axis=0) + 40.0
        span = np.maximum(pmax - pmin, 1.0)
        gx = np.clip(((pos[:, 0] - pmin[0]) / span[0] * (G_RES - 1)).astype(np.int32), 1, G_RES - 2)
        gy = np.clip(((pos[:, 1] - pmin[1]) / span[1] * (G_RES - 1)).astype(np.int32), 1, G_RES - 2)

        grid = np.zeros((G_RES, G_RES), dtype=np.float32)
        np.add.at(grid, (gx, gy), deg_mass)

        sm = grid.copy()
        for _ in range(4):
            sm = (
                sm
                + np.roll(sm, 1, 0) + np.roll(sm, -1, 0)
                + np.roll(sm, 1, 1) + np.roll(sm, -1, 1)
                + np.roll(np.roll(sm, 1, 0), 1, 1) + np.roll(np.roll(sm, -1, 0), -1, 1)
                + np.roll(np.roll(sm, 1, 0), -1, 1) + np.roll(np.roll(sm, -1, 0), 1, 1)
            ) / 9.0

        grad_x = (sm[gx + 1, gy] - sm[gx - 1, gy]) * 0.5
        grad_y = (sm[gx, gy + 1] - sm[gx, gy - 1]) * 0.5
        rep_scale = 58.0 if step < 115 else 38.0
        forces[:, 0] -= grad_x * rep_scale
        forces[:, 1] -= grad_y * rep_scale

        cell_rep = grid[gx, gy]
        micro_ang = (np.arange(n_count, dtype=np.float32) * 2.399963)
        micro_push = np.minimum(18.0, np.sqrt(np.maximum(0.0, cell_rep - 1.0)) * 1.75)
        forces[:, 0] += np.cos(micro_ang) * micro_push
        forces[:, 1] += np.sin(micro_ang) * micro_push

        r_dist = np.sqrt(pos[:, 0] ** 2 + pos[:, 1] ** 2) + 1.0
        grav = np.where(deg == 0, 0.0042, 0.0018) / (1.0 + r_dist / 950.0)
        forces -= pos * grav[:, None]

        cool = max(0.16, 1.0 - step / 210.0)
        vel = vel * 0.68 + forces * 0.35
        speed = np.sqrt(vel[:, 0] ** 2 + vel[:, 1] ** 2) + 1e-6
        max_step = 48.0 * cool
        scale = np.minimum(1.0, max_step / speed)
        pos += vel * scale[:, None]

    pos -= np.median(pos, axis=0)

    comm_z_base = {c: float(math.sin(c * 1.618) * 180.0) for c in comm_ids}
    pos_z = np.zeros(n_count, dtype=np.float32)
    for i in range(n_count):
        hub_lift = min(220.0, math.sqrt(float(deg[i])) * 16.0)
        pos_z[i] = comm_z_base[int(comms[i])] * 0.65 + hub_lift + float(rng.normal(0.0, 38.0))

    comm_xy = {}
    for c, idxs in comm_nodes.items():
        pts = pos[idxs]
        comm_xy[c] = (float(pts[:, 0].mean()), float(pts[:, 1].mean()))

    in_proj = [i for i in range(n_count) if not is_ext_arr[i]]
    min_deg = HERO_MIN_DEGREE or (max(8, int(np.percentile(deg[in_proj], 99.5))) if in_proj else 8)
    def hero_ok(s):
        if HERO_PREFIXES:
            return any(s.startswith(p) for p in HERO_PREFIXES)
        return bool(s) and not (set(s.lower().split("/")[:-1]) & SKIP_PARTS)
    candidates = []
    for i, n in enumerate(raw_nodes):
        s = (n.get("source_file") or "").replace("\\", "/")
        if hero_ok(s) and "vendor/" not in s and deg[i] >= min_deg:
            d_center = math.hypot(float(pos[i, 0]), float(pos[i, 1]))
            candidates.append((deg[i] - d_center * 0.06, i))
    candidates.sort(reverse=True)
    hero_idx = candidates[0][1] if candidates else int(np.argmax(deg))
    top_flares = {idx for _, idx in candidates[:8]}

    # Top hubs for Report sheet
    top_hubs_report = [
        {
            "idx": int(idx),
            "label": raw_nodes[idx].get("label", ""),
            "src": (raw_nodes[idx].get("source_file") or "").replace("\\", "/"),
            "deg": int(deg[idx]),
            "indeg": int(indeg[idx]),
            "color": PALETTE[int(layers[idx])],
        }
        for _, idx in candidates[:12]
    ]

    # Subsystems for the Report sheet: the project's own folders, with real file and line counts
    R, lines_of = repo_facts(PROJECT_ROOT)
    area_nodes, area_files, area_layers = collections.Counter(), collections.defaultdict(set), collections.defaultdict(collections.Counter)
    for i, n in enumerate(raw_nodes):
        s = (n.get("source_file") or "").replace("\\", "/")
        if not s or is_ext_arr[i]:
            continue
        a = area_of(s, split) or "root files"
        area_nodes[a] += 1
        area_files[a].add(s)
        area_layers[a][int(layers[i])] += 1
    areas = [{"name": a, "nodes": c, "files": len(area_files[a]), "lines": sum(lines_of.get(f, 0) for f in area_files[a]),
              "color": PALETTE[area_layers[a].most_common(1)[0][0]]} for a, c in area_nodes.most_common(8)]

    FT_MAP = {"code": 0, "rationale": 1, "concept": 2}
    nodes_out = []
    for i, n in enumerate(raw_nodes):
        s = (n.get("source_file") or "").replace("\\", "/")
        lbl = n.get("label") or n["id"]
        if len(lbl) > 85:
            lbl = lbl[:82] + "..."
        nodes_out.append([
            lbl, s, n.get("source_location") or "",
            FT_MAP.get(n.get("file_type") or "code", 0),
            int(comms[i]), int(layers[i]), int(deg[i]), int(indeg[i]),
            round(float(pos[i, 0]), 1), round(float(pos[i, 1]), 1), round(float(pos_z[i]), 1),
            1 if i in top_flares else 0,
        ])

    seen_pairs = set()
    backbone, cross = [], []
    for si, ti in zip(src_idx, tgt_idx):
        a, b = (si, ti) if si < ti else (ti, si)
        if (a, b) in seen_pairs:
            continue
        seen_pairs.add((a, b))
        if is_ext_arr[si] or is_ext_arr[ti]:
            continue
        is_intra = 1 if comms[si] == comms[ti] else 0
        score = int(deg[si] + deg[ti])
        if is_intra:
            backbone.append((score, si, ti, 1))
        else:
            cross.append((score, si, ti, 0))
    backbone.sort(reverse=True)
    cross.sort(reverse=True)
    selected_edges = backbone[:20000] + cross[:6000]

    draw_edges = []
    for _, si, ti, intra in selected_edges:
        mx = (float(pos[si, 0]) + float(pos[ti, 0])) * 0.5
        my = (float(pos[si, 1]) + float(pos[ti, 1])) * 0.5
        if intra:
            ccx, ccy = comm_xy[int(comms[si])]
            dx = float(pos[ti, 0]) - float(pos[si, 0])
            dy = float(pos[ti, 1]) - float(pos[si, 1])
            ctrl_x = mx * 0.78 + ccx * 0.22 - dy * 0.08
            ctrl_y = my * 0.78 + ccy * 0.22 + dx * 0.08
        else:
            ctrl_x = mx * 0.80
            ctrl_y = my * 0.80
        draw_edges.append([si, ti, intra, round(ctrl_x, 1), round(ctrl_y, 1)])

    all_pairs_for_adj = [[si, ti] for si, ti in zip(src_idx, tgt_idx)]

    meta = {
        "total_nodes": n_count,
        "total_edges": len(raw_links),
        "unique_edges": len(seen_pairs),
        "code_nodes": sum(1 for n in raw_nodes if (n.get("file_type") or "code") == "code"),
        "rationale_nodes": sum(1 for n in raw_nodes if n.get("file_type") == "rationale"),
        "concept_nodes": sum(1 for n in raw_nodes if n.get("file_type") == "concept"),
        "communities": len(comm_ids),
        "files_mapped": len({(n.get("source_file") or "").replace("\\", "/") for n in raw_nodes if n.get("source_file")}),
        "scanned_files": R["code_files"],
        "extracted_pct": round(extr_count / max(1, extr_count + inf_count) * 100),
        "inferred_pct": round(inf_count / max(1, extr_count + inf_count) * 100),
        "hero_idx": int(hero_idx),
        "palette": PALETTE,
        "top_hubs": top_hubs_report,
        "areas": areas,
        "repo": R,
    }

    payload = {
        "meta": meta,
        "nodes": nodes_out,
        "draw_edges": draw_edges,
        "adj_edges": all_pairs_for_adj,
    }
    name = PROJECT_NAME or (os.path.basename(os.path.normpath(PROJECT_ROOT)) if PROJECT_ROOT else "Codebase")
    slug = re.sub(r"[^A-Za-z0-9_-]+", "-", name).strip("-") or "codebase"
    html = (HTML_TEMPLATE.replace("__PROJECT__", htmlmod.escape(name)).replace("__SLUG__", slug)
            .replace("__NODES__", f"{n_count:,}")
            .replace("__GRAPH_DATA__", json.dumps(payload, separators=(",", ":"))))
    with open(OUT_HTML, "w", encoding="utf-8") as f:
        f.write(html)
    print(f"Wrote {OUT_HTML} ({os.path.getsize(OUT_HTML)/1024/1024:.2f} MB) in {time.time()-t0:.2f}s")


HTML_TEMPLATE = r"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>__PROJECT__ · XGalaxy</title>
<style>
  * { box-sizing: border-box; margin: 0; padding: 0; }
  html, body {
    width: 100%; height: 100%; overflow: hidden;
    background: #000000; color: #f5f5f7;
    font-family: -apple-system, BlinkMacSystemFont, "SF Pro Display", "SF Pro Text", "Inter", system-ui, sans-serif;
    -webkit-font-smoothing: antialiased;
    user-select: none;
  }
  canvas { position: fixed; inset: 0; width: 100%; height: 100%; display: block; cursor: grab; }
  canvas:active { cursor: grabbing; }

  /* Clean Apple / Swiss Editorial Stamp — zero glowing AI dots, zero slop */
  #stamp {
    position: fixed; top: 28px; left: 32px; z-index: 10;
    pointer-events: none; transition: opacity .25s ease;
  }
  .s-kicker {
    font-size: 10.5px; letter-spacing: 0.14em; text-transform: uppercase;
    color: rgba(255,255,255,0.40); font-weight: 500;
  }
  .s-hero {
    margin-top: 6px; display: flex; align-items: baseline; gap: 10px;
  }
  .s-num {
    font-size: 26px; font-weight: 500; letter-spacing: -0.035em;
    color: #f5f5f7; font-variant-numeric: tabular-nums;
  }
  .s-unit {
    font-size: 14px; font-weight: 400; color: rgba(255,255,255,0.52);
    letter-spacing: -0.01em;
  }
  .s-line {
    margin-top: 5px; font-size: 11.5px; color: rgba(255,255,255,0.42);
    font-variant-numeric: tabular-nums; letter-spacing: -0.005em;
  }
  .s-line b { color: rgba(255,255,255,0.72); font-weight: 500; }

  /* Whisper-quiet top-right links */
  #actions {
    position: fixed; top: 28px; right: 32px; z-index: 10;
    display: flex; gap: 22px; align-items: center;
    font-size: 12px; color: rgba(255,255,255,0.36); letter-spacing: -0.01em;
    transition: opacity .25s ease;
  }
  #actions span { cursor: pointer; transition: color .15s ease; }
  #actions span:hover { color: #f5f5f7; }

  /* Minimalist Swiss Callout Card */
  #callout {
    position: fixed; z-index: 15; pointer-events: none;
    background: rgba(8, 9, 12, 0.94);
    border: 1px solid rgba(255, 255, 255, 0.14);
    border-radius: 8px; padding: 11px 15px;
    max-width: 345px;
    box-shadow: 0 14px 36px rgba(0, 0, 0, 0.88);
    transition: opacity 0.28s ease;
    will-change: transform, opacity;
  }
  .c-title { font-size: 13.5px; font-weight: 600; letter-spacing: -0.01em; word-break: break-word; }
  .c-desc { font-size: 12px; color: rgba(255,255,255,0.84); margin-top: 3px; font-variant-numeric: tabular-nums; }
  .c-meta { font-size: 11px; color: rgba(255,255,255,0.44); margin-top: 4px; word-break: break-all; }

  /* Spotlight Search */
  #spotlight-bg {
    position: fixed; inset: 0; background: rgba(0,0,0,0.68);
    display: none; z-index: 40;
    align-items: flex-start; justify-content: center; padding-top: 14vh;
  }
  #spotlight-bg.open { display: flex; }
  #spotlight {
    width: min(520px, calc(100vw - 32px));
    background: rgba(13, 15, 20, 0.98);
    border: 1px solid rgba(255,255,255,0.14);
    border-radius: 12px; overflow: hidden;
    box-shadow: 0 32px 80px rgba(0,0,0,0.92);
  }
  #sp-input {
    width: 100%; background: transparent; border: 0; outline: 0;
    padding: 15px 18px; color: #fff; font-size: 14.5px;
    border-bottom: 1px solid rgba(255,255,255,0.08);
  }
  #sp-input::placeholder { color: rgba(255,255,255,0.34); }
  #sp-list { max-height: 340px; overflow-y: auto; }
  .sp-row {
    display: flex; align-items: center; justify-content: space-between; gap: 12px;
    padding: 9px 18px; cursor: pointer; font-size: 13px;
  }
  .sp-row:hover { background: rgba(255,255,255,0.06); }
  .sp-name { color: #f5f5f7; font-weight: 500; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
  .sp-path { font-size: 11px; color: rgba(255,255,255,0.42); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
  .sp-deg { font-size: 11px; color: rgba(255,255,255,0.45); font-variant-numeric: tabular-nums; flex-shrink: 0; }

  /* Clean Swiss Architecture & Graphify Report Sheet */
  #report-bg {
    position: fixed; inset: 0; background: rgba(0,0,0,0.72);
    display: none; z-index: 40;
    align-items: center; justify-content: center; padding: 24px;
  }
  #report-bg.open { display: flex; }
  #report-sheet {
    width: min(860px, 100%); max-height: min(86vh, 760px);
    overflow-y: auto;
    background: #0a0c10;
    border: 1px solid rgba(255,255,255,0.12);
    border-radius: 14px; padding: 28px 32px;
    box-shadow: 0 36px 90px rgba(0,0,0,0.95);
  }
  #report-sheet::-webkit-scrollbar { width: 6px; }
  #report-sheet::-webkit-scrollbar-thumb { background: rgba(255,255,255,0.14); border-radius: 99px; }
  .r-top { display: flex; align-items: flex-start; justify-content: space-between; gap: 16px; padding-bottom: 18px; border-bottom: 1px solid rgba(255,255,255,0.08); }
  .r-kicker { font-size: 10.5px; letter-spacing: 0.14em; text-transform: uppercase; color: rgba(255,255,255,0.40); }
  .r-title { font-size: 20px; font-weight: 600; letter-spacing: -0.025em; color: #f5f5f7; margin-top: 4px; }
  .r-close {
    background: transparent; border: 1px solid rgba(255,255,255,0.12); color: rgba(255,255,255,0.6);
    border-radius: 999px; padding: 5px 12px; font-size: 11.5px; cursor: pointer;
  }
  .r-close:hover { color: #fff; border-color: rgba(255,255,255,0.3); }

  .r-kpis {
    display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 16px;
    padding: 20px 0; border-bottom: 1px solid rgba(255,255,255,0.08);
  }
  @media (max-width: 700px) { .r-kpis, .r-cols { grid-template-columns: 1fr !important; } }
  .r-val { font-size: 24px; font-weight: 500; letter-spacing: -0.03em; color: #f5f5f7; font-variant-numeric: tabular-nums; }
  .r-lbl { font-size: 11.5px; color: rgba(255,255,255,0.52); margin-top: 2px; }
  .r-sub { font-size: 11px; color: rgba(255,255,255,0.34); margin-top: 2px; font-variant-numeric: tabular-nums; }

  .r-cols { display: grid; grid-template-columns: 1fr 1fr; gap: 28px; padding-top: 20px; }
  .r-sec h3 {
    font-size: 11px; text-transform: uppercase; letter-spacing: 0.1em;
    color: rgba(255,255,255,0.42); font-weight: 600; margin-bottom: 12px;
  }
  .r-table { display: grid; gap: 7px; font-size: 12px; font-variant-numeric: tabular-nums; }
  .r-tr { display: flex; justify-content: space-between; align-items: baseline; padding-bottom: 6px; border-bottom: 1px solid rgba(255,255,255,0.05); }
  .r-tr span { color: rgba(255,255,255,0.56); }
  .r-tr b { color: #f5f5f7; font-weight: 500; }

  .r-bar-row { margin-bottom: 10px; font-size: 12px; font-variant-numeric: tabular-nums; }
  .r-bar-top { display: flex; justify-content: space-between; margin-bottom: 4px; }
  .r-bar-top span { color: rgba(255,255,255,0.82); }
  .r-bar-top small { color: rgba(255,255,255,0.44); font-size: 11px; }
  .r-track { height: 3px; background: rgba(255,255,255,0.07); border-radius: 99px; overflow: hidden; }
  .r-fill { height: 100%; border-radius: 99px; opacity: 0.85; }

  .r-hub {
    display: flex; justify-content: space-between; align-items: center; gap: 10px;
    padding: 6px 8px; margin: 0 -8px; border-radius: 7px; cursor: pointer; font-size: 12px;
  }
  .r-hub:hover { background: rgba(255,255,255,0.05); }
  .r-hub-n { color: #f5f5f7; font-weight: 500; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
  .r-hub-s { color: rgba(255,255,255,0.38); font-size: 11px; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
  .r-hub-v { color: rgba(255,255,255,0.55); font-variant-numeric: tabular-nums; font-size: 11.5px; flex-shrink: 0; }

  .ui-hidden #stamp, .ui-hidden #actions, .ui-hidden #callout { opacity: 0; pointer-events: none; }
</style>
</head>
<body>
<canvas id="canvas"></canvas>

<div id="stamp">
  <div class="s-kicker">__PROJECT__ · Graphify AST</div>
  <div class="s-hero">
    <span class="s-num" id="s-num">__NODES__</span>
    <span class="s-unit">nodes</span>
  </div>
  <div class="s-line" id="s-line1"></div>
  <div class="s-line" id="s-line2"></div>
</div>

<div id="actions">
  <span id="act-search">Search</span>
  <span id="act-report">Report</span>
  <span id="act-export">4K PNG</span>
  <span id="act-reset">Reset</span>
  <span id="act-hide">Clean</span>
</div>

<div id="callout">
  <div class="c-title" id="c-title"></div>
  <div class="c-desc" id="c-desc"></div>
  <div class="c-meta" id="c-meta"></div>
</div>

<div id="spotlight-bg">
  <div id="spotlight">
    <input id="sp-input" type="text" placeholder="Search __NODES__ nodes or files…">
    <div id="sp-list"></div>
  </div>
</div>

<div id="report-bg">
  <div id="report-sheet"></div>
</div>

<script>
const DATA = __GRAPH_DATA__;
const { meta, nodes, draw_edges, adj_edges } = DATA;
const PALETTE = meta.palette;
const R = meta.repo;

function hexToRgb(hex) {
  const n = parseInt(hex.slice(1), 16);
  return [(n >> 16 & 255) / 255, (n >> 8 & 255) / 255, (n & 255) / 255];
}
const PAL_RGB = PALETTE.map(hexToRgb);

// Clean editorial telemetry (both Graphify counts + real repo LOC & files)
document.getElementById("s-num").textContent = meta.total_nodes.toLocaleString();
document.getElementById("s-line1").innerHTML =
  `<b>${meta.total_edges.toLocaleString()}</b> edges · <b>${meta.communities}</b> communities · <b>${meta.extracted_pct}%</b> AST extracted`;
document.getElementById("s-line2").innerHTML =
  `<b>${R.total_files.toLocaleString()}</b> repo files · <b>${R.total_lines.toLocaleString()}</b> lines (${R.code_lines.toLocaleString()} LOC) · <b>${R.tokens}</b> tokens`;

// Build clean Swiss Report sheet
const maxAreaNodes = Math.max(...meta.areas.map(a => a.nodes));
document.getElementById("report-sheet").innerHTML = `
  <div class="r-top">
    <div>
      <div class="r-kicker">__PROJECT__ · Whole Codebase &amp; Graphify Report</div>
      <div class="r-title">Architecture Scale &amp; Extraction Proof</div>
    </div>
    <button class="r-close" id="r-close-btn">Esc</button>
  </div>

  <div class="r-kpis">
    <div>
      <div class="r-val">${meta.total_nodes.toLocaleString()}</div>
      <div class="r-lbl">Graphify Nodes</div>
      <div class="r-sub">${meta.code_nodes.toLocaleString()} code · ${meta.rationale_nodes.toLocaleString()} rationale · ${meta.concept_nodes.toLocaleString()} concept</div>
    </div>
    <div>
      <div class="r-val">${R.total_lines.toLocaleString()}</div>
      <div class="r-lbl">Total Lines</div>
      <div class="r-sub">${R.code_lines.toLocaleString()} LOC · ${R.tokens} tokens</div>
    </div>
    <div>
      <div class="r-val">${R.total_files.toLocaleString()}</div>
      <div class="r-lbl">Repository Files</div>
      <div class="r-sub">${meta.scanned_files.toLocaleString()} code scanned · ${R.directories} folders</div>
    </div>
    <div>
      <div class="r-val">${meta.total_edges.toLocaleString()}</div>
      <div class="r-lbl">Graph Edges</div>
      <div class="r-sub">${meta.unique_edges.toLocaleString()} unique · ${meta.communities} communities</div>
    </div>
  </div>

  <div class="r-cols">
    <div class="r-sec">
      <h3>Codebase Breakdown</h3>
      <div class="r-table">
        <div class="r-tr"><span>Python</span><b>${R.python_files.toLocaleString()} files · ${R.python_lines.toLocaleString()} lines</b></div>
        <div class="r-tr"><span>Python symbols</span><b>${R.python_classes.toLocaleString()} classes · ${R.python_functions.toLocaleString()} functions</b></div>
        <div class="r-tr"><span>TypeScript &amp; React</span><b>${R.ts_files.toLocaleString()} files (${R.tsx_files} .tsx) · ${R.ts_lines.toLocaleString()} lines</b></div>
        <div class="r-tr"><span>CSS Stylesheets</span><b>${R.css_files} files · ${R.css_lines.toLocaleString()} lines</b></div>
        <div class="r-tr"><span>Tests</span><b>${R.test_files} files (${R.python_tests.toLocaleString()} Python tests)</b></div>
        <div class="r-tr"><span>Docs</span><b>${R.md_files.toLocaleString()} files · ${R.md_lines.toLocaleString()} lines</b></div>
        <div class="r-tr"><span>Git History</span><b>${R.commits.toLocaleString()} commits since ${R.started}</b></div>
        <div class="r-tr"><span>Graphify Confidence</span><b>${meta.extracted_pct}% AST extracted · ${meta.inferred_pct}% inferred</b></div>
      </div>

      <h3 style="margin-top:22px;">Top Subsystems</h3>
      ${meta.areas.map(a => `
        <div class="r-bar-row">
          <div class="r-bar-top">
            <span>${a.name}</span>
            <small>${a.nodes.toLocaleString()} nodes · ${a.files} files · ${a.lines.toLocaleString()} lines</small>
          </div>
          <div class="r-track"><div class="r-fill" style="width:${(a.nodes / maxAreaNodes * 100).toFixed(1)}%;background:${a.color}"></div></div>
        </div>
      `).join("")}
    </div>

    <div class="r-sec">
      <h3>Most Referenced Code Hubs (click to glide)</h3>
      ${meta.top_hubs.map(h => `
        <div class="r-hub" onclick="jumpFromReport(${h.idx})">
          <div style="min-width:0;">
            <div class="r-hub-n" style="color:${h.color}">${esc(h.label)}</div>
            <div class="r-hub-s">${esc(h.src)}</div>
          </div>
          <span class="r-hub-v">${h.deg} links</span>
        </div>
      `).join("")}
    </div>
  </div>
`;
document.getElementById("r-close-btn").onclick = () => closeModals();

const adj = Array.from({ length: nodes.length }, () => []);
for (let i = 0; i < adj_edges.length; i++) {
  const [s, t] = adj_edges[i];
  adj[s].push(t);
  adj[t].push(s);
}

let worldMinX = Infinity, worldMaxX = -Infinity, worldMinY = Infinity, worldMaxY = -Infinity;
const xs = [], ys = [];
for (let i = 0; i < nodes.length; i++) {
  const x = nodes[i][8], y = nodes[i][9];
  xs.push(x); ys.push(y);
  if (x < worldMinX) worldMinX = x; if (x > worldMaxX) worldMaxX = x;
  if (y < worldMinY) worldMinY = y; if (y > worldMaxY) worldMaxY = y;
}
xs.sort((a, b) => a - b); ys.sort((a, b) => a - b);
const fitMinX = xs[Math.floor(xs.length * 0.025)], fitMaxX = xs[Math.floor(xs.length * 0.975)];
const fitMinY = ys[Math.floor(ys.length * 0.025)], fitMaxY = ys[Math.floor(ys.length * 0.975)];

const GRID = 160;
const gridBuckets = Array.from({ length: GRID * GRID }, () => []);
const gSpanX = Math.max(1, worldMaxX - worldMinX), gSpanY = Math.max(1, worldMaxY - worldMinY);
for (let i = 0; i < nodes.length; i++) {
  const gx = Math.min(GRID - 1, Math.max(0, Math.floor((nodes[i][8] - worldMinX) / gSpanX * (GRID - 1))));
  const gy = Math.min(GRID - 1, Math.max(0, Math.floor((nodes[i][9] - worldMinY) / gSpanY * (GRID - 1))));
  gridBuckets[gy * GRID + gx].push(i);
}

const canvas = document.getElementById("canvas");
const gl = canvas.getContext("webgl", { antialias: true, alpha: false, powerPreference: "high-performance" });

let W = 0, H = 0, dpr = Math.min(1.5, window.devicePixelRatio || 1);
let cam = { x: 0, y: 0, z: 0.4 };
let tiltX = 0.035, tiltY = -0.045;
let anim = null;
let activeNode = null;
let hoveredNode = null;
let uiHidden = false;
let mouseX = -1, mouseY = -1, hoverDirty = false;
let isInteracting = false, settleTimer = null;

function project3D(wx, wy, wz) {
  const cy = Math.cos(tiltY), sy = Math.sin(tiltY);
  const cx = Math.cos(tiltX), sx = Math.sin(tiltX);
  const x1 = wx * cy + wz * sy;
  const z1 = -wx * sy + wz * cy;
  const y2 = wy * cx - z1 * sx;
  const z2 = wy * sx + z1 * cx;
  const persp = 1.0 + z2 * 0.00022;
  return [(x1 * persp - cam.x) * cam.z + W * 0.5, (y2 * persp - cam.y) * cam.z + H * 0.5];
}

let lineProg, pointProg, texProg;
let uCamL, uZoomL, uResL, uTiltL, aPosL, aColL;
let uCamP, uZoomP, uResP, uDprP, uTiltP, aPosP, aColP, aSzP, aFlareP;
let uQuadBoundsT, uCamT, uZoomT, uResT, uTexT, aPosT, aUvT;
let staticEdgeVBO, staticEdgeCount = 0;
let staticNodeVBO, staticNodeCount = 0;
let focusEdgeVBO, focusEdgeCount = 0;
let focusNodeVBO, focusNodeCount = 0;
let quadVBO, bakeTex = null, bakeReady = false;
const BAKE_PAD = 120;
const bakeX0 = worldMinX - BAKE_PAD, bakeX1 = worldMaxX + BAKE_PAD;
const bakeY0 = worldMinY - BAKE_PAD, bakeY1 = worldMaxY + BAKE_PAD;
const leaderVBO = gl ? gl.createBuffer() : null;
const leaderArr = new Float32Array(14);

if (gl) {
  const compile = (t, s) => { const sh = gl.createShader(t); gl.shaderSource(sh, s); gl.compileShader(sh); return sh; };
  const link = (vs, fs) => { const p = gl.createProgram(); gl.attachShader(p, compile(gl.VERTEX_SHADER, vs)); gl.attachShader(p, compile(gl.FRAGMENT_SHADER, fs)); gl.linkProgram(p); return p; };

  const ROT_GLSL = `
    vec3 rot3(vec3 p, vec2 tilt) {
      float cy = cos(tilt.y), sy = sin(tilt.y);
      float cx = cos(tilt.x), sx = sin(tilt.x);
      vec3 r1 = vec3(p.x * cy + p.z * sy, p.y, -p.x * sy + p.z * cy);
      return vec3(r1.x, r1.y * cx - r1.z * sx, r1.y * sx + r1.z * cx);
    }
  `;

  lineProg = link(
    `attribute vec3 a_pos; attribute vec4 a_col;
     uniform vec2 u_cam; uniform float u_zoom; uniform vec2 u_res; uniform vec2 u_tilt;
     varying vec4 v_col;
     ${ROT_GLSL}
     void main(){
       vec3 rp = rot3(a_pos, u_tilt);
       float persp = 1.0 + rp.z * 0.00022;
       vec2 sc = (rp.xy * persp - u_cam) * u_zoom + u_res * 0.5;
       vec2 clip = (sc / u_res) * 2.0 - 1.0;
       gl_Position = vec4(clip.x, -clip.y, 0.0, 1.0);
       float depthFade = clamp(0.72 + rp.z * 0.0012, 0.45, 1.15);
       float zoomBoost = clamp(1.0 + log(max(1.0, u_zoom)) * 0.48, 1.0, 2.2);
       v_col = vec4(a_col.rgb, min(0.85, a_col.a * depthFade * zoomBoost));
     }`,
    `precision mediump float; varying vec4 v_col;
     void main(){ gl_FragColor = v_col; }`
  );
  uCamL = gl.getUniformLocation(lineProg, "u_cam");
  uZoomL = gl.getUniformLocation(lineProg, "u_zoom");
  uResL = gl.getUniformLocation(lineProg, "u_res");
  uTiltL = gl.getUniformLocation(lineProg, "u_tilt");
  aPosL = gl.getAttribLocation(lineProg, "a_pos");
  aColL = gl.getAttribLocation(lineProg, "a_col");

  pointProg = link(
    `attribute vec3 a_pos; attribute vec3 a_col; attribute float a_sz; attribute float a_flare;
     uniform vec2 u_cam; uniform float u_zoom; uniform vec2 u_res; uniform float u_dpr; uniform vec2 u_tilt;
     varying vec3 v_col; varying float v_flare; varying float v_depth;
     ${ROT_GLSL}
     void main(){
       vec3 rp = rot3(a_pos, u_tilt);
       float persp = 1.0 + rp.z * 0.00022;
       vec2 sc = (rp.xy * persp - u_cam) * u_zoom + u_res * 0.5;
       vec2 clip = (sc / u_res) * 2.0 - 1.0;
       gl_Position = vec4(clip.x, -clip.y, 0.0, 1.0);
       float zf = (0.75 + log(1.0 + u_zoom) * 0.68) * persp;
       gl_PointSize = clamp(a_sz * zf * u_dpr, 2.0 * u_dpr, 56.0 * u_dpr);
       v_col = a_col;
       v_flare = a_flare;
       v_depth = clamp(0.68 + rp.z * 0.0014, 0.48, 1.15);
     }`,
    `precision mediump float; varying vec3 v_col; varying float v_flare; varying float v_depth;
     void main(){
       vec2 p = gl_PointCoord - vec2(0.5);
       float d = length(p) * 2.0;
       if (d > 1.0) discard;
       if (v_flare > 1.5) {
         float core = smoothstep(0.28, 0.12, d);
         float rim = smoothstep(0.36, 0.28, d) * (1.0 - smoothstep(0.28, 0.20, d));
         float halo = pow(max(0.0, 1.0 - d), 2.5) * 0.7;
         float spX = exp(-abs(p.y) * 26.0) * exp(-abs(p.x) * 4.5);
         float spY = exp(-abs(p.x) * 26.0) * exp(-abs(p.y) * 4.5);
         float flare = (spX + spY) * 0.85;
         vec3 col = mix(v_col, vec3(1.0), clamp(core * 0.55 + rim * 0.8 + flare * 0.6, 0.0, 1.0));
         gl_FragColor = vec4(col, clamp(core + halo + flare, 0.0, 1.0));
       } else if (v_flare > 0.5) {
         float core = smoothstep(0.30, 0.14, d);
         float halo = pow(max(0.0, 1.0 - d), 2.6) * 0.55;
         float spX = exp(-abs(p.y) * 32.0) * exp(-abs(p.x) * 6.0);
         float spY = exp(-abs(p.x) * 32.0) * exp(-abs(p.y) * 6.0);
         float flare = (spX + spY) * 0.55;
         vec3 col = mix(v_col, vec3(1.0), clamp(core * 0.4 + flare * 0.5, 0.0, 1.0));
         gl_FragColor = vec4(col, clamp(core + halo + flare, 0.0, 1.0) * v_depth);
       } else {
         float a = smoothstep(1.0, 0.42, d) * 0.92 * v_depth;
         gl_FragColor = vec4(v_col, a);
       }
     }`
  );
  uCamP = gl.getUniformLocation(pointProg, "u_cam");
  uZoomP = gl.getUniformLocation(pointProg, "u_zoom");
  uResP = gl.getUniformLocation(pointProg, "u_res");
  uDprP = gl.getUniformLocation(pointProg, "u_dpr");
  uTiltP = gl.getUniformLocation(pointProg, "u_tilt");
  aPosP = gl.getAttribLocation(pointProg, "a_pos");
  aColP = gl.getAttribLocation(pointProg, "a_col");
  aSzP = gl.getAttribLocation(pointProg, "a_sz");
  aFlareP = gl.getAttribLocation(pointProg, "a_flare");

  // Textured mipmapped quad shader: renders 2 triangles (<0.3ms = 120 FPS!) during glides & pan/zoom
  texProg = link(
    `attribute vec2 a_pos; attribute vec2 a_uv;
     uniform vec4 u_bounds; uniform vec2 u_cam; uniform float u_zoom; uniform vec2 u_res;
     varying vec2 v_uv;
     void main(){
       vec2 wp = mix(u_bounds.xy, u_bounds.zw, a_pos);
       vec2 sc = (wp - u_cam) * u_zoom + u_res * 0.5;
       vec2 clip = (sc / u_res) * 2.0 - 1.0;
       gl_Position = vec4(clip.x, -clip.y, 0.0, 1.0);
       v_uv = a_uv;
     }`,
    `precision mediump float; uniform sampler2D u_tex; varying vec2 v_uv;
     void main(){ gl_FragColor = texture2D(u_tex, v_uv); }`
  );
  uQuadBoundsT = gl.getUniformLocation(texProg, "u_bounds");
  uCamT = gl.getUniformLocation(texProg, "u_cam");
  uZoomT = gl.getUniformLocation(texProg, "u_zoom");
  uResT = gl.getUniformLocation(texProg, "u_res");
  uTexT = gl.getUniformLocation(texProg, "u_tex");
  aPosT = gl.getAttribLocation(texProg, "a_pos");
  aUvT = gl.getAttribLocation(texProg, "a_uv");

  const eArr = new Float32Array(draw_edges.length * 28);
  let ep = 0;
  for (let i = 0; i < draw_edges.length; i++) {
    const [s, t, intra, cx, cy] = draw_edges[i];
    const ns = nodes[s], nt = nodes[t];
    const cs = PAL_RGB[ns[5]], ct = PAL_RGB[nt[5]];
    const a = intra ? 0.14 : 0.055;
    const mx = 0.25 * ns[8] + 0.5 * cx + 0.25 * nt[8];
    const my = 0.25 * ns[9] + 0.5 * cy + 0.25 * nt[9];
    const mz = (ns[10] + nt[10]) * 0.5;
    const mr = (cs[0] + ct[0]) * 0.5, mg = (cs[1] + ct[1]) * 0.5, mb = (cs[2] + ct[2]) * 0.5;
    eArr[ep++] = ns[8]; eArr[ep++] = ns[9]; eArr[ep++] = ns[10]; eArr[ep++] = cs[0]; eArr[ep++] = cs[1]; eArr[ep++] = cs[2]; eArr[ep++] = a;
    eArr[ep++] = mx;    eArr[ep++] = my;    eArr[ep++] = mz;     eArr[ep++] = mr;    eArr[ep++] = mg;    eArr[ep++] = mb;    eArr[ep++] = a;
    eArr[ep++] = mx;    eArr[ep++] = my;    eArr[ep++] = mz;     eArr[ep++] = mr;    eArr[ep++] = mg;    eArr[ep++] = mb;    eArr[ep++] = a;
    eArr[ep++] = nt[8]; eArr[ep++] = nt[9]; eArr[ep++] = nt[10]; eArr[ep++] = ct[0]; eArr[ep++] = ct[1]; eArr[ep++] = ct[2]; eArr[ep++] = a;
  }
  staticEdgeCount = draw_edges.length * 4;
  staticEdgeVBO = gl.createBuffer();
  gl.bindBuffer(gl.ARRAY_BUFFER, staticEdgeVBO);
  gl.bufferData(gl.ARRAY_BUFFER, eArr, gl.STATIC_DRAW);

  const nArr8 = new Float32Array(nodes.length * 8);
  let np = 0;
  for (let i = 0; i < nodes.length; i++) {
    const n = nodes[i], c = PAL_RGB[n[5]], flare = n[11];
    const sz = flare ? (26.0 + Math.sqrt(n[6]) * 0.45) : (2.1 + Math.min(4.2, Math.sqrt(n[6]) * 0.28));
    nArr8[np++] = n[8]; nArr8[np++] = n[9]; nArr8[np++] = n[10];
    nArr8[np++] = c[0]; nArr8[np++] = c[1]; nArr8[np++] = c[2];
    nArr8[np++] = sz; nArr8[np++] = flare;
  }
  staticNodeCount = nodes.length;
  staticNodeVBO = gl.createBuffer();
  gl.bindBuffer(gl.ARRAY_BUFFER, staticNodeVBO);
  gl.bufferData(gl.ARRAY_BUFFER, nArr8, gl.STATIC_DRAW);

  quadVBO = gl.createBuffer();
  gl.bindBuffer(gl.ARRAY_BUFFER, quadVBO);
  gl.bufferData(gl.ARRAY_BUFFER, new Float32Array([
    0, 0, 0, 1,
    1, 0, 1, 1,
    0, 1, 0, 0,
    1, 0, 1, 1,
    1, 1, 1, 0,
    0, 1, 0, 0,
  ]), gl.STATIC_DRAW);

  focusEdgeVBO = gl.createBuffer();
  focusNodeVBO = gl.createBuffer();
  gl.enable(gl.BLEND);

  // Bake high-res 4096x4096 (or max GPU size) mipmapped FBO texture ONCE for 120 FPS cinematic glides!
  const maxTex = gl.getParameter(gl.MAX_TEXTURE_SIZE) || 2048;
  const TEX_SZ = maxTex >= 4096 ? 4096 : 2048;
  const fbo = gl.createFramebuffer();
  bakeTex = gl.createTexture();
  gl.bindTexture(gl.TEXTURE_2D, bakeTex);
  gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, TEX_SZ, TEX_SZ, 0, gl.RGBA, gl.UNSIGNED_BYTE, null);
  gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MAG_FILTER, gl.LINEAR);
  gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.LINEAR_MIPMAP_LINEAR);
  gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE);
  gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE);
  gl.bindFramebuffer(gl.FRAMEBUFFER, fbo);
  gl.framebufferTexture2D(gl.FRAMEBUFFER, gl.COLOR_ATTACHMENT0, gl.TEXTURE_2D, bakeTex, 0);
  if (gl.checkFramebufferStatus(gl.FRAMEBUFFER) === gl.FRAMEBUFFER_COMPLETE) {
    const bw = bakeX1 - bakeX0, bh = bakeY1 - bakeY0;
    const bCamX = (bakeX0 + bakeX1) * 0.5, bCamY = (bakeY0 + bakeY1) * 0.5;
    const bZoomX = TEX_SZ / bw, bZoomY = TEX_SZ / bh;
    const bZoom = Math.min(bZoomX, bZoomY);
    gl.viewport(0, 0, TEX_SZ, TEX_SZ);
    gl.clearColor(0, 0, 0, 1);
    gl.clear(gl.COLOR_BUFFER_BIT);
    gl.blendFunc(gl.SRC_ALPHA, gl.ONE);
    gl.useProgram(lineProg);
    gl.uniform2f(uCamL, bCamX, bCamY);
    gl.uniform1f(uZoomL, bZoom);
    gl.uniform2f(uResL, TEX_SZ, TEX_SZ);
    gl.uniform2f(uTiltL, tiltX, tiltY);
    gl.bindBuffer(gl.ARRAY_BUFFER, staticEdgeVBO);
    gl.enableVertexAttribArray(aPosL); gl.vertexAttribPointer(aPosL, 3, gl.FLOAT, false, 28, 0);
    gl.enableVertexAttribArray(aColL); gl.vertexAttribPointer(aColL, 4, gl.FLOAT, false, 28, 12);
    gl.drawArrays(gl.LINES, 0, staticEdgeCount);
    gl.blendFunc(gl.SRC_ALPHA, gl.ONE_MINUS_SRC_ALPHA);
    gl.useProgram(pointProg);
    gl.uniform2f(uCamP, bCamX, bCamY);
    gl.uniform1f(uZoomP, bZoom);
    gl.uniform2f(uResP, TEX_SZ, TEX_SZ);
    gl.uniform1f(uDprP, TEX_SZ / 1500);
    gl.uniform2f(uTiltP, tiltX, tiltY);
    gl.bindBuffer(gl.ARRAY_BUFFER, staticNodeVBO);
    gl.enableVertexAttribArray(aPosP); gl.vertexAttribPointer(aPosP, 3, gl.FLOAT, false, 32, 0);
    gl.enableVertexAttribArray(aColP); gl.vertexAttribPointer(aColP, 3, gl.FLOAT, false, 32, 12);
    gl.enableVertexAttribArray(aSzP); gl.vertexAttribPointer(aSzP, 1, gl.FLOAT, false, 32, 24);
    gl.enableVertexAttribArray(aFlareP); gl.vertexAttribPointer(aFlareP, 1, gl.FLOAT, false, 32, 28);
    gl.drawArrays(gl.POINTS, 0, staticNodeCount);
    gl.bindTexture(gl.TEXTURE_2D, bakeTex);
    gl.generateMipmap(gl.TEXTURE_2D);
    bakeReady = true;
    // Update bake bounds to match exact square aspect of bZoom
    const halfSpan = (TEX_SZ / bZoom) * 0.5;
    window._bakeBounds = [bCamX - halfSpan, bCamY - halfSpan, bCamX + halfSpan, bCamY + halfSpan];
  }
  gl.bindFramebuffer(gl.FRAMEBUFFER, null);
  gl.deleteFramebuffer(fbo);
  if (bakeReady && window._bakeBounds) {
    // Pre-warm mipmap sampler state on startup so the very first scroll/drag frame has zero driver hitch
    const b = window._bakeBounds;
    gl.viewport(0, 0, 16, 16);
    gl.useProgram(texProg);
    gl.uniform4f(uQuadBoundsT, b[0], b[1], b[2], b[3]);
    gl.uniform2f(uCamT, (b[0] + b[2]) * 0.5, (b[1] + b[3]) * 0.5);
    gl.uniform1f(uZoomT, 0.05);
    gl.uniform2f(uResT, 16, 16);
    gl.activeTexture(gl.TEXTURE0);
    gl.bindTexture(gl.TEXTURE_2D, bakeTex);
    gl.uniform1i(uTexT, 0);
    gl.bindBuffer(gl.ARRAY_BUFFER, quadVBO);
    gl.enableVertexAttribArray(aPosT); gl.vertexAttribPointer(aPosT, 2, gl.FLOAT, false, 16, 0);
    gl.enableVertexAttribArray(aUvT); gl.vertexAttribPointer(aUvT, 2, gl.FLOAT, false, 16, 8);
    gl.drawArrays(gl.TRIANGLES, 0, 6);
  }
}

let lastFocusBuilt = -999;
function rebuildFocusBuffers(focusIdx) {
  if (!gl || focusIdx === lastFocusBuilt) return;
  lastFocusBuilt = focusIdx;
  if (focusIdx === null) { focusEdgeCount = 0; focusNodeCount = 0; return; }
  const fn = nodes[focusIdx], nbs = adj[focusIdx], c = PAL_RGB[fn[5]];
  const fe = new Float32Array(nbs.length * 14);
  const fpts = new Float32Array((nbs.length + 1) * 8);
  let fp = 0, np = 0;
  for (let k = 0; k < nbs.length; k++) {
    const nb = nodes[nbs[k]];
    fe[fp++] = fn[8]; fe[fp++] = fn[9]; fe[fp++] = fn[10]; fe[fp++] = c[0]; fe[fp++] = c[1]; fe[fp++] = c[2]; fe[fp++] = 0.48;
    fe[fp++] = nb[8]; fe[fp++] = nb[9]; fe[fp++] = nb[10]; fe[fp++] = c[0]; fe[fp++] = c[1]; fe[fp++] = c[2]; fe[fp++] = 0.20;
    fpts[np++] = nb[8]; fpts[np++] = nb[9]; fpts[np++] = nb[10]; fpts[np++] = 1.0; fpts[np++] = 1.0; fpts[np++] = 1.0; fpts[np++] = 4.2; fpts[np++] = 0.0;
  }
  fpts[np++] = fn[8]; fpts[np++] = fn[9]; fpts[np++] = fn[10]; fpts[np++] = c[0]; fpts[np++] = c[1]; fpts[np++] = c[2]; fpts[np++] = 52.0; fpts[np++] = 2.0;

  focusEdgeCount = nbs.length * 2;
  gl.bindBuffer(gl.ARRAY_BUFFER, focusEdgeVBO);
  gl.bufferData(gl.ARRAY_BUFFER, fe, gl.DYNAMIC_DRAW);

  focusNodeCount = nbs.length + 1;
  gl.bindBuffer(gl.ARRAY_BUFFER, focusNodeVBO);
  gl.bufferData(gl.ARRAY_BUFFER, fpts, gl.DYNAMIC_DRAW);
}

// Smooth Apple-like inertia wheel + pan momentum + cinematic glide engine
let targetCam = { x: 0, y: 0, z: 0.4, active: false };
let panVel = { vx: 0, vy: 0, active: false };
let lastTickMs = 0;

function fitView(immediate = false) {
  panVel.active = false; panVel.vx = 0; panVel.vy = 0;
  const pad = 18;
  const tz = Math.min((W - pad * 2) / Math.max(1, fitMaxX - fitMinX), (H - pad * 2) / Math.max(1, fitMaxY - fitMinY));
  const tx = (fitMinX + fitMaxX) / 2, ty = (fitMinY + fitMaxY) / 2;
  if (immediate) { cam.x = tx; cam.y = ty; cam.z = tz; targetCam.active = false; requestDraw(); }
  else animateTo(tx, ty, tz, 1750);
}

function easeInOutSine(t) { return -(Math.cos(Math.PI * t) - 1) / 2; }
function easeInOutCubic(t) { return t < 0.5 ? 4 * t * t * t : 1 - Math.pow(-2 * t + 2, 3) / 2; }

function animateTo(tx, ty, tz, dur = 2000) {
  const sx = cam.x, sy = cam.y, logSz = Math.log(Math.max(0.02, cam.z));
  const logTz = Math.log(Math.max(0.02, tz));
  const t0 = performance.now();
  if (anim) cancelAnimationFrame(anim);
  targetCam.active = false;
  panVel.active = false; panVel.vx = 0; panVel.vy = 0;
  isInteracting = true;
  hoveredNode = null;
  function step(now) {
    const p = Math.min(1, (now - t0) / dur);
    const e = easeInOutCubic(p);
    const ez = easeInOutSine(p);
    const dist = Math.hypot(tx - sx, ty - sy);
    const zoomDip = dist > 380 ? Math.sin(p * Math.PI) * Math.min(0.18, dist * 0.00014) : 0;
    cam.x = sx + (tx - sx) * e;
    cam.y = sy + (ty - sy) * e;
    cam.z = Math.exp(logSz + (logTz - logSz) * ez - zoomDip);
    if (p >= 1) {
      cam.x = tx; cam.y = ty; cam.z = tz;
      isInteracting = false; anim = null;
    }
    renderFrame();
    if (p < 1) anim = requestAnimationFrame(step);
  }
  anim = requestAnimationFrame(step);
}

function flyToNode(idx, deeper = false) {
  const n = nodes[idx];
  const nbs = adj[idx];
  let targetZoom = 1.65;
  if (nbs.length >= 2) {
    const dists = [];
    for (let k = 0; k < nbs.length; k++) {
      const nb = nodes[nbs[k]];
      dists.push(Math.hypot(nb[8] - n[8], nb[9] - n[9]));
    }
    dists.sort((a, b) => a - b);
    const r72 = Math.max(105, dists[Math.floor(dists.length * 0.72)]);
    targetZoom = Math.min(W, H) * 0.28 / r72;
    targetZoom = Math.max(0.85, Math.min(2.65, targetZoom));
  }
  if (deeper) targetZoom = Math.min(4.6, Math.max(targetZoom * 1.45, cam.z * 1.5));

  const cy = Math.cos(tiltY), sy = Math.sin(tiltY);
  const cx = Math.cos(tiltX), sx = Math.sin(tiltX);
  const x1 = n[8] * cy + n[10] * sy;
  const z1 = -n[8] * sy + n[10] * cy;
  const y2 = n[9] * cx - z1 * sx;
  const z2 = n[9] * sx + z1 * cx;
  const persp = 1.0 + z2 * 0.00022;
  animateTo(x1 * persp, y2 * persp, targetZoom, 2100);
}

function resize() {
  W = window.innerWidth; H = window.innerHeight;
  dpr = Math.min(1.5, window.devicePixelRatio || 1);
  canvas.width = Math.floor(W * dpr); canvas.height = Math.floor(H * dpr);
  if (gl) gl.viewport(0, 0, canvas.width, canvas.height);
  if (!cam._init) { fitView(true); cam._init = true; }
  else requestDraw();
}
window.addEventListener("resize", resize);

let rafPending = false, needsRedraw = true;
function requestDraw() { needsRedraw = true; scheduleTick(); }
function scheduleTick() {
  if (rafPending) return;
  rafPending = true;
  requestAnimationFrame(now => {
    rafPending = false;
    const dt = lastTickMs ? Math.min(0.05, Math.max(0.001, (now - lastTickMs) / 1000)) : 0.016;
    lastTickMs = now;
    let changed = needsRedraw;
    needsRedraw = false;
    if (targetCam.active) {
      isInteracting = true;
      const k = 1 - Math.exp(-11.5 * dt);
      cam.x += (targetCam.x - cam.x) * k;
      cam.y += (targetCam.y - cam.y) * k;
      const lz = Math.log(cam.z) + (Math.log(targetCam.z) - Math.log(cam.z)) * k;
      cam.z = Math.exp(lz);
      changed = true;
      if (Math.abs(targetCam.z - cam.z) / cam.z < 0.0018 && Math.hypot(targetCam.x - cam.x, targetCam.y - cam.y) * cam.z < 0.4) {
        cam.x = targetCam.x; cam.y = targetCam.y; cam.z = targetCam.z;
        targetCam.active = false;
        markInteracting(260);
      } else {
        scheduleTick();
      }
    }
    if (panVel.active && !dragging && !anim) {
      isInteracting = true;
      cam.x += panVel.vx * dt;
      cam.y += panVel.vy * dt;
      const damp = Math.exp(-7.2 * dt);
      panVel.vx *= damp;
      panVel.vy *= damp;
      changed = true;
      if (Math.hypot(panVel.vx, panVel.vy) * cam.z < 14) {
        panVel.active = false; panVel.vx = 0; panVel.vy = 0;
        markInteracting(240);
      } else {
        scheduleTick();
      }
    }
    if (!targetCam.active && !panVel.active) lastTickMs = 0;
    if (hoverDirty && !dragging && !anim && !targetCam.active && !panVel.active && !isInteracting) {
      hoverDirty = false;
      const hit = pickNodeFast(mouseX, mouseY);
      if (hit !== hoveredNode) {
        hoveredNode = hit;
        canvas.style.cursor = hit !== null ? "pointer" : "grab";
        changed = true;
      }
    }
    if (changed) renderFrame();
  });
}

function bindLines(buf) {
  gl.bindBuffer(gl.ARRAY_BUFFER, buf);
  gl.enableVertexAttribArray(aPosL); gl.vertexAttribPointer(aPosL, 3, gl.FLOAT, false, 28, 0);
  gl.enableVertexAttribArray(aColL); gl.vertexAttribPointer(aColL, 4, gl.FLOAT, false, 28, 12);
}
function bindPoints(buf) {
  gl.bindBuffer(gl.ARRAY_BUFFER, buf);
  gl.enableVertexAttribArray(aPosP); gl.vertexAttribPointer(aPosP, 3, gl.FLOAT, false, 32, 0);
  gl.enableVertexAttribArray(aColP); gl.vertexAttribPointer(aColP, 3, gl.FLOAT, false, 32, 12);
  gl.enableVertexAttribArray(aSzP); gl.vertexAttribPointer(aSzP, 1, gl.FLOAT, false, 32, 24);
  gl.enableVertexAttribArray(aFlareP); gl.vertexAttribPointer(aFlareP, 1, gl.FLOAT, false, 32, 28);
}

function renderFrame() {
  if (!W || !H || !gl) return;
  const focusIdx = hoveredNode !== null ? hoveredNode : activeNode;
  rebuildFocusBuffers(focusIdx);

  gl.clearColor(0, 0, 0, 1);
  gl.clear(gl.COLOR_BUFFER_BIT);

  // During any glide/pan/wheel: render the 4096x4096 mipmapped WebGL quad (2 triangles = 0.3ms = 120 FPS!)
  // When settled: render full live WebGL vector curves + all 23,784 live points + JWST flares!
  if (isInteracting && bakeReady && window._bakeBounds) {
    gl.blendFunc(gl.ONE, gl.ZERO);
    gl.useProgram(texProg);
    const b = window._bakeBounds;
    gl.uniform4f(uQuadBoundsT, b[0], b[1], b[2], b[3]);
    gl.uniform2f(uCamT, cam.x, cam.y);
    gl.uniform1f(uZoomT, cam.z);
    gl.uniform2f(uResT, W, H);
    gl.activeTexture(gl.TEXTURE0);
    gl.bindTexture(gl.TEXTURE_2D, bakeTex);
    gl.uniform1i(uTexT, 0);
    gl.bindBuffer(gl.ARRAY_BUFFER, quadVBO);
    gl.enableVertexAttribArray(aPosT); gl.vertexAttribPointer(aPosT, 2, gl.FLOAT, false, 16, 0);
    gl.enableVertexAttribArray(aUvT); gl.vertexAttribPointer(aUvT, 2, gl.FLOAT, false, 16, 8);
    gl.drawArrays(gl.TRIANGLES, 0, 6);

    // Also render crisp live rays + hero star orb of the target node during flight (~200 verts = 0.05ms!)
    gl.blendFunc(gl.SRC_ALPHA, gl.ONE);
    if (focusEdgeCount > 0) {
      gl.useProgram(lineProg);
      gl.uniform2f(uCamL, cam.x, cam.y);
      gl.uniform1f(uZoomL, cam.z);
      gl.uniform2f(uResL, W, H);
      gl.uniform2f(uTiltL, tiltX, tiltY);
      bindLines(focusEdgeVBO);
      gl.drawArrays(gl.LINES, 0, focusEdgeCount);
    }
    if (focusNodeCount > 0) {
      gl.useProgram(pointProg);
      gl.uniform2f(uCamP, cam.x, cam.y);
      gl.uniform1f(uZoomP, cam.z);
      gl.uniform2f(uResP, W, H);
      gl.uniform1f(uDprP, dpr);
      gl.uniform2f(uTiltP, tiltX, tiltY);
      bindPoints(focusNodeVBO);
      gl.drawArrays(gl.POINTS, 0, focusNodeCount);
    }
    hideCalloutFast();
    return;
  }

  gl.blendFunc(gl.SRC_ALPHA, gl.ONE);
  gl.useProgram(lineProg);
  gl.uniform2f(uCamL, cam.x, cam.y);
  gl.uniform1f(uZoomL, cam.z);
  gl.uniform2f(uResL, W, H);
  gl.uniform2f(uTiltL, tiltX, tiltY);
  bindLines(staticEdgeVBO);
  gl.drawArrays(gl.LINES, 0, staticEdgeCount);

  if (focusEdgeCount > 0) {
    bindLines(focusEdgeVBO);
    gl.drawArrays(gl.LINES, 0, focusEdgeCount);
  }
  const hasCallout = updateCallout(focusIdx);
  if (hasCallout && leaderVBO) {
    bindLines(leaderVBO);
    gl.drawArrays(gl.LINES, 0, 2);
  }

  gl.blendFunc(gl.SRC_ALPHA, gl.ONE_MINUS_SRC_ALPHA);
  gl.useProgram(pointProg);
  gl.uniform2f(uCamP, cam.x, cam.y);
  gl.uniform1f(uZoomP, cam.z);
  gl.uniform2f(uResP, W, H);
  gl.uniform1f(uDprP, dpr);
  gl.uniform2f(uTiltP, tiltX, tiltY);
  bindPoints(staticNodeVBO);
  gl.drawArrays(gl.POINTS, 0, staticNodeCount);

  gl.blendFunc(gl.SRC_ALPHA, gl.ONE);
  if (focusNodeCount > 0) {
    bindPoints(focusNodeVBO);
    gl.drawArrays(gl.POINTS, 0, focusNodeCount);
  }
}

function hideCalloutFast() {
  const card = document.getElementById("callout");
  if (card.style.opacity !== "0") card.style.opacity = "0";
}

let lastCalloutIdx = -1, cachedCW = 260, cachedCH = 72;
function updateCallout(idx) {
  const card = document.getElementById("callout");
  if (uiHidden || idx === null) { card.style.opacity = "0"; return false; }
  const n = nodes[idx];
  const col = PALETTE[n[5]];
  const rgb = PAL_RGB[n[5]];
  if (idx !== lastCalloutIdx) {
    lastCalloutIdx = idx;
    const titleEl = document.getElementById("c-title");
    titleEl.textContent = n[0];
    titleEl.style.color = col;
    document.getElementById("c-desc").textContent =
      `${n[6].toLocaleString()} references (${n[7].toLocaleString()} incoming)`;
    document.getElementById("c-meta").textContent =
      `${n[1] || "external / stdlib"}${n[2] ? " · " + n[2] : ""} · graphify Community ${n[4]}`;
    cachedCW = Math.min(345, card.offsetWidth || 260);
    cachedCH = card.offsetHeight || 72;
  }
  const [fx, fy] = project3D(n[8], n[9], n[10]);
  const offX = fx > W * 0.64 ? -cachedCW - 38 : 38;
  const offY = fy < 140 ? 24 : -cachedCH - 24;
  const cx = Math.max(20, Math.min(W - cachedCW - 20, fx + offX));
  const cy = Math.max(80, Math.min(H - cachedCH - 20, fy + offY));
  card.style.transform = `translate3d(${cx | 0}px, ${cy | 0}px, 0)`;
  card.style.opacity = "1";

  const lx = offX > 0 ? cx : cx + cachedCW;
  const ly = cy + cachedCH * 0.55;
  const cy_r = Math.cos(tiltY), sy_r = Math.sin(tiltY);
  const cx_r = Math.cos(tiltX), sx_r = Math.sin(tiltX);
  const z1_n = -n[8] * sy_r + n[10] * cy_r;
  const z2_n = n[9] * sx_r + z1_n * cx_r;
  const persp_n = 1.0 + z2_n * 0.00022;
  const rx_t = ((lx - W * 0.5) / cam.z + cam.x) / persp_n;
  const ry_t = ((ly - H * 0.5) / cam.z + cam.y) / persp_n;
  const r1y = ry_t * cx_r + z2_n * sx_r;
  const r1z = -ry_t * sx_r + z2_n * cx_r;
  const wx2 = rx_t * cy_r - r1z * sy_r;
  const wz2 = rx_t * sy_r + r1z * cy_r;
  leaderArr[0] = n[8]; leaderArr[1] = n[9]; leaderArr[2] = n[10]; leaderArr[3] = rgb[0]; leaderArr[4] = rgb[1]; leaderArr[5] = rgb[2]; leaderArr[6] = 0.72;
  leaderArr[7] = wx2; leaderArr[8] = r1y; leaderArr[9] = wz2; leaderArr[10] = rgb[0]; leaderArr[11] = rgb[1]; leaderArr[12] = rgb[2]; leaderArr[13] = 0.72;
  gl.bindBuffer(gl.ARRAY_BUFFER, leaderVBO);
  gl.bufferData(gl.ARRAY_BUFFER, leaderArr, gl.DYNAMIC_DRAW);
  return true;
}

function pickNodeFast(sx, sy) {
  const wx = (sx - W * 0.5) / cam.z + cam.x;
  const wy = (sy - H * 0.5) / cam.z + cam.y;
  const thr = Math.max(11 / cam.z, 6);
  const gx0 = Math.max(0, Math.floor((wx - thr - worldMinX) / gSpanX * (GRID - 1)));
  const gx1 = Math.min(GRID - 1, Math.floor((wx + thr - worldMinX) / gSpanX * (GRID - 1)));
  const gy0 = Math.max(0, Math.floor((wy - thr - worldMinY) / gSpanY * (GRID - 1)));
  const gy1 = Math.min(GRID - 1, Math.floor((wy + thr - worldMinY) / gSpanY * (GRID - 1)));
  let best = null, bestScore = Infinity;
  for (let gy = gy0; gy <= gy1; gy++) {
    for (let gx = gx0; gx <= gx1; gx++) {
      const b = gridBuckets[gy * GRID + gx];
      for (let k = 0; k < b.length; k++) {
        const i = b[k], n = nodes[i];
        const [px, py] = project3D(n[8], n[9], n[10]);
        const d = Math.hypot(sx - px, sy - py) / cam.z;
        if (d < thr) {
          const score = d - Math.min(thr * 0.4, Math.sqrt(n[6]) * 0.15);
          if (score < bestScore) { bestScore = score; best = i; }
        }
      }
    }
  }
  return best;
}

function markInteracting(delay = 260) {
  isInteracting = true;
  if (settleTimer) clearTimeout(settleTimer);
  settleTimer = setTimeout(() => {
    if (!targetCam.active && !panVel.active && !dragging && !anim) { isInteracting = false; requestDraw(); }
  }, delay);
}

let dragging = false, moved = false, lx = 0, ly = 0, lastDragMs = 0, dragVx = 0, dragVy = 0, hoverTimer = null;
canvas.addEventListener("mousedown", e => {
  if (anim) { cancelAnimationFrame(anim); anim = null; }
  targetCam.active = false;
  panVel.active = false; panVel.vx = 0; panVel.vy = 0;
  dragVx = 0; dragVy = 0; lastDragMs = performance.now();
  dragging = true; moved = false; lx = e.clientX; ly = e.clientY;
  canvas.style.cursor = "grabbing";
  isInteracting = true;
});
window.addEventListener("mousemove", e => {
  if (dragging) {
    const now = performance.now();
    const dt = Math.max(0.004, Math.min(0.05, (now - lastDragMs) / 1000));
    lastDragMs = now;
    const dx = e.clientX - lx, dy = e.clientY - ly;
    if (Math.abs(dx) > 2 || Math.abs(dy) > 2) moved = true;
    const wx = -dx / cam.z, wy = -dy / cam.z;
    cam.x += wx; cam.y += wy;
    dragVx = dragVx * 0.45 + (wx / dt) * 0.55;
    dragVy = dragVy * 0.45 + (wy / dt) * 0.55;
    lx = e.clientX; ly = e.clientY;
    markInteracting(260);
    requestDraw();
    return;
  }
  if (e.target !== canvas) return;
  mouseX = e.clientX; mouseY = e.clientY;
  if (!isInteracting && !anim && !targetCam.active && !panVel.active) {
    if (hoverTimer) clearTimeout(hoverTimer);
    hoverTimer = setTimeout(() => { hoverDirty = true; scheduleTick(); }, 28);
  }
});
window.addEventListener("mouseup", e => {
  if (!dragging) return;
  dragging = false;
  canvas.style.cursor = "grab";
  if (!moved && e.target === canvas) {
    const hit = pickNodeFast(e.clientX, e.clientY);
    if (hit !== null) {
      const same = (hit === activeNode && cam.z > 0.75);
      activeNode = hit;
      hoveredNode = null;
      flyToNode(hit, same);
    } else {
      activeNode = null;
      hoveredNode = null;
      fitView(false);
    }
  } else if ((performance.now() - lastDragMs) < 42 && Math.hypot(dragVx, dragVy) * cam.z > 45) {
    panVel.vx = dragVx; panVel.vy = dragVy; panVel.active = true;
    lastTickMs = 0;
    markInteracting(260);
    scheduleTick();
  } else {
    markInteracting(220);
  }
});
canvas.addEventListener("wheel", e => {
  e.preventDefault();
  if (anim) { cancelAnimationFrame(anim); anim = null; }
  panVel.active = false; panVel.vx = 0; panVel.vy = 0;
  const sx = e.clientX, sy = e.clientY;
  if (!targetCam.active) { targetCam.x = cam.x; targetCam.y = cam.y; targetCam.z = cam.z; targetCam.active = true; lastTickMs = 0; }
  const modeScale = e.deltaMode === 1 ? 36 : (e.deltaMode === 2 ? H : 1);
  const pinchBoost = e.ctrlKey ? 3.2 : 1.0;
  const dy = e.deltaY * modeScale * pinchBoost;
  const step = Math.max(-0.55, Math.min(0.55, -dy * 0.0026));
  const f = Math.exp(step);
  const wx = (sx - W * 0.5) / targetCam.z + targetCam.x;
  const wy = (sy - H * 0.5) / targetCam.z + targetCam.y;
  targetCam.z = Math.max(0.06, Math.min(24, targetCam.z * f));
  targetCam.x = wx - (sx - W * 0.5) / targetCam.z;
  targetCam.y = wy - (sy - H * 0.5) / targetCam.z;
  markInteracting(280);
  scheduleTick();
}, { passive: false });

function export4K() {
  const prevW = W, prevH = H, prevDpr = dpr, prevZoom = cam.z, prevI = isInteracting;
  isInteracting = false;
  W = 3840; H = 2160; dpr = 1;
  cam.z = prevZoom * (2160 / Math.max(1, prevH));
  canvas.width = 3840; canvas.height = 2160;
  gl.viewport(0, 0, 3840, 2160);
  renderFrame();
  const dataUrl = canvas.toDataURL("image/png");
  W = prevW; H = prevH; dpr = prevDpr; cam.z = prevZoom; isInteracting = prevI;
  canvas.width = Math.floor(W * dpr); canvas.height = Math.floor(H * dpr);
  gl.viewport(0, 0, canvas.width, canvas.height);
  renderFrame();
  const a = document.createElement("a");
  a.download = "__SLUG__-graphify-4K.png";
  a.href = dataUrl;
  a.click();
}

const spBg = document.getElementById("spotlight-bg");
const spIn = document.getElementById("sp-input");
const spList = document.getElementById("sp-list");
const reportBg = document.getElementById("report-bg");

function openSpotlight() { spBg.classList.add("open"); spIn.value = ""; spList.innerHTML = ""; spIn.focus(); }
function closeModals() { spBg.classList.remove("open"); reportBg.classList.remove("open"); }

document.getElementById("act-search").onclick = openSpotlight;
document.getElementById("act-report").onclick = () => reportBg.classList.add("open");
document.getElementById("act-export").onclick = export4K;
document.getElementById("act-reset").onclick = () => { activeNode = null; hoveredNode = null; fitView(false); };
document.getElementById("act-hide").onclick = () => {
  uiHidden = !uiHidden;
  document.body.classList.toggle("ui-hidden", uiHidden);
  requestDraw();
};

spBg.onclick = e => { if (e.target === spBg) closeModals(); };
reportBg.onclick = e => { if (e.target === reportBg) closeModals(); };

spIn.addEventListener("input", () => {
  const q = spIn.value.trim().toLowerCase();
  if (!q) { spList.innerHTML = ""; return; }
  const hits = [];
  for (let i = 0; i < nodes.length; i++) {
    const n = nodes[i];
    if (n[0].toLowerCase().includes(q) || n[1].toLowerCase().includes(q)) {
      hits.push([n[6], i]);
      if (hits.length > 600) break;
    }
  }
  hits.sort((a, b) => b[0] - a[0]);
  spList.innerHTML = hits.slice(0, 35).map(([, i]) => {
    const n = nodes[i];
    return `<div class="sp-row" onclick="jumpNode(${i})">
      <div style="min-width:0;"><div class="sp-name">${esc(n[0])}</div><div class="sp-path">${esc(n[1] || "external")}</div></div>
      <span class="sp-deg">${n[6]} links</span>
    </div>`;
  }).join("") || `<div style="padding:14px 18px;color:rgba(255,255,255,0.4);">No matching nodes</div>`;
});

window.jumpNode = i => { closeModals(); activeNode = i; hoveredNode = null; flyToNode(i, false); };
window.jumpFromReport = i => { closeModals(); activeNode = i; hoveredNode = null; flyToNode(i, false); };

window.addEventListener("keydown", e => {
  if (e.key === "/" && !spBg.classList.contains("open")) { e.preventDefault(); openSpotlight(); }
  else if (e.key === "Escape") {
    if (spBg.classList.contains("open") || reportBg.classList.contains("open")) closeModals();
    else if (activeNode !== null) { activeNode = null; hoveredNode = null; requestDraw(); }
  }
  else if ((e.key === "p" || e.key === "P") && document.activeElement !== spIn) export4K();
  else if ((e.key === "r" || e.key === "R") && document.activeElement !== spIn) { activeNode = null; hoveredNode = null; fitView(false); }
  else if ((e.key === "h" || e.key === "H") && document.activeElement !== spIn) {
    uiHidden = !uiHidden;
    document.body.classList.toggle("ui-hidden", uiHidden);
    requestDraw();
  }
});

function esc(s) {
  return String(s).replace(/[&<>"']/g, m => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[m]));
}

resize();
</script>
</body>
</html>
"""

if __name__ == "__main__":
    if len(sys.argv) < 3:
        sys.exit("usage: build_cosmic_graphify.py graph.json out.html [project folder]")
    GRAPH_JSON, OUT_HTML = sys.argv[1], sys.argv[2]
    PROJECT_ROOT = sys.argv[3] if len(sys.argv) > 3 else None
    main()
