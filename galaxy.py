"""XGalaxy: your codebase as a living galaxy, with live neurons while your app runs.

    python galaxy.py                 # asks for your project folder once, then remembers it
    python galaxy.py "C:/path/repo"  # or pass it
    python galaxy.py --pick          # choose a different folder
    python galaxy.py --watch app.py  # auto-detect a different app (any text in its command line)
    python galaxy.py --browser       # browser tab instead of an app window

First run creates a private runtime in .runtime/ and installs everything XGalaxy needs.
Nothing is installed into your system Python or into the project you map.
"""
import hashlib
import os
import subprocess
import sys
import venv

HERE = os.path.dirname(os.path.abspath(__file__))
RUNTIME = os.path.join(HERE, ".runtime")
PY = os.path.join(RUNTIME, "Scripts", "python.exe") if os.name == "nt" else os.path.join(RUNTIME, "bin", "python")
REQS = os.path.join(HERE, "requirements.txt")
STAMP = os.path.join(RUNTIME, ".installed")


def _reqs_hash():
    return hashlib.md5(open(REQS, "rb").read()).hexdigest()


def ensure_runtime():
    if not os.path.exists(PY):
        print("XGalaxy: first run, creating a private runtime (one time)…")
        venv.EnvBuilder(with_pip=True).create(RUNTIME)
    want = _reqs_hash()
    if not os.path.exists(STAMP) or open(STAMP).read().strip() != want:
        print("XGalaxy: installing graphify, live tracking and the app window (one time, a minute or two)…")
        subprocess.check_call([PY, "-m", "pip", "install", "--disable-pip-version-check", "-q", "-r", REQS])
        open(STAMP, "w").write(want)


def in_runtime():
    return os.path.normcase(os.path.abspath(sys.prefix)) == os.path.normcase(RUNTIME)


if __name__ == "__main__":
    if sys.version_info < (3, 10):
        sys.exit("XGalaxy needs Python 3.10 or newer.")
    if not in_runtime():
        try:
            ensure_runtime()
        except subprocess.CalledProcessError:
            sys.exit("XGalaxy: installing dependencies failed. Check your internet connection and run again.")
        sys.exit(subprocess.call([PY, os.path.abspath(__file__), *sys.argv[1:]]))
    sys.path.insert(0, HERE)
    from xgalaxy.app import main
    main()
