"""Stack samplers. Each reads a running Python process from outside and calls
on_stack(pid, thread, idle, frames) with frames outermost -> innermost as (filename, function, line).

Austin streams ~every few ms (preferred); py-spy dumps on demand (fallback when Austin is missing)."""
import json
import os
import shutil
import subprocess
import sys
import time

NO_WINDOW = 0x08000000 if os.name == "nt" else 0


def _tool(name):
    here = os.path.dirname(sys.executable)
    for cand in (os.path.join(here, name + (".exe" if os.name == "nt" else "")),
                 os.path.join(here, "Scripts", name + ".exe")):
        if os.path.exists(cand):
            return cand
    return shutil.which(name)


class AustinSource:
    name = "austin"
    exe = _tool("austin")

    def __init__(self, pid, on_stack, alive, interval_ms=2):
        self.pid, self.on_stack, self.alive, self.interval_ms = pid, on_stack, alive, interval_ms
        self.proc = None

    @classmethod
    def available(cls):
        try:
            import austin.format.mojo  # noqa: F401
            return bool(cls.exe)
        except ImportError:
            return False

    def run(self):
        from austin.format.mojo import AustinSample, MojoStreamReader
        # -P pipe mode streams unbuffered, -f adds the idle flag, -C follows the app's child processes
        self.proc = subprocess.Popen([self.exe, "-P", "-f", "-C", "-i", f"{self.interval_ms}ms", "-p", str(self.pid)],
                                     stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, creationflags=NO_WINDOW)
        try:
            for ev in MojoStreamReader(self.proc.stdout):
                if not self.alive():
                    break
                if isinstance(ev, AustinSample) and ev.frames:
                    self.on_stack(ev.pid, ev.thread, bool(ev.idle),
                                  [(f.filename, f.function, f.line or 0) for f in ev.frames])
        except Exception:
            pass
        finally:
            self.stop()

    def stop(self):
        if self.proc and self.proc.poll() is None:
            self.proc.kill()


class PySpySource:
    name = "py-spy"
    exe = _tool("py-spy")

    def __init__(self, pid, on_stack, alive, interval_ms=30):
        self.pid, self.on_stack, self.alive, self.interval_ms = pid, on_stack, alive, interval_ms

    @classmethod
    def available(cls):
        return bool(cls.exe)

    def run(self):
        fails = 0
        while self.alive() and fails < 5:
            try:
                out = subprocess.run([self.exe, "dump", "--pid", str(self.pid), "--json", "--nonblocking"],
                                     capture_output=True, text=True, timeout=5, creationflags=NO_WINDOW)
                threads = json.loads(out.stdout) if out.returncode == 0 else None
            except Exception:
                threads = None
            if threads is None:
                fails += 1
                time.sleep(1)
                continue
            fails = 0
            for t in threads:
                frames = [(fr["filename"], fr["name"], fr["line"]) for fr in reversed(t.get("frames") or [])]
                self.on_stack(self.pid, str(t.get("thread_id")), not t.get("active"), frames)
            time.sleep(self.interval_ms / 1000)

    def stop(self):
        pass


SOURCES = [AustinSource, PySpySource]


def best_source():
    return next((s for s in SOURCES if s.available()), None)
