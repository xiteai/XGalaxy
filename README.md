# XGalaxy

**See your codebase as a living galaxy.** Every class and function is a star, related code clusters into colored nebulae, and while your app runs, live neurons fire across the map: the functions executing right now glow, and pulses travel from caller to callee.

By **XiteAI Technologies Pvt. Ltd.** · Powered by [graphify](https://github.com/Graphify-Labs/graphify) (Apache-2.0)

## What it does

- **Maps any codebase.** graphify extracts the code structure from the AST (local, no API key). XGalaxy lays it out as a WebGL galaxy you can pan, zoom, search and export as a 4K PNG.
- **Live neurons.** Start your Python app, then XGalaxy finds it by its command line (default `run_lite.py`). It samples the app's call stacks from outside with [py-spy](https://github.com/benfred/py-spy), so nothing in your app changes and it doesn't pause.
- **Built for debugging.** It shows the hottest functions, a live call feed and a per-node inspector (fires, references, open in VS Code, show in Explorer). You can also record a session to JSON for later.
- **Always the latest code.** The graph is cached and rebuilt only when your code files change.

## Install

Requires Python 3.10+ on Windows, macOS or Linux.

```bash
git clone https://github.com/xiteai/XGalaxy.git
cd XGalaxy
python -m venv gfy
gfy/Scripts/python -m pip install graphifyy==0.9.125   # macOS/Linux: gfy/bin/python
python -m pip install numpy psutil py-spy pywebview
```

The `gfy` venv keeps graphify's pinned version apart from everything else. If you skip it, XGalaxy uses graphify from the Python that runs it (`pip install -r requirements.txt`).

## Run

```bash
python galaxy.py                     # asks for your project folder once, then remembers it
python galaxy.py "C:/path/to/repo"   # or pass it
python galaxy.py --pick              # choose a different folder
python galaxy.py --watch app.py      # auto-detect a different app (any text in its command line)
python galaxy.py --browser           # open in a browser tab instead of an app window
python galaxy.py --port 8791         # default port is 8790
```

The first map of a large repo takes a few minutes. A loading screen shows the time left, and later launches are instant.

To see live neurons, start your app in another terminal. The status line turns to **LIVE** within about two seconds.

## Controls

| Key | Action |
| --- | --- |
| `/` or Search | find a node or file |
| `L` / Live | live panel: process, neurons, folder, advanced tracking |
| `N` / Neurons | show or hide live neurons |
| `F` / Fullscreen | fullscreen |
| Clean | hide all controls |
| Quit | close XGalaxy |

## How live tracking works

`live.py` looks for Python processes whose command line contains the watch text, plus their Python child processes. It then runs `py-spy dump --nonblocking` against each one in a loop. Every stack frame inside your project folder maps to the nearest graphify node in the same file with the same function name. Each frame on an active stack becomes a glowing neuron, and each new caller → callee pair becomes a traveling pulse.

On some systems py-spy needs administrator rights (or `sudo` on macOS/Linux) to read another process.

## License

Apache License 2.0. See [LICENSE](LICENSE) and [NOTICE](NOTICE).

XGalaxy is not affiliated with or endorsed by the graphify project.
