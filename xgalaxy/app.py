"""XGalaxy app: builds the codebase galaxy with graphify, serves it, and streams live neurons. Start it with galaxy.py.

    python galaxy.py                 # asks for the folder once, remembers it
    python galaxy.py "C:/path/repo"  # or pass it
    python galaxy.py --pick          # choose a different folder
    python galaxy.py --watch main.py --port 8790 --browser
"""
import argparse
import hashlib
import hmac
import importlib.util
import json
import os
import queue
import secrets
import shutil
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from .live import LiveTracker

PKG = os.path.dirname(os.path.abspath(__file__))
HERE = os.path.dirname(PKG)  # the XGalaxy folder: config, cache and recordings live beside the code
CONF = os.path.join(HERE, "config.json")
CACHE = os.path.join(HERE, "cache")
RECS = os.path.join(HERE, "recordings")
# graphify runs in the same private runtime as XGalaxy (galaxy.py sets it up)
GFY = sys.executable
NO_WINDOW = 0x08000000 if os.name == "nt" else 0
CODE_EXT = (".py", ".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs")
# Only XGalaxy's own page gets this; every command must carry it, so other websites open in the
# browser can't drive the local server.
TOKEN = secrets.token_urlsafe(24)

state = {"progress": {"phase": "Starting", "pct": 0, "eta": None, "detail": ""}, "html": None,
         "live": {"on": False, "pids": []}, "folder": None, "watch": "", "live_obj": None,
         "window": None, "gen": 0, "port": 8790}
clients, clients_lock = [], threading.Lock()


def emit(msg):
    if msg.get("type") == "live":
        state["live"] = {"on": msg["on"], "pids": msg["pids"], "source": msg.get("source")}
    data = ("data: " + json.dumps(msg) + "\n\n").encode()
    with clients_lock:
        for q in clients:
            if q.qsize() < 500:
                q.put(data)


def load_conf():
    try:
        return json.load(open(CONF))
    except Exception:
        return {}


def save_conf(**kw):
    json.dump({**load_conf(), **kw}, open(CONF, "w"), indent=1)


def pick_folder(initial=None):
    import tkinter as tk
    from tkinter import filedialog
    r = tk.Tk()
    r.withdraw()
    r.attributes("-topmost", True)
    d = filedialog.askdirectory(title="XGalaxy: pick the codebase folder", initialdir=initial)
    r.destroy()
    return d


def code_signature(folder):
    """Changes whenever a tracked/untracked code file changes, so the galaxy is always the latest code."""
    try:
        out = subprocess.run(["git", "-C", folder, "ls-files", "-co", "--exclude-standard", "-z"],
                             capture_output=True, timeout=60, creationflags=NO_WINDOW).stdout.decode("utf-8", "ignore")
        files = [f for f in out.split("\0") if f.endswith(CODE_EXT)]
    except Exception:
        files = []
    h = hashlib.md5()
    for f in sorted(files):
        try:
            st = os.stat(os.path.join(folder, f))
            h.update(f"{f}|{st.st_mtime_ns}|{st.st_size}\n".encode())
        except OSError:
            pass
    return h.hexdigest(), len(files)


BUILDER = os.path.join(HERE, "cosmic", "build_cosmic_graphify.py")


def look_for(folder):
    """Optional per-project look from the local config ("looks" keyed by folder): name, colour rules, hub stars."""
    return load_conf().get("looks", {}).get(os.path.normcase(os.path.abspath(folder)), {})


def view_signature(folder):
    """The page is redrawn when the builder or the project's look changes; graphify isn't re-run for that."""
    h = hashlib.md5(open(BUILDER, "rb").read())
    h.update(json.dumps(look_for(folder), sort_keys=True).encode())
    return h.hexdigest()


def run_builder(graph_json, out_html, folder):
    spec = importlib.util.spec_from_file_location("cosmic_builder", BUILDER)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    look = look_for(folder)
    mod.GRAPH_JSON, mod.OUT_HTML, mod.PROJECT_ROOT = graph_json, out_html, folder
    mod.PROJECT_NAME = look.get("name")
    mod.LAYER_RULES = look.get("layers")
    mod.HERO_PREFIXES = look.get("hero_prefixes")
    mod.HERO_MIN_DEGREE = look.get("hero_min_degree")
    mod.main()


def start_build(folder, force=False):
    state["gen"] += 1
    gen = state["gen"]
    if state["live_obj"]:
        state["live_obj"].stop()
        state["live_obj"] = None
    state["folder"], state["html"] = folder, None
    key = hashlib.md5(folder.lower().encode()).hexdigest()[:12]
    work = os.path.join(CACHE, key)
    graph_json = os.path.join(work, "graphify-out", "graph.json")
    out_html = os.path.join(work, "galaxy.html")
    sig_file = os.path.join(work, "signature.txt")
    view_file = os.path.join(work, "view_signature.txt")

    def prog(phase, pct, eta=None, detail=""):
        if gen == state["gen"]:
            state["progress"] = {"phase": phase, "pct": pct, "eta": eta, "detail": detail}

    def run():
        try:
            prog("Checking for code changes", 2)
            sig, n_files = code_signature(folder)
            fresh = (not force and os.path.exists(graph_json) and os.path.exists(sig_file)
                     and open(sig_file).read() == sig)
            vsig = view_signature(folder)
            view_fresh = fresh and os.path.exists(out_html) and os.path.exists(view_file) and open(view_file).read() == vsig
            if not fresh:
                os.makedirs(work, exist_ok=True)
                est = load_conf().get("extract_secs", {}).get(key) or max(30, n_files * 0.35)
                t0 = time.time()
                proc = subprocess.Popen([GFY, "-m", "graphify", "extract", folder, "--code-only", "--out", work],
                                        stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                                        encoding="utf-8", errors="ignore", creationflags=NO_WINDOW)
                last = [""]

                def reader():
                    for line in proc.stdout:
                        if line.strip():
                            last[0] = line.strip()[:140]
                threading.Thread(target=reader, daemon=True).start()
                while proc.poll() is None:
                    el = time.time() - t0
                    prog(f"Mapping {n_files:,} code files with graphify", min(90, 5 + 85 * el / est),
                         max(1, est - el), last[0])
                    time.sleep(0.4)
                if proc.returncode != 0 or not os.path.exists(graph_json):
                    raise RuntimeError("graphify failed: " + last[0])
                secs = load_conf().get("extract_secs", {})
                secs[key] = round(time.time() - t0)
                save_conf(extract_secs=secs)
                open(sig_file, "w").write(sig)
            if not view_fresh:
                prog("Drawing the galaxy", 93)
                run_builder(graph_json, out_html, folder)
                open(view_file, "w").write(vsig)
            if gen != state["gen"]:
                return
            state["html"] = open(out_html, encoding="utf-8").read()
            prog("Ready", 100)
            lv = LiveTracker(graph_json, folder, state["watch"], emit, port=state["port"])
            state["live_obj"] = lv
            lv.start()
        except Exception as e:
            prog("Error", 0, None, str(e))
    threading.Thread(target=run, daemon=True).start()


LOADING = """<!DOCTYPE html><html><head><meta charset="utf-8"><title>XGalaxy</title><style>
html,body{margin:0;height:100%;background:#000;color:#f5f5f7;font:13px -apple-system,"Segoe UI",system-ui,sans-serif}
.w{height:100%;display:flex;flex-direction:column;align-items:center;justify-content:center;gap:14px}
.k{letter-spacing:.22em;font-size:11px;color:rgba(255,255,255,.45)}.p{font-size:17px;font-weight:500}
.t{width:360px;height:2px;background:rgba(255,255,255,.08);overflow:hidden}.f{height:100%;width:0;background:#fff;transition:width .4s}
.e{color:rgba(255,255,255,.45);font-size:12px;max-width:70vw;text-align:center;min-height:16px}
</style></head><body><div class="w"><div class="k">XGALAXY · XITEAI</div><div class="p" id="p">Starting…</div>
<div class="t"><div class="f" id="f"></div></div><div class="e" id="e"></div><div class="e" id="d"></div></div><script>
(async function poll(){try{const r=await(await fetch('/progress')).json();
document.getElementById('p').textContent=r.phase;document.getElementById('f').style.width=r.pct+'%';
document.getElementById('e').textContent=r.eta?('about '+(r.eta>90?Math.ceil(r.eta/60)+' min':Math.ceil(r.eta)+'s')+' left'):'';
document.getElementById('d').textContent=r.detail||'';if(r.phase==='Ready')return location.reload();}catch(e){}
setTimeout(poll,400)})();</script></body></html>"""


class H(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _send(self, code, body, ctype="application/json"):
        if isinstance(body, (dict, list)):
            body = json.dumps(body).encode()
        elif isinstance(body, str):
            body = body.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _local(self):
        """Requests must be addressed to this server by its loopback name (blocks DNS-rebinding pages)."""
        return self.headers.get("Host", "") in (f"127.0.0.1:{state['port']}", f"localhost:{state['port']}")

    def _trusted(self):
        origin = self.headers.get("Origin")
        if origin and origin not in (f"http://127.0.0.1:{state['port']}", f"http://localhost:{state['port']}"):
            return False
        return self._local() and hmac.compare_digest(self.headers.get("X-XGalaxy", ""), TOKEN)

    def _inside(self, rel):
        root = os.path.normcase(os.path.abspath(state["folder"]))
        f = os.path.normpath(os.path.join(state["folder"], rel or ""))
        return f if os.path.normcase(f).startswith(root + os.sep) and os.path.exists(f) else None

    def do_GET(self):
        if not self._local():
            return self._send(403, {})
        p = self.path.split("?")[0]
        if p == "/":
            if not state["html"]:
                return self._send(200, LOADING, "text/html; charset=utf-8")
            page = state["html"].replace(
                "</body>", f'<script>window.XG_TOKEN = "{TOKEN}";</script><script src="/neurons.js"></script></body>', 1)
            return self._send(200, page, "text/html; charset=utf-8")
        if p == "/neurons.js":
            return self._send(200, open(os.path.join(PKG, "web", "neurons.js"), "rb").read(), "application/javascript")
        if p == "/alive":  # the in-app probe checks this; no answer means XGalaxy closed and it removes itself
            return self._send(200, b"1", "text/plain")
        if p == "/progress":
            lv = state["live_obj"]
            return self._send(200, {**state["progress"], "live": state["live"], "folder": state["folder"],
                                    "watch": state["watch"], "source": lv.source_name if lv else None,
                                    "exact": lv.exact_stats() if lv else None,
                                    "app": state["window"] is not None})
        if p == "/events":
            return self._events()
        self._send(404, {})

    def _events(self):
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        q = queue.Queue()
        with clients_lock:
            clients.append(q)
        try:
            self.wfile.write(("data: " + json.dumps({"type": "live", **state["live"]}) + "\n\n").encode())
            self.wfile.flush()
            while True:
                try:
                    self.wfile.write(q.get(timeout=15))
                except queue.Empty:
                    self.wfile.write(b": ping\n\n")
                self.wfile.flush()
        except OSError:
            pass
        finally:
            with clients_lock:
                clients.remove(q)

    def do_POST(self):
        if not self._trusted():
            return self._send(403, {})
        n = int(self.headers.get("Content-Length") or 0)
        body = json.loads(self.rfile.read(n) or b"{}") if n else {}
        p = self.path
        if p == "/quit":
            self._send(200, {})
            threading.Timer(0.2, lambda: os._exit(0)).start()
            return
        if p == "/pick":
            d = pick_folder(state["folder"])
            if d:
                d = os.path.abspath(d)
                save_conf(folder=d)
                start_build(d)
            return self._send(200, {"folder": d or None})
        if p == "/rescan":
            start_build(state["folder"], force=True)
            return self._send(200, {})
        if p == "/settings":
            if "watch" in body:  # empty = auto: any Python app running a script from the mapped folder
                state["watch"] = str(body["watch"]).strip()
                save_conf(watch=state["watch"])
                if state["live_obj"]:
                    state["live_obj"].watch = state["watch"].lower()
            return self._send(200, {})
        if p == "/record":
            os.makedirs(RECS, exist_ok=True)
            f = os.path.join(RECS, time.strftime("session_%Y%m%d_%H%M%S.json"))
            json.dump(body, open(f, "w"))
            return self._send(200, {"path": f})
        if p in ("/open", "/reveal"):
            f = self._inside(body.get("file"))
            if not f:  # only files inside the mapped project
                return self._send(404, {})
            line = int(body.get("line") or 1)
            if p == "/reveal":
                if os.name == "nt":
                    subprocess.Popen(["explorer", "/select,", f])
                elif sys.platform == "darwin":
                    subprocess.Popen(["open", "-R", f])
                else:
                    subprocess.Popen(["xdg-open", os.path.dirname(f)])
            elif shutil.which("code"):
                subprocess.Popen([shutil.which("code"), "-g", f"{f}:{line}"])
            elif os.name == "nt":
                os.startfile(os.path.dirname(f))
            else:
                subprocess.Popen(["open" if sys.platform == "darwin" else "xdg-open", os.path.dirname(f)])
            return self._send(200, {})
        if p == "/fullscreen" and state["window"]:
            state["window"].toggle_fullscreen()
            return self._send(200, {})
        self._send(404, {})


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("folder", nargs="?")
    ap.add_argument("--pick", action="store_true")
    ap.add_argument("--watch", help="only track apps whose command line contains this text "
                                    "(default: any Python app running a script from the mapped folder)")
    ap.add_argument("--port", type=int, default=8790)
    ap.add_argument("--browser", action="store_true", help="open in a browser tab instead of an app window")
    a = ap.parse_args()

    conf = load_conf()
    state["watch"] = a.watch if a.watch is not None else conf.get("watch", "")
    state["port"] = a.port
    folder = a.folder or (None if a.pick else conf.get("folder"))
    if not folder or not os.path.isdir(folder):
        folder = pick_folder(conf.get("folder"))
    if not folder:
        sys.exit("No folder chosen.")
    folder = os.path.abspath(folder)
    save_conf(folder=folder)

    try:
        srv = ThreadingHTTPServer(("127.0.0.1", a.port), H)
    except OSError:
        sys.exit(f"Port {a.port} is busy. Is Galaxy already open? Try --port {a.port + 1}")
    srv.daemon_threads = True
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    start_build(folder)
    url = f"http://127.0.0.1:{a.port}/"
    who = f"apps matching '{state['watch']}'" if state["watch"] else "any Python app run from this folder"
    print(f"XGalaxy  {folder}\n  {url}   watching {who}   Ctrl+C or Quit to exit")

    if not a.browser:
        try:
            import webview
            state["window"] = webview.create_window("XGalaxy", url, width=1600, height=1000,
                                                    background_color="#000000")
            webview.start()
            os._exit(0)
        except Exception as e:
            state["window"] = None
            print("App window unavailable, using browser:", e)
    import webbrowser
    webbrowser.open(url)
    try:
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        os._exit(0)


if __name__ == "__main__":
    main()
