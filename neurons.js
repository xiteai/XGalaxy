// Live neurons layered over the cosmic viewer. Uses the viewer's own globals: nodes, PALETTE, project3D, flyToNode.
(() => {
  const S = { neurons: true, paused: false, follow: false, advanced: false, recording: null, glow: 1400, speed: 650 };
  const heat = new Map(), totals = new Map(), lastFire = new Map(), travels = [], feed = [];
  let fireCount = 0, fireRate = 0, looping = false, isApp = false;
  const post = (u, b) => fetch(u, { method: "POST", body: JSON.stringify(b || {}) }).then(r => r.json()).catch(() => ({}));
  const esc = s => String(s).replace(/[&<>"]/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
  const col = i => PALETTE[nodes[i][5]] || "#ffffff";
  const rgba = (hex, a) => { const n = parseInt(hex.slice(1), 16); return `rgba(${n >> 16},${(n >> 8) & 255},${n & 255},${Math.max(0, Math.min(1, a))})`; };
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
  const ctx = fx.getContext("2d");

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
    <div class="gg-row">Watch process<input type="text" id="gg-watch" spellcheck="false"></div>
    <div class="gg-row">Pause live<div class="gg-sw" data-k="paused"></div></div>
    <h4>Neurons</h4>
    <div class="gg-row">Show neurons<div class="gg-sw on" data-k="neurons"></div></div>
    <div class="gg-btns"><span id="gg-clear">Clear neurons</span></div>
    <h4>Codebase</h4>
    <div class="gg-path" id="gg-folder"></div>
    <div class="gg-btns"><span id="gg-pick">Change folder…</span><span id="gg-rescan">Rescan now</span></div>
    <div class="gg-row" style="margin-top:16px">Advanced controls<div class="gg-sw" data-k="advanced"></div></div>
    <div id="gg-adv">
      <h4>Tracking</h4>
      <div class="gg-row">Sample every <span id="gg-ivl"></span><input type="range" id="gg-interval" min="0" max="500" step="10"></div>
      <div class="gg-row">Glow length<input type="range" id="gg-glow" min="300" max="6000" step="100" value="1400"></div>
      <div class="gg-row">Travel speed<input type="range" id="gg-speed" min="150" max="3000" step="50" value="650"></div>
      <div class="gg-row">Camera follows activity<div class="gg-sw" data-k="follow"></div></div>
      <div class="gg-row">Record session<div class="gg-sw" data-k="recording"></div></div>
      <h4>Hottest code <span id="gg-hotn" style="letter-spacing:0;text-transform:none"></span></h4>
      <div class="gg-list" id="gg-hot"><div class="s">Nothing yet. Start run_lite.py.</div></div>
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
  function clearAll() { heat.clear(); travels.length = 0; totals.clear(); lastFire.clear(); feed.length = 0; $("gg-feed").innerHTML = ""; $("gg-insp").style.display = "none"; renderHot(); wake(); }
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
  $("gg-watch").onchange = e => { post("/settings", { watch: e.target.value }); toast("Watching for “" + e.target.value + "”"); };
  $("gg-interval").oninput = e => { $("gg-ivl").textContent = e.target.value + "ms"; post("/settings", { interval: e.target.value / 1000 }); };
  $("gg-glow").oninput = e => S.glow = +e.target.value;
  $("gg-speed").oninput = e => S.speed = +e.target.value;
  document.addEventListener("keydown", e => {
    if (e.target.tagName === "INPUT" || e.ctrlKey || e.metaKey || e.altKey) return;
    const k = e.key.toLowerCase();
    if (k === "l") togglePanel(); else if (k === "n") setSw("neurons", !S.neurons); else if (k === "f") fullscreen();
  });
  fetch("/progress").then(r => r.json()).then(p => {
    isApp = p.app; $("gg-watch").value = p.watch; $("gg-folder").textContent = p.folder;
    $("gg-interval").value = Math.round(p.interval * 1000); $("gg-ivl").textContent = $("gg-interval").value + "ms";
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
    $("gg-hot").innerHTML = top.map(([i, n]) => row(i, n + "×")).join("") || '<div class="s">Nothing yet. Start run_lite.py.</div>';
    bindRows($("gg-hot"));
  }
  setInterval(() => {
    fireRate = fireCount; fireCount = 0;
    const r = $("gg-rate"); if (r) r.textContent = fireRate;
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
  es.onmessage = e => {
    const m = JSON.parse(e.data);
    if (m.type === "live") {
      liveLine.className = m.on ? "on" : "";
      liveLine.innerHTML = m.on ? `<i></i>LIVE · ${m.pids.length} process${m.pids.length > 1 ? "es" : ""} · <span id="gg-rate">0</span> neurons/s` : "○ app not running · showing structure";
      if (m.on) toast("App detected: live neurons on");
    } else if (m.type === "pulse" && !S.paused) {
      const now = performance.now();
      if (S.recording) S.recording.events.push({ t: Date.now(), fire: m.fire.map(i => nodes[i][0]), travel: m.travel.map(([a, b]) => [nodes[a][0], nodes[b][0]]) });
      for (const i of m.fire) {
        if (!nodes[i]) continue;
        if (!heat.has(i) || now - heat.get(i) > 400) { fireCount++; totals.set(i, (totals.get(i) || 0) + 1); }
        heat.set(i, now); lastFire.set(i, now);
      }
      const ts = new Date().toLocaleTimeString().slice(0, 8);
      for (const [a, b] of m.travel) if (nodes[a] && nodes[b]) {
        if (travels.length < 800) travels.push({ a, b, t: now });
        feed.unshift([a, b, ts]); if (feed.length > 60) feed.pop();
      }
      wake();
    }
  };

  // ---------- drawing (own loop; idles when nothing is lit) ----------
  function wake() { if (!looping) { looping = true; requestAnimationFrame(draw); } }
  function draw() {
    const d = window.devicePixelRatio || 1, w = innerWidth, h = innerHeight;
    if (fx.width !== Math.round(w * d) || fx.height !== Math.round(h * d)) { fx.width = Math.round(w * d); fx.height = Math.round(h * d); }
    ctx.setTransform(d, 0, 0, d, 0, 0); ctx.clearRect(0, 0, w, h);
    if (!S.neurons) { looping = false; return; }
    const now = performance.now();
    ctx.globalCompositeOperation = "lighter";
    const P = i => project3D(nodes[i][8], nodes[i][9], nodes[i][10]);
    for (const [i, t] of heat) {
      const age = (now - t) / S.glow;
      if (age > 1) { heat.delete(i); continue; }
      const [x, y] = P(i); if (x < -40 || y < -40 || x > w + 40 || y > h + 40) continue;
      const c = col(i), r = 5 + 15 * (1 - age);
      const g = ctx.createRadialGradient(x, y, 0, x, y, r);
      g.addColorStop(0, rgba("#ffffff", .95 * (1 - age))); g.addColorStop(.22, rgba(c, .75 * (1 - age))); g.addColorStop(1, rgba(c, 0));
      ctx.fillStyle = g; ctx.beginPath(); ctx.arc(x, y, r, 0, 7); ctx.fill();
    }
    for (let k = travels.length - 1; k >= 0; k--) {
      const tr = travels[k], p = (now - tr.t) / S.speed;
      if (p > 1.3) { travels.splice(k, 1); continue; }
      const [ax, ay] = P(tr.a), [bx, by] = P(tr.b), e = 1 - Math.pow(1 - Math.min(1, p), 3);
      const x = ax + (bx - ax) * e, y = ay + (by - ay) * e, fade = p > 1 ? 1 - (p - 1) / .3 : 1, c = col(tr.a);
      ctx.strokeStyle = rgba(c, .6 * fade); ctx.lineWidth = 1.3;
      ctx.beginPath(); ctx.moveTo(ax, ay); ctx.lineTo(x, y); ctx.stroke();
      const g = ctx.createRadialGradient(x, y, 0, x, y, 8);
      g.addColorStop(0, rgba("#ffffff", fade)); g.addColorStop(1, rgba(c, 0));
      ctx.fillStyle = g; ctx.beginPath(); ctx.arc(x, y, 8, 0, 7); ctx.fill();
    }
    ctx.globalCompositeOperation = "source-over";
    if (heat.size || travels.length) requestAnimationFrame(draw); else looping = false;
  }
})();
