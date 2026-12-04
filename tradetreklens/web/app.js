(() => {
  "use strict";

  const S = 1080;
  const $ = (s) => document.querySelector(s);
  const square = $("#square"), frame = $("#frame");
  const fx = $("#fx").getContext("2d");
  const strandsEl = $("#strands");
  const reduced = matchMedia("(prefers-reduced-motion: reduce)").matches;
  const NS = "http://www.w3.org/2000/svg";
  const SIDE_COLOR = { top: "#22d3ee", right: "#3dffc5", bottom: "#ff4fd8", left: "#c77dff" };
  const RING_COLORS = ["#7c5cff", "#8f5cff", "#a64dff", "#b026ff", "#9b4dff", "#6b6bff", "#2f6bff", "#22d3ee"];
  const MOUTH = { x: 540, y: 330, rx: 230, ry: 46 }, TIP = { x: 540, y: 700 };

  const esc = (v) => String(v ?? "").replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;");
  const pct = (x, d = 1) => (x === null || x === undefined ? "—" : `${(x * 100).toFixed(d)}%`);
  const rand = (a, b) => a + Math.random() * (b - a);

  let snap = null, paused = false;
  const ribbons = {}, cards = {};
  const inflow = [], swirl = [], dropouts = [];

  /* ------------------------------------------------ geometry */
  // Big-type mode (?big=1): about 2.5x text, short titles and larger cards, for videos and posters.
  const BIG = new URLSearchParams(location.search).has("big");
  if (BIG) document.body.classList.add("big");
  const RING_SHORT = { tried: "Tried", trades: "Trades", sharpe_is: "IS Sharpe", sharpe_oos: "OOS Sharpe", drawdown: "Drawdown",
    walk_forward: "Walk-fwd", cost_stress: "2× costs", deflated_sharpe: "DSR" };
  const FAMILY_SHORT = { momentum: "MOM", "mean reversion": "REV", breakout: "BRK", trend: "TRND", volatility: "VOL", "dip hunter": "DIP" };

  function geom(side, i) {
    if (BIG) {
      if (side === "top") return { x: 20 + 210 * i, y: 66, w: 200, h: 140, ax: 20 + 210 * i + 100, ay: 206 };
      if (side === "bottom") return { x: 20 + 210 * i, y: 874, w: 200, h: 140, ax: 20 + 210 * i + 100, ay: 874 };
      if (side === "left") return { x: 20, y: 218 + 130 * i, w: 228, h: 120, ax: 248, ay: 218 + 130 * i + 60 };
      return { x: 832, y: 218 + 130 * i, w: 228, h: 120, ax: 832, ay: 218 + 130 * i + 60 };
    }
    if (side === "top") return { x: 196 + 138 * i, y: 56, w: 130, h: 118, ax: 196 + 138 * i + 65, ay: 174 };
    if (side === "bottom") return { x: 196 + 138 * i, y: 906, w: 130, h: 118, ax: 196 + 138 * i + 65, ay: 906 };
    if (side === "left") return { x: 16, y: 192 + 140 * i, w: 170, h: 128, ax: 186, ay: 192 + 140 * i + 64 };
    return { x: 894, y: 192 + 140 * i, w: 170, h: 128, ax: 894, ay: 192 + 140 * i + 64 };
  }
  function mouthPoint(side, i, k, n) {
    const arc = { top: [-2.6, -0.55], right: [-0.45, 0.45], bottom: [0.7, 2.45], left: [2.7, 3.6] }[side];
    const u = (i * n + k + 0.5) / (5 * n);
    const a = arc[0] + (arc[1] - arc[0]) * u;
    return { x: MOUTH.x + Math.cos(a) * MOUTH.rx, y: MOUTH.y + Math.sin(a) * MOUTH.ry };
  }
  function ring(u, t) {
    const y = MOUTH.y + (TIP.y - MOUTH.y) * u;
    const rx = (MOUTH.rx - 10) * Math.pow(1 - u, 0.8) + 10;
    return { x: MOUTH.x + Math.sin(t * 0.0012 + u * 5) * 16 * u, y, rx, ry: rx * 0.2 };
  }
  function layout() { square.style.transform = `scale(${frame.clientWidth / S})`; }

  // Shrink a big-mode title until it fits inside its card, so "Bank Nifty 1y" never loses its "1y".
  function fitTitle(li) {
    const t = li.querySelector(".t");
    const cs = getComputedStyle(li);
    const room = li.clientWidth - parseFloat(cs.paddingLeft) - parseFloat(cs.paddingRight);
    t.style.width = "max-content";
    let px = parseFloat(getComputedStyle(t).fontSize);
    while (t.scrollWidth > room && px > 16) t.style.fontSize = (px -= 1) + "px";
    t.style.width = "";
  }

  /* ------------------------------------------------ build */
  function build() {
    strandsEl.innerHTML = "";
    for (const k of Object.keys(ribbons)) delete ribbons[k];
    for (const side of ["top", "right", "bottom", "left"]) {
      const ul = $(`#side-${side}`);
      ul.innerHTML = "";
      snap.sides[side].forEach((c, i) => {
        const g = geom(side, i);
        const li = document.createElement("li");
        li.className = `card ${side}${c.ok ? "" : " missing"}`;
        li.tabIndex = 0;
        Object.assign(li.style, { left: g.x + "px", top: g.y + "px", width: g.w + "px", height: g.h + "px" });
        const value = BIG ? (FAMILY_SHORT[c.value] || c.value) : c.value;
        li.innerHTML = `<div class="t">${esc(BIG ? c.short || c.title : c.title)}</div><div class="v ${c.tone === "neutral" ? "" : c.tone}">${esc(value)}</div><div class="s">${esc(c.sub)}</div>`;
        ul.appendChild(li);
        if (BIG) fitTitle(li);
        const key = `${side}:${i}`;
        cards[key] = li;
        const n = Math.max(2, Math.round(2 + c.weight * 7));
        ribbons[key] = [];
        for (let k = 0; k < n; k++) {
          const end = mouthPoint(side, i, k, n);
          const j = (k - n / 2) * 2.4;
          const sx = g.ax + (side === "top" || side === "bottom" ? j : 0), sy = g.ay + (side === "left" || side === "right" ? j : 0);
          const c1 = side === "top" ? [sx, sy + 90] : side === "bottom" ? [sx, sy - 230] : side === "left" ? [sx + 130, sy] : [sx - 130, sy];
          const p = document.createElementNS(NS, "path");
          p.setAttribute("d", `M${sx},${sy} C${c1[0]},${c1[1]} ${end.x},${end.y + (side === "bottom" ? 70 : -70)} ${end.x.toFixed(1)},${end.y.toFixed(1)}`);
          p.setAttribute("stroke", SIDE_COLOR[side]);
          strandsEl.appendChild(p);
          const len = p.getTotalLength();
          p.style.strokeDasharray = len;
          p.style.strokeDashoffset = len;
          ribbons[key].push({ el: p, len, side, ok: c.ok });
        }
        bindTip(li, c, key);
      });
    }
    buildRings();
    panels();
  }

  function buildRings() {
    const f = snap.center.funnel;
    const ol = $("#rings");
    ol.innerHTML = f.map((r, i) => {
      const u = (i + 0.5) / f.length;
      const g = ring(u, 0);
      const right = i % 2 === 0;
      if (BIG) {
        const cx = g.x + (right ? 1 : -1) * Math.max(78, g.rx * 0.5);
        return `<li style="top:${(g.y - 18).toFixed(0)}px;left:${cx.toFixed(0)}px;transform:translateX(-50%)">${esc(RING_SHORT[r.test] || r.label)}<b>${r.remaining}</b></li>`;
      }
      const x = right ? g.x + g.rx + 8 : g.x - g.rx - 8;
      return `<li style="top:${(g.y - 9).toFixed(0)}px;${right ? `left:${x.toFixed(0)}px` : `right:${(S - x).toFixed(0)}px`}">${esc(r.label)}<b>${r.remaining}</b></li>`;
    }).join("");
    $("#tip-n").textContent = snap.center.survivors;
    $("#tip-sub").textContent = `of ${snap.center.tried} ideas · past data`;
  }

  function bindTip(el, c, key) {
    const tip = $("#tooltip");
    const show = (x, y) => {
      square.classList.add("focus");
      ribbons[key].forEach((r) => r.el.classList.add("hi"));
      tip.innerHTML = `<b>${esc(c.title)}</b>${esc(c.value)} · ${esc(c.sub)}<br>${esc(c.detail)}`;
      tip.hidden = false;
      const r = tip.getBoundingClientRect();
      tip.style.left = Math.max(6, Math.min(innerWidth - r.width - 6, x + 14)) + "px";
      tip.style.top = Math.max(6, Math.min(innerHeight - r.height - 6, y + 14)) + "px";
    };
    const hide = () => { square.classList.remove("focus"); ribbons[key].forEach((r) => r.el.classList.remove("hi")); tip.hidden = true; };
    el.addEventListener("mouseenter", (e) => show(e.clientX, e.clientY));
    el.addEventListener("mousemove", (e) => show(e.clientX, e.clientY));
    el.addEventListener("mouseleave", hide);
    el.addEventListener("focus", () => { const r = el.getBoundingClientRect(); show(r.right, r.top); });
    el.addEventListener("blur", hide);
  }

  /* ------------------------------------------------ panels */
  function panels() {
    const b = snap.board || { members: [], events: [] };
    $("#swarm-sub").textContent = `${b.verified || 0} verified · ${b.mismatches || 0} mismatch`;
    $("#members").innerHTML = (b.members || []).map((m) => `<li><b>${esc(m.id)}</b><span class="chip ${esc(m.state)}">${esc(m.state)}</span>
      <div>${esc(m.role === "worker" ? `${m.jobs} job(s) · ${m.tokens} tokens` : m.role === "verifier" ? `watches ${m.owns.join(", ")}` : m.done_when)}</div></li>`).join("")
      || `<li>No run yet</li>`;
    $("#events").innerHTML = (b.events || []).slice(-30).reverse().map((e) => `<li><b>${esc(e.who)}</b> ${esc(e.text)}</li>`).join("");

    const fails = snap.center.first_failures || {};
    const labels = Object.fromEntries((snap.center.funnel || []).map((f) => [f.test, f.label]));
    const max = Math.max(1, ...Object.values(fails));
    $("#fails").innerHTML = Object.entries(fails).sort((a, b) => b[1] - a[1]).map(([k, v]) =>
      `<li><span>${esc(labels[k] || k)}</span><span class="track"><span class="fill" style="width:${(v / max * 100).toFixed(1)}%;display:block"></span></span><b>${v}</b></li>`).join("")
      || `<li><span>No run yet</span></li>`;
    $("#families tbody").innerHTML = Object.entries(snap.center.families || {}).map(([f, v]) =>
      `<tr><td>${esc(f.replace(/_/g, " "))}</td><td>${v.tried}</td><td class="${v.passed ? "up" : ""}">${v.passed}</td></tr>`).join("");

    const d = snap.dip || {};
    $("#dip-sub").textContent = d.closed !== undefined ? `${d.closed} closed · win rate ${pct(d.win_rate, 0)} · ${d.underwater} under water · book ${pct(d.return)}` : "no run yet";
    $("#bags tbody").innerHTML = (d.bags || []).slice(0, 10).map((x) =>
      `<tr><td>${esc(x.symbol)}</td><td>${esc(x.since)}</td><td>${x.avg_cost}</td><td>${x.price}</td><td class="${x.unrealised < 0 ? "down" : "up"}">${pct(x.unrealised)}</td><td class="down">${pct(x.worst)}</td></tr>`).join("")
      || `<tr><td colspan="6">No open bags</td></tr>`;
    $("#watch").innerHTML = (d.watch || []).slice(0, 8).map((w) => `<li><b>${esc(w.symbol)}</b> ${pct(w.dip)} under its 5-day high
      <div class="rungs">${(w.ladder || []).map((r) => `#${r.rung} ${r.qty} @ ${r.price}`).join(" · ") || "no room under the 25% cap"}</div></li>`).join("")
      || `<li>No name is 8% under its 5-day high today.</li>`;
    drawEquity(d.equity || []);

    const m = snap.memory || {};
    $("#mem-sub").textContent = `${m.lines || 0}/${m.max_lines || 200} lines · ${m.runs || 0} runs · ${m.rounds || 0} dream rounds${m.fts ? " · FTS5" : ""}`;
    $("#mem-bar").style.width = `${Math.min(100, ((m.lines || 0) / (m.max_lines || 200)) * 100)}%`;
    $("#mem-head").textContent = (m.head || []).join("\n") || "MEMORY.md appears after the first run.";

    $("#surv tbody").innerHTML = [...(snap.survivors || []), ...(snap.demoted || [])].slice(0, 12).map((w) =>
      `<tr><td>${esc(w.symbol)}</td><td>${esc(w.family.replace(/_/g, " "))}</td><td>${w.sharpe_oos?.toFixed?.(2) ?? "—"}</td><td>${w.dsr?.toFixed?.(2) ?? "—"}</td>
       <td class="${w.status === "demoted" ? "down" : "up"}">${esc(w.status)}</td></tr>`).join("") || `<tr><td colspan="5">Nothing has survived yet</td></tr>`;
    $("#misses").innerHTML = (snap.rejected || []).slice(0, 6).map((r) => `<li><b>${esc(r.symbol)}</b> ${esc(r.family.replace(/_/g, " "))} passed ${r.passed_tests ?? "?"}/7: ${esc(r.reason)}</li>`).join("");
    $("#foot").textContent = `${snap.disclaimer} Data: ${snap.source}${snap.as_of ? ` to ${snap.as_of}` : ""}.`;
  }

  function drawEquity(points) {
    const cv = $("#equity"), c = cv.getContext("2d");
    const w = cv.width = cv.clientWidth * devicePixelRatio, h = cv.height = 150 * devicePixelRatio;
    c.clearRect(0, 0, w, h);
    if (points.length < 2) { c.fillStyle = "#a99fd6"; c.font = `${13 * devicePixelRatio}px monospace`; c.fillText("No book yet", 10, 30); return; }
    const ys = points.map((p) => p.equity), lo = Math.min(...ys), hi = Math.max(...ys);
    const X = (i) => (i / (ys.length - 1)) * (w - 8) + 4, Y = (v) => h - 6 - ((v - lo) / (hi - lo || 1)) * (h - 12);
    const g = c.createLinearGradient(0, 0, w, 0); g.addColorStop(0, "#22d3ee"); g.addColorStop(1, "#b026ff");
    c.beginPath(); ys.forEach((v, i) => (i ? c.lineTo(X(i), Y(v)) : c.moveTo(X(i), Y(v))));
    c.strokeStyle = g; c.lineWidth = 2 * devicePixelRatio; c.shadowColor = "#b026ff"; c.shadowBlur = 10; c.stroke(); c.shadowBlur = 0;
  }

  /* ------------------------------------------------ animation */
  function seed(n) { for (let i = 0; i < n; i++) swirl.push({ u: Math.random(), a: rand(0, 6.28), v: rand(5e-5, 1.1e-4), w: rand(0.0012, 0.0024) }); }

  function play() {
    Object.values(ribbons).flat().forEach((r) => { r.el.style.transition = "none"; r.el.style.strokeDashoffset = r.len; });
    Object.values(cards).forEach((c) => c.classList.remove("lit"));
    const keys = Object.keys(ribbons);
    keys.forEach((key, n) => setTimeout(() => {
      cards[key]?.classList.add("lit");
      ribbons[key].forEach((r, k) => { r.el.style.transition = reduced ? "none" : `stroke-dashoffset 900ms cubic-bezier(.3,.7,.2,1) ${k * 25}ms`; r.el.style.strokeDashoffset = 0; });
    }, reduced ? 0 : n * 90));
  }

  function draw(t, dt) {
    fx.clearRect(0, 0, S, S);
    const f = snap ? snap.center.funnel : [];
    const levels = Math.max(8, f.length);
    for (let i = 0; i < 26; i++) {
      const u = i / 25, g = ring(u, t);
      const band = Math.min(levels - 1, Math.floor(u * levels));
      fx.strokeStyle = RING_COLORS[band % RING_COLORS.length];
      fx.globalAlpha = 0.16 + 0.26 * (1 - u);
      fx.lineWidth = 1.3;
      fx.beginPath(); fx.ellipse(g.x, g.y, g.rx, g.ry, 0, 0, Math.PI * 2); fx.stroke();
    }
    // the gate: at each ring, a share of particles equal to that test's kill rate is flung out
    const kill = f.map((r, i) => (i === 0 || !f[i - 1].remaining ? 0 : 1 - r.remaining / f[i - 1].remaining));
    for (const p of swirl) {
      const before = p.u;
      if (!paused) { p.u += p.v * dt * (1 + p.u * 1.4); p.a += p.w * dt * (1 + p.u * 3); }
      if (f.length > 1) {
        const k0 = Math.floor(before * f.length), k1 = Math.floor(p.u * f.length);
        if (k1 > k0 && k1 < f.length && Math.random() < kill[k1]) {
          const g = ring(p.u, t);
          dropouts.push({ x: g.x + Math.cos(p.a) * g.rx, y: g.y + Math.sin(p.a) * g.ry, vx: Math.cos(p.a) * 0.18, vy: -0.05, life: 1 });
          p.u = 0; p.a = rand(0, 6.28);
          continue;
        }
      }
      if (p.u >= 1) { p.u = 0; p.a = rand(0, 6.28); }
      const g = ring(p.u, t), front = Math.sin(p.a) > 0;
      fx.globalAlpha = front ? 0.95 : 0.35;
      fx.fillStyle = RING_COLORS[Math.min(RING_COLORS.length - 1, Math.floor(p.u * RING_COLORS.length))];
      fx.beginPath(); fx.arc(g.x + Math.cos(p.a) * g.rx, g.y + Math.sin(p.a) * g.ry, front ? 2.3 : 1.5, 0, 6.29); fx.fill();
    }
    for (let i = dropouts.length - 1; i >= 0; i--) {
      const d = dropouts[i];
      if (!paused) { d.x += d.vx * dt; d.y += d.vy * dt; d.vy += 0.0004 * dt; d.life -= 0.0012 * dt; }
      if (d.life <= 0) { dropouts.splice(i, 1); continue; }
      fx.globalAlpha = d.life * 0.8; fx.fillStyle = "#ff5c8a";
      fx.beginPath(); fx.arc(d.x, d.y, 1.8, 0, 6.29); fx.fill();
    }
    for (let i = inflow.length - 1; i >= 0; i--) {
      const p = inflow[i];
      if (!paused) p.t += p.v * dt;
      if (p.t >= 1) { inflow.splice(i, 1); continue; }
      const pt = p.r.el.getPointAtLength(p.t * p.r.len);
      fx.globalAlpha = Math.sin(p.t * Math.PI); fx.fillStyle = p.c; fx.shadowColor = p.c; fx.shadowBlur = 10;
      fx.beginPath(); fx.arc(pt.x, pt.y, 2.3, 0, 6.29); fx.fill(); fx.shadowBlur = 0;
    }
    const glow = fx.createRadialGradient(TIP.x, TIP.y, 0, TIP.x, TIP.y, 60);
    glow.addColorStop(0, snap && snap.center.survivors ? "rgba(61,255,197,.55)" : "rgba(176,38,255,.45)"); glow.addColorStop(1, "rgba(0,0,0,0)");
    fx.globalAlpha = 0.75 + 0.25 * Math.sin(t * 0.004); fx.fillStyle = glow;
    fx.beginPath(); fx.arc(TIP.x, TIP.y, 60, 0, 6.29); fx.fill(); fx.globalAlpha = 1;
  }

  let last = performance.now();
  function loop(t) {
    const dt = Math.min(50, t - last); last = t;
    if (snap && !reduced) {
      if (!paused && Math.random() < 0.3) {
        const keys = Object.keys(ribbons), list = ribbons[keys[(Math.random() * keys.length) | 0]] || [];
        const r = list[(Math.random() * list.length) | 0];
        if (r && r.ok) inflow.push({ r, t: 0, v: rand(6e-4, 1e-3), c: SIDE_COLOR[r.side] });
      }
      draw(t, paused ? 0 : dt);
    }
    requestAnimationFrame(loop);
  }

  /* ------------------------------------------------ data */
  async function load() {
    try {
      const r = await fetch("/api/snapshot");
      const body = await r.json();
      if (!r.ok) throw new Error((body.problems || [body.error]).join("; "));
      snap = body;
    } catch (e) { $("#status").textContent = `snapshot failed: ${e.message}`; return; }
    build(); layout();
    if (!swirl.length) seed(reduced ? 0 : 220);
    if (reduced) draw(performance.now(), 0);
    play();
    $("#status").textContent = snap.ready ? `data: ${snap.source}${snap.source === "demo" ? " (synthetic)" : ""} · as of ${snap.as_of} · ${snap.center.tried} ideas` : "No run yet: press Run research";
  }

  async function poll() {
    for (;;) {
      await new Promise((r) => setTimeout(r, 2000));
      const s = await (await fetch("/api/status")).json();
      $("#status").textContent = s.running ? `${s.stage} · ${s.done}/${s.total} symbols` : s.error ? `failed: ${s.error}` : "done";
      if (!s.running) return s;
    }
  }

  $("#run-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const btn = $("#f-run"); btn.disabled = true;
    try {
      const r = await fetch("/api/run", { method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ provider: $("#f-provider").value, workers: Number($("#f-workers").value) }) });
      if (!r.ok) throw new Error((await r.json()).error);
      await poll();
      await load();
    } catch (err) { $("#status").textContent = `run failed: ${err.message}`; }
    finally { btn.disabled = false; }
  });

  $("#mem-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const q = $("#mem-q").value.trim();
    if (!q) return;
    const r = await (await fetch(`/api/memory/search?q=${encodeURIComponent(q)}`)).json();
    $("#mem-hits").innerHTML = r.hits.map((h) => `<li><b>${esc(h.section)}</b> ${esc(h.text)} <small>${esc((h.ts || "").slice(0, 16))}</small></li>`).join("") || "<li>No match</li>";
  });

  addEventListener("keydown", (e) => {
    if (e.target.closest("input, select, button")) return;
    if (e.key === " ") { e.preventDefault(); paused = !paused; }
    if (e.key.toLowerCase() === "r") play();
  });
  addEventListener("resize", () => { layout(); if (snap) drawEquity(snap.dip.equity || []); });
  layout();
  load();
  requestAnimationFrame(loop);
})();
