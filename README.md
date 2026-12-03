# XGalaxy

**See your codebase as a living galaxy.** Every class and function is a star, related code clusters into colored nebulae, and while your app runs, live neurons fire across the map: the functions executing right now glow, and pulses travel from caller to callee.

By **XiteAI Technologies Pvt. Ltd.** · Powered by [graphify](https://github.com/Graphify-Labs/graphify) (Apache-2.0)

> **Early release (v0.1).** Tested on Windows. macOS and Linux should work but haven't been tested yet. The map works for any language graphify reads, but live neurons follow Python apps only. Bug reports are welcome in [Issues](https://github.com/xiteai/XGalaxy/issues).

## What it does

- **Maps any codebase.** graphify extracts the code structure from the AST (local, no API key). XGalaxy lays it out as a WebGL galaxy you can pan, zoom, search and export as a 4K PNG.
- **Live neurons, every call.** Start your Python app as usual and XGalaxy finds it: any Python app running a script from the folder you mapped. It attaches a small tracer to the running app and its Python child processes, and every call between your project's functions fires a signal within about 10 ms. Nothing in your project changes, and the tracer removes itself when XGalaxy closes. Waiting threads (event loops, watchdogs) keep a dim resting heartbeat, sampled from outside with [Austin](https://github.com/P403n1x87/austin).
- **Built for debugging.** It shows the hottest functions, a live call feed and a per-node inspector (fires, references, open in VS Code, show in Explorer). You can also record a session to JSON for later.
- **Drawn on the GPU.** The neuron layer renders with WebGL2: every fibre, glow and cell of a frame goes out in one draw call.
- **Always the latest code.** The graph is cached and rebuilt only when your code files change.

## Install

Requires Python 3.10+ on Windows, macOS or Linux. There's nothing to install by hand:

```bash
git clone https://github.com/xiteai/XGalaxy.git
cd XGalaxy
python galaxy.py
```

The first run creates a private runtime in `.runtime/` and installs everything there (graphify, Austin, debugpy, the app window). It takes a minute or two, once. Nothing goes into your system Python or the project you map. To start fresh, delete `.runtime/`.

## Run

```bash
python galaxy.py                     # asks for your project folder once, then remembers it
python galaxy.py "C:/path/to/repo"   # or pass it
python galaxy.py --pick              # choose a different folder
python galaxy.py --watch server.py   # only track apps whose command line contains this text
python galaxy.py --browser           # open in a browser tab instead of an app window
python galaxy.py --port 8791         # default port is 8790
```

The first map of a large repo takes a few minutes. A loading screen shows the time left, and later launches are instant.

To see live neurons, start your app in another terminal. The status line turns to **LIVE** within about two seconds, and to **exact** once the tracer is attached (a few seconds more).

## Controls

| Key | Action |
| --- | --- |
| `/` or Search | find a node or file |
| `L` / Live | live panel: process, neurons, folder, advanced tracking |
| `N` / Neurons | show or hide live neurons |
| `F` / Fullscreen | fullscreen |
| Clean | hide all controls |
| Quit | close XGalaxy |

## Colours

Each colour is one of your project's subsystems: its largest top-level folders (a folder holding over a third of the code is split one level deeper). Code from smaller folders, root files and external libraries is blue-grey. The groups also shape the layout, so each subsystem gets its own arm of the galaxy.

To choose the groups yourself, add a look for the project to `config.json` (beside `galaxy.py`, created on first run):

```json
{
 "looks": {
  "c:\\code\\my-app": {
   "name": "My App",
   "layers": [["src/api/", 1], ["src/ui/", 3], ["tests/", 6]],
   "hero_prefixes": ["src/"]
  }
 }
}
```

The key is the project folder in lower case. `layers` maps path prefixes to colour slots 0–7 (first match wins), `hero_prefixes` limits where the brightest hub stars come from, and `hero_min_degree` sets how many links a hub needs to flare.

## Security

Everything stays on your machine. The server listens on `127.0.0.1` only and answers requests addressed to it by that name. Each run creates a secret token that only XGalaxy's own page receives, and every command needs it, so other websites open in your browser can't control XGalaxy. "Open in VS Code" and "Show in Explorer" only open files inside the mapped folder.

## Project layout

```
galaxy.py               bootstrap: private runtime, then starts the app (stdlib only)
xgalaxy/app.py          graphify scan, cache, local server, app window
xgalaxy/live/           live tracking: process finder, exact tracer receiver, stack samplers (Austin, py-spy), node mapper
xgalaxy/probe/          the tracer that runs inside the watched app (standard library only)
xgalaxy/web/neurons.js  the nervous-system layer drawn over the galaxy (WebGL2)
cosmic/                 the galaxy viewer builder
```

New stack sources plug into `xgalaxy/live/sources.py` (list `SOURCES`).

## How live tracking works

1. **Finding the app.** XGalaxy looks for Python processes whose script (or `-m` module) lives in the folder you mapped, including their Python child processes. Apps from other folders are never touched, even if their scripts have the same name. `--watch` narrows it further to command lines containing that text.
2. **Exact calls.** XGalaxy places `xgalaxy/probe` inside the running app with debugpy's attach injector (the same one VS Code uses for "Attach to Process"). The probe listens to Python's own call events (`sys.monitoring`, Python 3.12+; a profiler hook on older versions), keeps only calls between functions in your folder, and sends caller → callee counts to XGalaxy over local UDP every 10 ms. Library code is switched off at the first call, so the cost stays at a few percent of one core. If XGalaxy stops answering for three seconds, the probe uninstalls itself.
3. **Resting rhythm.** Austin samples the same processes from outside to show which threads are waiting (event loops, watchdogs).
4. **Mapping.** Each function maps to its graphify node by file, name and definition line. Each call lights its cell, and each new caller → callee pair sends a signal along the real fibre.

On some systems attaching to another process needs administrator rights (or `sudo` / `ptrace` permission on macOS/Linux).

## License

Apache License 2.0. See [LICENSE](LICENSE) and [NOTICE](NOTICE).

XGalaxy is not affiliated with or endorsed by the graphify project.
