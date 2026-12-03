// Live neurons layered over the cosmic viewer. Uses the viewer's own globals: nodes, PALETTE, project3D, flyToNode.
(() => {
  const S = { neurons: true, dim: .16, paused: false, follow: false, advanced: false, recording: null, glow: 1800, speed: 950 };
  const heat = new Map(), totals = new Map(), lastFire = new Map(), travels = [], feed = [];
  let fireCount = 0, fireRate = 0, looping = false, isApp = false, exactMode = false;
  const post = (u, b) => fetch(u, { method: "POST", headers: { "Content-Type": "application/json", "X-XGalaxy": window.XG_TOKEN || "" },
    body: JSON.stringify(b || {}) }).then(r => r.json()).catch(() => ({}));
  const esc = s => String(s).replace(/[&<>"]/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
  const col = i => PALETTE[nodes[i][5]] || "#ffffff";
  const RGBA = new Map();
  const rgba = (hex, a) => {
    const q = Math.round(Math.max(0, Math.min(1, a)) * 48), key = hex + q;
    let v = RGBA.get(key);
    if (v === undefined) { const n = parseInt(hex.slice(1), 16); v = `rgba(${n >> 16},${(n >> 8) & 255},${n & 255},${q / 48})`; RGBA.set(key, v); }
    return v;
  };
  const lineOf = i => parseInt(String(nodes[i][2]).replace(/\D/g, "")) || 1;

  // ---------- styles + DOM ----------
  const css = document.createElement("style");
  css.textContent = `
  #gg-fx{position:fixed;inset:0;width:100%;height:100%;pointer-events:none}
  #gg-live{margin-top:10px;font-size:12px;color:rgba(255,255,255,.38);letter-spacing:.01em}
  #gg-live.on{color:#ff5c8a}
  #gg-live.on i{display:inline-block;width:6px;height:6px;border-radius:50%;background:#ff3d75;margin:0 7px 1px 0;box-shadow:0 0 10px #ff3d75;animation:ggp 1s infinite}
  @keyframes ggp{50%{opacity:.3}}
  #actions .gg-on{color:#fff}
  #actions{transition:transform .45s cubic-bezier(.2,.8,.2,1),opacity .3s}
  body.gg-open #actions{transform:translateX(-340px)}
  #gg-panel{position:fixed;top:0;right:0;bottom:0;width:340px;z-index:50;background:rgba(10,10,12,.86);backdrop-filter:blur(24px);-webkit-backdrop-filter:blur(24px);
    border-left:1px solid rgba(255,255,255,.07);padding:72px 24px 24px;overflow-y:auto;color:#f5f5f7;font-size:12.5px;
    transform:translateX(100%);transition:transform .45s cubic-bezier(.2,.8,.2,1)}
  #gg-panel.open{transform:none}
  .ui-hidden #gg-panel{transform:translateX(100%)}
  #gg-panel h4{font-size:10.5px;letter-spacing:.18em;color:rgba(255,255,255,.4);font-weight:500;margin:22px 0 8px;text-transform:uppercase}
  #gg-panel h4:first-child{margin-top:0}
  .gg-row{display:flex;justify-content:space-between;align-items:center;gap:10px;padding:5px 0;color:rgba(255,255,255,.78)}
  .gg-row input[type=range]{width:130px;accent-color:#fff}
  .gg-row input[type=text]{width:150px;background:rgba(255,255,255,.06);border:1px solid rgba(255,255,255,.09);border-radius:7px;color:#fff;padding:5px 8px;font:inherit;outline:none}
  .gg-sw{width:28px;height:16px;border-radius:8px;background:rgba(255,255,255,.14);position:relative;cursor:pointer;flex:none;transition:background .2s}
  .gg-sw::after{content:"";position:absolute;left:2px;top:2px;width:12px;height:12px;border-radius:50%;background:rgba(255,255,255,.6);transition:all .2s}
  .gg-sw.on{background:#fff}.gg-sw.on::after{left:14px;background:#000}
  .gg-btns{display:flex;flex-wrap:wrap;gap:4px 16px;padding:4px 0}
  .gg-btns span{color:rgba(255,255,255,.62);cursor:pointer}.gg-btns span:hover{color:#fff}
  .gg-path{color:rgba(255,255,255,.55);word-break:break-all;font-size:11.5px}
  #gg-adv{display:none}#gg-panel.adv #gg-adv{display:block}
  .gg-list{max-height:250px;overflow-y:auto}
  .gg-list div{display:flex;gap:8px;padding:4px 6px;margin:0 -6px;border-radius:6px;cursor:pointer;white-space:nowrap;overflow:hidden}
  .gg-list div:hover{background:rgba(255,255,255,.05)}
  .gg-list .n{color:#f5f5f7;overflow:hidden;text-overflow:ellipsis}.gg-list .s{color:rgba(255,255,255,.35);overflow:hidden;text-overflow:ellipsis}
  .gg-list .v{color:#ff5c8a;margin-left:auto;flex:none;font-variant-numeric:tabular-nums}
  .gg-dot{width:7px;height:7px;border-radius:50%;flex:none;align-self:center}
  #gg-insp{display:none;margin-top:6px;padding:12px;border:1px solid rgba(255,255,255,.08);border-radius:10px}
  #gg-insp .t{font-size:15px;font-weight:600;word-break:break-all}
  #gg-toast{position:fixed;left:50%;bottom:30px;transform:translateX(-50%);z-index:60;background:rgba(18,18,22,.92);border:1px solid rgba(255,255,255,.08);
    border-radius:9px;padding:8px 16px;color:#f5f5f7;font-size:12.5px;opacity:0;transition:opacity .3s;pointer-events:none;max-width:70vw;word-break:break-all}
  .gg-mark{position:fixed;left:24px;bottom:18px;font-size:10.5px;letter-spacing:.14em;color:rgba(255,255,255,.28);pointer-events:none}
  .ui-hidden .gg-mark{opacity:0}`;
  document.head.appendChild(css);

  const fx = document.createElement("canvas"); fx.id = "gg-fx";
  document.getElementById("canvas").after(fx);

  const liveLine = document.createElement("div"); liveLine.id = "gg-live";
  liveLine.textContent = "○ app not running · showing structure";
  document.getElementById("stamp").appendChild(liveLine);

  const mark = document.createElement("div"); mark.className = "gg-mark";
  mark.textContent = "XITEAI GALAXY · POWERED BY GRAPHIFY";
  document.body.appendChild(mark);

  const toastEl = document.createElement("div"); toastEl.id = "gg-toast"; document.body.appendChild(toastEl);
  const toast = (t, ms = 2600) => { toastEl.textContent = t; toastEl.style.opacity = 1; clearTimeout(toast.h); toast.h = setTimeout(() => toastEl.style.opacity = 0, ms); };

  const actions = document.getElementById("actions");
  const addAct = (label, fn, title) => { const s = document.createElement("span"); s.textContent = label; s.title = title || ""; s.onclick = fn; actions.appendChild(s); return s; };
  const actN = addAct("Neurons", () => setSw("neurons", !S.neurons), "N"); actN.classList.add("gg-on");
  const actL = addAct("Live", () => togglePanel(), "L");
  addAct("Fullscreen", () => fullscreen(), "F");
  addAct("Quit", () => quit());

  const panel = document.createElement("div"); panel.id = "gg-panel";
  panel.innerHTML = `
    <h4>Live</h4>
    <div class="gg-row">Watch process<input type="text" id="gg-watch" spellcheck="false" placeholder="auto"></div>
    <div class="gg-row">Pause live<div class="gg-sw" data-k="paused"></div></div>
    <h4>Neurons</h4>
    <div class="gg-row">Show neurons<div class="gg-sw on" data-k="neurons"></div></div>
    <div class="gg-row">Focus dim<input type="range" id="gg-dim" min="0" max=".7" step=".02" value=".16"></div>
    <div class="gg-btns"><span id="gg-clear">Clear neurons</span></div>
    <h4>Codebase</h4>
    <div class="gg-path" id="gg-folder"></div>
    <div class="gg-btns"><span id="gg-pick">Change folder…</span><span id="gg-rescan">Rescan now</span></div>
    <div class="gg-row" style="margin-top:16px">Advanced controls<div class="gg-sw" data-k="advanced"></div></div>
    <div id="gg-adv">
      <h4>Tracking</h4>
      <div class="gg-row">Glow length<input type="range" id="gg-glow" min="300" max="6000" step="100" value="1800"></div>
      <div class="gg-row">Travel speed<input type="range" id="gg-speed" min="200" max="3000" step="50" value="950"></div>
      <div class="gg-row">Camera follows activity<div class="gg-sw" data-k="follow"></div></div>
      <div class="gg-row">Record session<div class="gg-sw" data-k="recording"></div></div>
      <h4>Hottest code <span id="gg-hotn" style="letter-spacing:0;text-transform:none"></span></h4>
      <div class="gg-list" id="gg-hot"><div class="s">Nothing yet. Start your app.</div></div>
      <div id="gg-insp"></div>
      <h4>Call feed</h4>
      <div class="gg-list" id="gg-feed"></div>
    </div>`;
  document.body.appendChild(panel);
  const $ = id => document.getElementById(id);

  function togglePanel() {
    const open = panel.classList.toggle("open");
    actL.classList.toggle("gg-on", open);
    document.body.classList.toggle("gg-open", open);
  }
  function fullscreen() {
    if (isApp) return post("/fullscreen");
    if (document.fullscreenElement) document.exitFullscreen(); else document.documentElement.requestFullscreen();
  }
  function quit() {
    post("/quit");
    document.body.innerHTML = '<div style="display:grid;place-items:center;height:100vh;color:rgba(255,255,255,.4);font:13px system-ui">Galaxy closed.</div>';
    setTimeout(() => window.close(), 300);
  }
  function clearAll() { heat.clear(); travels.length = 0; arbors.length = 0; traces.clear(); resting.clear(); steadyAt.clear(); totals.clear(); lastFire.clear(); feed.length = 0; $("gg-feed").innerHTML = ""; $("gg-insp").style.display = "none"; renderHot(); wake(); }
  function setSw(k, v) {
    if (k === "recording") {
      if (v) S.recording = { started: new Date().toISOString(), events: [] }, toast("Recording live activity…");
      else if (S.recording) {
        const rec = S.recording; S.recording = null;
        rec.totals = [...totals].map(([i, n]) => ({ label: nodes[i][0], file: nodes[i][1], line: lineOf(i), fires: n }));
        post("/record", rec).then(r => toast("Saved " + (r.path || "?"), 4500));
      }
    } else S[k] = v;
    panel.querySelectorAll(`.gg-sw[data-k="${k}"]`).forEach(el => el.classList.toggle("on", !!v));
    if (k === "neurons") actN.classList.toggle("gg-on", v);
    if (k === "advanced") panel.classList.toggle("adv", v);
    wake();
  }
  panel.querySelectorAll(".gg-sw[data-k]").forEach(el => el.onclick = () => setSw(el.dataset.k, el.dataset.k === "recording" ? !S.recording : !S[el.dataset.k]));
  $("gg-clear").onclick = clearAll;
  $("gg-pick").onclick = async () => { toast("Pick a folder in the dialog…"); const r = await post("/pick"); if (r.folder) location.reload(); };
  $("gg-rescan").onclick = async () => { await post("/rescan"); location.reload(); };
  $("gg-watch").onchange = e => { post("/settings", { watch: e.target.value }); toast(e.target.value.trim() ? "Watching for “" + e.target.value.trim() + "”" : "Watching any Python app run from this folder"); };
  $("gg-dim").oninput = e => { S.dim = +e.target.value; wake(); };
  $("gg-glow").oninput = e => S.glow = +e.target.value;
  $("gg-speed").oninput = e => S.speed = +e.target.value;
  document.addEventListener("keydown", e => {
    if (e.target.tagName === "INPUT" || e.ctrlKey || e.metaKey || e.altKey) return;
    const k = e.key.toLowerCase();
    if (k === "l") togglePanel(); else if (k === "n") setSw("neurons", !S.neurons); else if (k === "f") fullscreen();
  });
  fetch("/progress").then(r => r.json()).then(p => {
    isApp = p.app; $("gg-watch").value = p.watch; $("gg-folder").textContent = p.folder;
  });

  // ---------- inspector + lists ----------
  function inspect(i) {
    const t = totals.get(i), last = lastFire.get(i), el = $("gg-insp");
    el.style.display = "block";
    el.innerHTML = `<div class="t" style="color:${col(i)}">${esc(nodes[i][0])}</div>
      <div class="gg-path" style="margin:4px 0 8px">${esc(nodes[i][1] || "external")} · ${esc(nodes[i][2])}</div>
      <div class="gg-row" style="padding:2px 0">Fired<span>${t || 0}× ${last ? "· " + Math.round((performance.now() - last) / 1000) + "s ago" : ""}</span></div>
      <div class="gg-row" style="padding:2px 0">References<span>${nodes[i][6]} (${nodes[i][7]} in)</span></div>
      <div class="gg-btns" style="margin-top:6px"><span data-a="fly">Fly to</span>${nodes[i][1] ? '<span data-a="open">Open in VS Code</span><span data-a="reveal">Show in Explorer</span>' : ""}</div>`;
    el.querySelectorAll("[data-a]").forEach(b => b.onclick = () => {
      if (b.dataset.a === "fly") flyToNode(i, true);
      if (b.dataset.a === "open") post("/open", { file: nodes[i][1], line: lineOf(i) });
      if (b.dataset.a === "reveal") post("/reveal", { file: nodes[i][1] });
    });
  }
  const row = (i, v) => `<div data-i="${i}"><span class="gg-dot" style="background:${col(i)}"></span><span class="n">${esc(nodes[i][0])}</span><span class="s">${esc((nodes[i][1] || "").split("/").pop())}</span>${v ? `<span class="v">${v}</span>` : ""}</div>`;
  const bindRows = el => el.querySelectorAll("[data-i]").forEach(d => d.onclick = () => { const i = +d.dataset.i; inspect(i); flyToNode(i, true); });
  function renderHot() {
    const top = [...totals].sort((a, b) => b[1] - a[1]).slice(0, 25);
    $("gg-hotn").textContent = totals.size ? `· ${totals.size} seen` : "";
    $("gg-hot").innerHTML = top.map(([i, n]) => row(i, n + "×")).join("") || '<div class="s">Nothing yet. Start your app.</div>';
    bindRows($("gg-hot"));
  }
  setInterval(() => {
    fireRate = fireCount; fireCount = 0;
    const r = $("gg-rate"); if (r) r.textContent = fireRate.toLocaleString() + (exactMode ? " calls/s" : " neurons/s");
    if (S.advanced && panel.classList.contains("open") && !panel.matches(":hover")) {
      renderHot();
      $("gg-feed").innerHTML = feed.slice(0, 30).map(([a, b, t]) => `<div data-i="${b}"><span class="s" style="flex:none">${t}</span><span class="s">${esc(nodes[a][0])} →</span><span class="n">${esc(nodes[b][0])}</span></div>`).join("");
      bindRows($("gg-feed"));
    }
    if (S.follow && heat.size && typeof animateTo === "function") {
      let best = -1, bt = -1; for (const [i, t] of heat) if (t > bt && nodes[i][1]) { bt = t; best = i; }
      if (best >= 0) flyToNode(best, false);
    }
  }, 1000);

  // ---------- live stream ----------
  const es = new EventSource("/events");
  // XGalaxy.feed(msg) replays an event by hand: handy for demos and visual tests
  window.XGalaxy = { feed: m => onEvent(m) };
  es.onmessage = e => onEvent(JSON.parse(e.data));
  function onEvent(m) {
    if (m.type === "live") {
      liveLine.className = m.on ? "on" : "";
      liveLine.innerHTML = m.on ? `<i></i>LIVE · ${m.pids.length} process${m.pids.length > 1 ? "es" : ""} · <span id="gg-rate">0</span> · ${m.source || ""}` : "○ app not running · showing structure";
      if (m.on) toast("App detected: live neurons on");
    } else if (m.type === "rest" && !S.paused) {
      // waiting threads: dim heartbeat along their real call paths, spread across the beat so it never looks frozen
      const now = performance.now();
      for (const i of m.fire) if (nodes[i]) { if (!resting.has(i)) resting.set(i, { seen: now, born: now }); else resting.get(i).seen = now; }
      const pairs = m.pairs.length > 70 ? m.pairs.sort(() => Math.random() - .5).slice(0, 70) : m.pairs;
      for (const [a, b] of pairs) if (nodes[a] && nodes[b]) spike(a, b, now + Math.random() * 2200, .26);
      wake();
    } else if (m.type === "pulse" && !S.paused) {
      const now = performance.now();
      if (S.recording) S.recording.events.push({ t: Date.now(), fire: m.fire.map(i => nodes[i][0]), travel: m.travel.map(([a, b]) => [nodes[a][0], nodes[b][0]]) });
      exactMode = m.calls !== undefined;
      if (exactMode) fireCount += m.calls;
      for (const i of m.fire) {
        if (!nodes[i]) continue;
        const fresh = !heat.has(i) || now - heat.get(i) > S.glow;
        if (!heat.has(i) || now - heat.get(i) > 400) { if (m.calls === undefined) fireCount++; totals.set(i, (totals.get(i) || 0) + 1); }
        if (fresh) depolarize(i, now);
        heat.set(i, now); lastFire.set(i, now);
      }
      const ts = new Date().toLocaleTimeString().slice(0, 8);
      for (const [a, b] of m.travel) if (nodes[a] && nodes[b]) {
        spike(a, b, now, 1);
        feed.unshift([a, b, ts]); if (feed.length > 60) feed.pop();
      }
      for (const [a, b] of m.steady || []) if (nodes[a] && nodes[b]) {
        const k = a + ":" + b;
        if (now - (steadyAt.get(k) || 0) > 800 + Math.random() * 500) { steadyAt.set(k, now); spike(a, b, now + Math.random() * 200, .6); }
      }
      wake();
    }
  }


  // ---------- nervous system engine ----------
  // fibres follow the galaxy's own curves (its drawn edge control points, else its cross-edge curve)
  const CTRL = new Map();
  for (const e of draw_edges) CTRL.set(Math.min(e[0], e[1]) + ":" + Math.max(e[0], e[1]), [e[3], e[4]]);
  const NEIGH = Array.from({ length: nodes.length }, () => []);
  for (const [a, b] of adj_edges) if (a !== b) { NEIGH[a].push(b); NEIGH[b].push(a); }
  const steadyAt = new Map(), arbors = [], traces = new Map(), resting = new Map();
  const MAX_FIBRES = 260, SEG = 22;
  let veil = 0, last = 0;

  // ---------- GPU renderer: every fibre, glow and cell of a frame goes out in one WebGL2 draw call ----------
  // vertex = pos(2) quad(2) colour+alpha(4) [coreAlpha, coreFrac, white, kind](4); kind 0 fibre, 1 soft glow, 2 nucleus
  const VS = `#version 300 es
  in vec2 p; in vec2 q; in vec4 c; in vec4 k; uniform vec2 view; out vec2 vq; out vec4 vc; out vec4 vk;
  void main() { vq = q; vc = c; vk = k; gl_Position = vec4(p.x / view.x * 2. - 1., 1. - p.y / view.y * 2., 0., 1.); }`;
  const FS = `#version 300 es
  precision mediump float;
  in vec2 vq; in vec4 vc; in vec4 vk; out vec4 o;
  void main() {
    if (vk.w < .5) {  // fibre: soft-edged halo with a bright core running down its middle
      float d = abs(vq.x), aa = max(fwidth(vq.x), 1e-3);
      float halo = vc.a * (1. - smoothstep(1. - aa, 1., d));
      float core = vk.x * (1. - smoothstep(max(0., vk.y - aa), vk.y, d));
      o = vec4(vc.rgb * halo + mix(vc.rgb, vec3(1.), vk.z) * core, halo + core);
    } else {          // glows: the same radial stops the canvas sprites used
      float r = length(vq); if (r >= 1.) discard;
      vec3 rgb = vc.rgb; float a;
      if (vk.w < 1.5) a = r < .4 ? mix(.42, .12, r / .4) : r < .75 ? mix(.12, .03, (r - .4) / .35) : mix(.03, 0., (r - .75) / .25);
      else if (r < .18) { rgb = mix(vec3(1.), vc.rgb, r / .18); a = mix(1., .85, r / .18); }
      else a = r < .5 ? mix(.85, .18, (r - .18) / .32) : mix(.18, 0., (r - .5) / .5);
      a *= vc.a; o = vec4(rgb * a, a);
    }
  }`;
  const FL = 12;
  let gl = null, prog = null, vbo = null, uView = null, VB = new Float32Array(FL * 6 * 16384), vn = 0;
  function gpuInit() {
    gl = fx.getContext("webgl2", { alpha: true, premultipliedAlpha: true, antialias: false, desynchronized: true, powerPreference: "high-performance" });
    if (!gl) { toast("WebGL2 not available: neurons off"); return; }
    const sh = (t, src) => { const o = gl.createShader(t); gl.shaderSource(o, src); gl.compileShader(o); if (!gl.getShaderParameter(o, gl.COMPILE_STATUS)) throw new Error(gl.getShaderInfoLog(o)); return o; };
    prog = gl.createProgram();
    gl.attachShader(prog, sh(gl.VERTEX_SHADER, VS)); gl.attachShader(prog, sh(gl.FRAGMENT_SHADER, FS)); gl.linkProgram(prog);
    gl.useProgram(prog);
    vbo = gl.createBuffer(); gl.bindBuffer(gl.ARRAY_BUFFER, vbo);
    [["p", 2, 0], ["q", 2, 2], ["c", 4, 4], ["k", 4, 8]].forEach(([n, size, off]) => {
      const loc = gl.getAttribLocation(prog, n); gl.enableVertexAttribArray(loc); gl.vertexAttribPointer(loc, size, gl.FLOAT, false, FL * 4, off * 4);
    });
    uView = gl.getUniformLocation(prog, "view");
    gl.enable(gl.BLEND); gl.blendFunc(gl.ONE, gl.ONE);  // additive, like canvas "lighter"
  }
  fx.addEventListener("webglcontextlost", e => e.preventDefault());
  fx.addEventListener("webglcontextrestored", () => { gpuInit(); wake(); });
  function room(n) {
    if ((vn + n) * FL > VB.length) { const nb = new Float32Array(Math.max(VB.length * 2, (vn + n) * FL)); nb.set(VB.subarray(0, vn * FL)); VB = nb; }
  }
  function vtx(x, y, qx, qy, r, g, b, a, ca, cf, wh, kind) {
    const o = vn++ * FL;
    VB[o] = x; VB[o + 1] = y; VB[o + 2] = qx; VB[o + 3] = qy; VB[o + 4] = r; VB[o + 5] = g; VB[o + 6] = b; VB[o + 7] = a;
    VB[o + 8] = ca; VB[o + 9] = cf; VB[o + 10] = wh; VB[o + 11] = kind;
  }
  const RGB = new Map();
  const rgbOf = hex => { let v = RGB.get(hex); if (!v) { const n = parseInt(hex.slice(1), 16); v = [(n >> 16) / 255, ((n >> 8) & 255) / 255, (n & 255) / 255]; RGB.set(hex, v); } return v; };
  const sprite = (hex, core) => [hex, core ? 2 : 1];
  function glow(spr, x, y, r, a) {
    if (a <= .003 || r <= 0) return;
    const [cr, cg, cb] = rgbOf(spr[0]), k = spr[1], al = Math.min(1, a);
    room(6);
    vtx(x - r, y - r, -1, -1, cr, cg, cb, al, 0, 0, 0, k); vtx(x + r, y - r, 1, -1, cr, cg, cb, al, 0, 0, 0, k); vtx(x + r, y + r, 1, 1, cr, cg, cb, al, 0, 0, 0, k);
    vtx(x - r, y - r, -1, -1, cr, cg, cb, al, 0, 0, 0, k); vtx(x + r, y + r, 1, 1, cr, cg, cb, al, 0, 0, 0, k); vtx(x - r, y + r, -1, 1, cr, cg, cb, al, 0, 0, 0, k);
  }
  const wav = (u, s) => Math.sin(u * 7.3 + s) * .6 + Math.sin(u * 17.9 + s * 2.3) * .28 + Math.sin(u * 37.1 + s * 3.9) * .12;
  const W2 = i => [nodes[i][8], nodes[i][9], nodes[i][10]];
  const PJ = p => project3D(p[0], p[1], p[2]);

  const inFlight = new Map();  // pair -> start time of its newest signal
  function spike(a, b, t0, strength) {
    if (travels.length >= MAX_FIBRES) return;
    if (strength < 1 && travels.length > MAX_FIBRES * .6) return;  // busy screen: real new calls first
    const key = a * 100003 + b, prev = inFlight.get(key);
    if (prev !== undefined && Math.abs(t0 - prev) < 260) return;
    inFlight.set(key, t0);
    if (inFlight.size > 5000) inFlight.clear();
    const len = Math.hypot(nodes[a][8] - nodes[b][8], nodes[a][9] - nodes[b][9]);
    // conduction time grows with fibre length, like real nerves; bounded so long jumps stay readable
    const dur = S.speed * Math.min(2.4, Math.max(.6, Math.sqrt(len) / 9));
    travels.push({ a, b, t0, dur, strength, seed: Math.random() * 100 });
  }
  // a firing cell sends short dendritic branches into its real neighbours
  function depolarize(i, now) { arbor(i, now, .55, 3); }
  function arbor(i, now, strength, n) {
    const nb = NEIGH[i]; if (!nb.length) return;
    const o = W2(i), br = [];
    for (let k = 0; k < Math.min(n, nb.length); k++) {
      const j = nb[(Math.random() * nb.length) | 0], t = W2(j);
      const reach = .22 + Math.random() * .2;
      const end = [o[0] + (t[0] - o[0]) * reach, o[1] + (t[1] - o[1]) * reach, o[2] + (t[2] - o[2]) * reach];
      // one fork off each branch, rotated in the galaxy plane
      const dx = end[0] - o[0], dy = end[1] - o[1], ang = (Math.random() < .5 ? -1 : 1) * (.35 + Math.random() * .35);
      const fs = .45 + Math.random() * .2, from = [o[0] + dx * .55, o[1] + dy * .55, o[2]];
      const fork = [from[0] + (dx * Math.cos(ang) - dy * Math.sin(ang)) * fs, from[1] + (dx * Math.sin(ang) + dy * Math.cos(ang)) * fs, from[2]];
      br.push({ end, from, fork, seed: Math.random() * 100 });
    }
    if (arbors.length < 200) arbors.push({ i, t0: now, strength, br });
  }

  function shape(o, A, B) {
    if (o.pts && o.ax === A[0] && o.ay === A[1] && o.bx === B[0] && o.by === B[1]) return o.pts;
    o.ax = A[0]; o.ay = A[1]; o.bx = B[0]; o.by = B[1];
    return (o.pts = fibre(A, ctrlFor(o.a, o.b), B, o.seed, 1));
  }
  function ctrlFor(a, b) {
    const c = CTRL.get(Math.min(a, b) + ":" + Math.max(a, b)), wz = (nodes[a][10] + nodes[b][10]) * .5;
    return c ? project3D(c[0], c[1], wz) : project3D((nodes[a][8] + nodes[b][8]) * .4, (nodes[a][9] + nodes[b][9]) * .4, wz);
  }
  // organic fibre: points along the curve, nudged sideways by a smooth wave that tapers at both ends
  function fibre(A, C, B, seed, wobble) {
    const L = Math.hypot(B[0] - A[0], B[1] - A[1]), amp = Math.min(14, L * .045) * wobble, pts = [];
    for (let s = 0; s <= SEG; s++) {
      const u = s / SEG, v = 1 - u;
      const x = v * v * A[0] + 2 * v * u * C[0] + u * u * B[0], y = v * v * A[1] + 2 * v * u * C[1] + u * u * B[1];
      let tx = 2 * v * (C[0] - A[0]) + 2 * u * (B[0] - C[0]), ty = 2 * v * (C[1] - A[1]) + 2 * u * (B[1] - C[1]);
      const tl = Math.hypot(tx, ty) || 1, off = wav(u, seed) * amp * Math.sin(Math.PI * u);
      pts.push([x - ty / tl * off, y + tx / tl * off]);
    }
    return pts;
  }
  // a ribbon along pts[0..n]; at(i, E) fills E = [halfWidth, haloAlpha, coreAlpha, coreFrac, white] for point i
  const E0 = new Float32Array(5), E1 = new Float32Array(5);
  function ribbon(pts, n, hex, at) {
    if (n < 1) return;
    const [cr, cg, cb] = rgbOf(hex);
    room(n * 6);
    let pa = E0, pb = E1, plx = 0, ply = 0, prx = 0, pry = 0;
    for (let i = 0; i <= n; i++) {
      const A = pts[i > 0 ? i - 1 : 0], B = pts[i < n ? i + 1 : n];
      let tx = B[0] - A[0], ty = B[1] - A[1]; const tl = Math.hypot(tx, ty) || 1; tx /= tl; ty /= tl;
      at(i, pb);
      const hw = pb[0], x = pts[i][0], y = pts[i][1], lx = x - ty * hw, ly = y + tx * hw, rx = x + ty * hw, ry = y - tx * hw;
      if (i > 0) {
        vtx(plx, ply, -1, 0, cr, cg, cb, pa[1], pa[2], pa[3], pa[4], 0); vtx(prx, pry, 1, 0, cr, cg, cb, pa[1], pa[2], pa[3], pa[4], 0); vtx(lx, ly, -1, 0, cr, cg, cb, pb[1], pb[2], pb[3], pb[4], 0);
        vtx(prx, pry, 1, 0, cr, cg, cb, pa[1], pa[2], pa[3], pa[4], 0); vtx(rx, ry, 1, 0, cr, cg, cb, pb[1], pb[2], pb[3], pb[4], 0); vtx(lx, ly, -1, 0, cr, cg, cb, pb[1], pb[2], pb[3], pb[4], 0);
      }
      plx = lx; ply = ly; prx = rx; pry = ry; const t = pa; pa = pb; pb = t;
    }
  }
  // halo + core widths (px) and alphas -> ribbon attributes; hairlines keep their weight as fainter 1px lines
  function style(E, haloW, haloA, coreW, coreA, white) {
    if (coreW < 1) { coreA *= coreW; coreW = 1; }
    if (haloW < 1) { haloA *= haloW; haloW = 1; }
    const W = Math.max(haloW, coreW);
    E[0] = W / 2; E[1] = haloA; E[2] = coreA; E[3] = coreW / W; E[4] = white;
  }
  // a fibre lit up to `head` (0..1, beyond 1 = glowing down); brightest at the travelling front, the passed part keeps a body glow
  const HEAD = [];
  function litFibre(pts, head, c, a, width) {
    const f = Math.min(SEG, head * SEG), n = Math.ceil(f);
    if (n < 1) return;
    let src = pts;
    if (n !== f) {  // end exactly at the front instead of the next whole segment
      HEAD.length = 0; for (let i = 0; i < n; i++) HEAD.push(pts[i]);
      const t = f - (n - 1), P0 = pts[n - 1], P1 = pts[n];
      HEAD.push([P0[0] + (P1[0] - P0[0]) * t, P0[1] + (P1[1] - P0[1]) * t]); src = HEAD;
    }
    ribbon(src, n, c, (i, E) => {
      const u = (i === n ? f : i) / SEG, near = Math.exp(-Math.max(0, head - u) / .1), k = (.32 + .68 * near) * a;
      style(E, (4 + near * 4.5) * width, k * .22, (.9 + near * 1.6) * width, Math.min(1, k * 1.1), Math.min(1, Math.max(0, (near - .7) / .1)));
    });
  }
  // a steady line: optional halo plus core, drawn up to `upTo` (0..1) of its points
  const LS = new Float32Array(5);
  function line(pts, upTo, hex, haloW, haloA, coreW, coreA) {
    style(LS, haloW, haloA, coreW, coreA, 0);
    ribbon(pts, Math.max(1, Math.round(upTo * (pts.length - 1))), hex, (i, E) => E.set(LS));
  }
  function wiggle(A, B, seed, amp, n = 8) {
    const pts = [], dx = B[0] - A[0], dy = B[1] - A[1], l = Math.hypot(dx, dy) || 1;
    for (let s = 0; s <= n; s++) { const u = s / n, o = wav(u, seed) * amp * Math.sin(Math.PI * u); pts.push([A[0] + dx * u - dy / l * o, A[1] + dy * u + dx / l * o]); }
    return pts;
  }

  try { gpuInit(); } catch (e) { gl = null; toast("GPU init failed: " + e.message); }
  function wake() { if (!looping) { looping = true; last = performance.now(); requestAnimationFrame(draw); } }
  function draw() {
    const d = window.devicePixelRatio || 1, w = innerWidth, h = innerHeight;
    if (fx.width !== Math.round(w * d) || fx.height !== Math.round(h * d)) { fx.width = Math.round(w * d); fx.height = Math.round(h * d); }
    if (!gl) { looping = false; return; }
    gl.viewport(0, 0, fx.width, fx.height);
    if (!S.neurons) { gl.clearColor(0, 0, 0, 0); gl.clear(gl.COLOR_BUFFER_BIT); veil = 0; looping = false; return; }
    const now = performance.now(), dt = Math.min(.05, (now - last) / 1000); last = now;
    const P = i => PJ(W2(i));
    const off = (x, y, m = 80) => x < -m || y < -m || x > w + m || y > h + m;
    const zoomK = Math.max(.95, Math.min(1.9, Math.sqrt(cam.z / .4)));

    // the galaxy sinks into darkness while signals fire, so the nervous system reads clearly
    const busy = travels.length > 0 || heat.size > 0 || arbors.length > 0 || resting.size > 0;
    veil += ((busy ? S.dim : 0) - veil) * (1 - Math.exp(-dt * (busy ? 4 : 1.4)));
    vn = 0;

    // 1. nerves the app keeps using stay faintly lit and fade over ~10s
    for (const [k, tr] of traces) {
      tr.s *= Math.exp(-dt / 10);
      if (tr.s < .03) { traces.delete(k); continue; }
      const A = P(tr.a), B = P(tr.b); if (off(A[0], A[1], 500) && off(B[0], B[1], 500)) continue;
      const pts = shape(tr, A, B), c = col(tr.a);
      line(pts, 1, c, 3.5 * zoomK, Math.min(.1, tr.s * .06), .8 * zoomK, Math.min(.45, tr.s * .22));
    }

    // 2. signals: the fibre itself lights up from caller to callee, then glows down
    for (let k = travels.length - 1; k >= 0; k--) {
      const tr = travels[k];
      if (now < tr.t0) continue;
      const p = (now - tr.t0) / tr.dur, after = Math.max(0, p - 1) * tr.dur / 700;
      if (after > 1) { travels.splice(k, 1); continue; }
      const A = P(tr.a), B = P(tr.b);
      if (off(A[0], A[1], 600) && off(B[0], B[1], 600)) continue;
      if (Math.hypot(B[0] - A[0], B[1] - A[1]) < 16) { if (p > 1) travels.splice(k, 1); continue; }
      const head = 1 - Math.pow(1 - Math.min(1, p), 2.2), c = col(tr.a);
      const a = tr.strength * Math.min(1, p * 5) * (1 - after);
      const pts = shape(tr, A, B);
      litFibre(pts, p <= 1 ? head : 1 + after * 4, c, a, zoomK);
      if (p <= 1) {
        if (tr.strength < .45) continue;
        const q = pts[Math.min(SEG, Math.round(head * SEG))];
        glow(sprite(c, false), q[0], q[1], 11 * zoomK * tr.strength, a * .8);
      } else if (!tr.landed) {
        tr.landed = true;
        if (tr.strength >= .45) {
          arbor(tr.b, now, tr.strength, 4 + ((tr.strength * 2) | 0));
          heat.set(tr.b, Math.max(heat.get(tr.b) || 0, now - S.glow * .55));
        }
        const key = tr.a + ":" + tr.b, t = traces.get(key);
        if (t) t.s = Math.min(3, t.s + .3 * tr.strength); else if (traces.size < 400) traces.set(key, { a: tr.a, b: tr.b, s: .5 * tr.strength, seed: tr.seed });
      }
    }

    // 3. terminal arbors: fine forking branches grow out, glow, and retract into darkness
    for (let k = arbors.length - 1; k >= 0; k--) {
      const ar = arbors[k], age = (now - ar.t0) / 1300;
      if (age >= 1) { arbors.splice(k, 1); continue; }
      const O = P(ar.i); if (off(O[0], O[1], 200)) continue;
      const grow = Math.min(1, age / .22), fade = age < .22 ? 1 : 1 - (age - .22) / .78, c = col(ar.i), a = ar.strength * fade;
      for (const b of ar.br) {
        const E = PJ(b.end), F = PJ(b.from), K = PJ(b.fork);
        const L = Math.hypot(E[0] - O[0], E[1] - O[1]), amp = Math.min(7, L * .12);
        const main = wiggle(O, E, b.seed, amp), sub = wiggle(F, K, b.seed + 9, amp * .7, 6);
        line(main, grow, c, 3 * zoomK, a * .14, .75 * zoomK, a * .75);
        if (grow > .55) {
          const g2 = (grow - .55) / .45;
          line(sub, g2, c, 2.4 * zoomK, a * .1, .55 * zoomK, a * .6);
        }
      }
    }

    // 4a. resting cells: steady low glow with a slow ~5s breath; fade in, and fade out once their thread stops
    for (const [i, r] of resting) {
      const gone = (now - r.seen - 3500) / 1500;
      if (gone >= 1) { resting.delete(i); continue; }
      if (heat.has(i)) continue;
      const [x, y] = P(i); if (off(x, y)) continue;
      const a = Math.min(1, (now - r.born) / 900) * (gone > 0 ? 1 - gone : 1) * (.8 + .2 * Math.sin(now / 800 + i * 2.3));
      const c = col(i);
      glow(sprite(c, false), x, y, 15 * zoomK, a * .38);
      glow(sprite(c, true), x, y, 3.6 * zoomK, a * .5);
    }

    // 4. cell bodies: nucleus + short dendrites that breathe while the code runs, then cool down
    for (const [i, t] of heat) {
      const age = (now - t) / S.glow;
      if (age > 1) { heat.delete(i); continue; }
      const [x, y] = P(i); if (off(x, y)) continue;
      const c = col(i), live = 1 - age, breath = .88 + .12 * Math.sin(now / 520 + i * 1.7);
      glow(sprite(c, false), x, y, (16 + 24 * live) * breath * zoomK, .25 + live * .9);
      // dendrites: fixed per neuron (seeded by its index) so each cell keeps its own shape
      const nd = 5 + (i % 3), rr = (9 + 7 * live) * zoomK * breath;
      for (let s = 0; s < nd; s++) {
        const ang = (s / nd) * 6.283 + (i % 97) * .37 + Math.sin(i * 3.1 + s) * .4;
        const len = rr * (.7 + .5 * Math.abs(Math.sin(i * 1.3 + s * 2.1)));
        const pts = wiggle([x, y], [x + Math.cos(ang) * len, y + Math.sin(ang) * len], i * .7 + s, len * .18, 5);
        line(pts, 1, c, 0, 0, .9 * zoomK, (.2 + live * .7) * breath);
      }
      glow(sprite(c, true), x, y, (4.5 + 5 * live) * breath * zoomK, .55 + live * .45);
    }

    gl.clearColor(0, 0, 0, veil > .005 ? veil : 0); gl.clear(gl.COLOR_BUFFER_BIT);  // the veil is just the clear colour
    if (vn) {
      gl.useProgram(prog); gl.bindBuffer(gl.ARRAY_BUFFER, vbo);
      gl.bufferData(gl.ARRAY_BUFFER, VB.subarray(0, vn * FL), gl.STREAM_DRAW);
      gl.uniform2f(uView, w, h);
      gl.drawArrays(gl.TRIANGLES, 0, vn);
    }
    if (busy || traces.size || veil > .005) requestAnimationFrame(draw); else looping = false;
  }
})();
