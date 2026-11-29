(function () {
  "use strict";
  const E = window.Engine;
  const Z = E.ZONES;
  const ICON = { GREEN: "●", AMBER: "▲", RED: "■" };
  const ZCOL = { GREEN: "#0ca30c", AMBER: "#fab219", RED: "#d03b3b" };
  const LF_RAMP = ["#cde2fb", "#9ec5f4", "#6da7ec", "#3987e5", "#256abf", "#184f95", "#0d366b"]; // sequential blue
  const DOW = ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"];
  const MON = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
  const reduceMotion = window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  const $ = (id) => document.getElementById(id);
  const esc = (s) => String(s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

  /* ---------------- Formatting ---------------- */
  const MINUS = "−";
  function money(v, o = {}) {
    if (v == null || !isFinite(v)) return "—";
    const d = o.dp ?? 0;
    const a = Math.abs(v).toLocaleString("en-US", { minimumFractionDigits: d, maximumFractionDigits: d });
    const neg = v < 0 && Math.abs(v) >= 0.5 * Math.pow(10, -d);
    return (neg ? MINUS : o.sign && v > 0 ? "+" : "") + "$" + a;
  }
  const pctFix = (v, d = 1) => (v == null || !isFinite(v) ? "—" : (v * 100).toFixed(d) + "%");
  const pctSmart = (v) => (v == null || !isFinite(v) ? "—" : (Math.abs(v * 100 - Math.round(v * 100)) < 1e-9 ? Math.round(v * 100) + "%" : (v * 100).toFixed(1) + "%"));
  const int = (v) => (v == null || !isFinite(v) ? "—" : Math.round(v).toLocaleString("en-US"));
  const tickets = (v) => (v == null ? "—" : v < 10 && v > 0 && Math.round(v) !== v ? v.toFixed(1) : int(Math.ceil(v - 1e-9)));
  const dateLong = (iso) => { const d = new Date(iso + "T00:00:00Z"); return `${DOW[d.getUTCDay()]} ${d.getUTCDate()} ${MON[d.getUTCMonth()]} ${d.getUTCFullYear()}`; };
  const dateShort = (iso) => { const d = new Date(iso + "T00:00:00Z"); return `${DOW[d.getUTCDay()]} ${d.getUTCDate()} ${MON[d.getUTCMonth()]}`; };
  const badge = (z, extra = "") => `<span class="badge ${z}"><i class="zi" aria-hidden="true">${ICON[z]}</i>${z}${extra}</span>`;

  /** Animate a number into an element; safe to call every frame (cancels the previous tween). */
  function tween(el, to, fmt, dur = 450) {
    if (!el) return;
    if (to == null || !isFinite(to)) { cancelAnimationFrame(el._raf); el._v = null; el.textContent = fmt(to); return; }
    const from = el._v;
    el._v = to;
    cancelAnimationFrame(el._raf);
    if (reduceMotion || from == null || !isFinite(from) || from === to) { el.textContent = fmt(to); return; }
    const t0 = performance.now();
    const step = (t) => {
      const k = Math.min(1, (t - t0) / dur);
      const e = 1 - Math.pow(1 - k, 3);
      el.textContent = fmt(from + (to - from) * e);
      if (k < 1) el._raf = requestAnimationFrame(step);
    };
    el._raf = requestAnimationFrame(step);
  }

  /* ---------------- State ---------------- */
  const state = {
    rows: [], fds: [], source: "", isSample: true, check: null,
    p: E.clone(E.DEFAULTS),
    selected: null, colorMode: "zone", userColorMode: "zone",
    tab: "flights", presenting: false, step: 1,
    res: null, deskStart: null,
  };

  /* ---------------- Controls ---------------- */
  const CONTROLS = [
    { group: "grpZones", id: "amberMin", label: `${ICON.AMBER} Amber starts at`, min: 40, max: 95, step: 1, unit: "%", scale: 100, get: (p) => p.amberMin, set: (p, v) => { p.amberMin = v; } },
    { group: "grpZones", id: "redMin", label: `${ICON.RED} Red starts at`, min: 45, max: 100, step: 1, unit: "%", scale: 100, get: (p) => p.redMin, set: (p, v) => { p.redMin = v; } },
    { group: "grpRates", id: "rG", zone: "GREEN", label: `${ICON.GREEN} Green rate`, min: 0, max: 10, step: 0.1, unit: "%", scale: 100, get: (p) => p.rates.GREEN, set: (p, v) => { p.rates.GREEN = v; } },
    { group: "grpRates", id: "rA", zone: "AMBER", label: `${ICON.AMBER} Amber rate`, min: 0, max: 10, step: 0.1, unit: "%", scale: 100, get: (p) => p.rates.AMBER, set: (p, v) => { p.rates.AMBER = v; } },
    { group: "grpRates", id: "rR", zone: "RED", label: `${ICON.RED} Red rate`, min: 0, max: 10, step: 0.1, unit: "%", scale: 100, get: (p) => p.rates.RED, set: (p, v) => { p.rates.RED = v; } },
    { group: "grpUplift", id: "uG", zone: "GREEN", label: `${ICON.GREEN} Green flights`, min: 0, max: 50, step: 1, unit: "%", scale: 100, get: (p) => p.uplift.GREEN, set: (p, v) => { p.uplift.GREEN = v; } },
    { group: "grpUplift", id: "uA", zone: "AMBER", label: `${ICON.AMBER} Amber flights`, min: 0, max: 50, step: 1, unit: "%", scale: 100, get: (p) => p.uplift.AMBER, set: (p, v) => { p.uplift.AMBER = v; } },
    { group: "grpUplift", id: "uR", zone: "RED", label: `${ICON.RED} Red flights`, min: 0, max: 50, step: 1, unit: "%", scale: 100, get: (p) => p.uplift.RED, set: (p, v) => { p.uplift.RED = v; } },
    { group: "grpCost", id: "vc", label: "Variable cost per passenger", min: 0, max: 300, step: 5, unit: "$", scale: 1, get: (p) => p.varCost, set: (p, v) => { p.varCost = v; } },
    { group: "grpCost", id: "cn", label: "Cannibalisation (moved, not new)", min: 0, max: 100, step: 5, unit: "%", scale: 100, get: (p) => p.cannib, set: (p, v) => { p.cannib = v; } },
  ];

  function buildControls() {
    for (const c of CONTROLS) {
      const wrap = document.createElement("div");
      wrap.className = "ctl" + (c.zone ? " z-" + c.zone : "");
      const lab = c.label.replace(/^([●▲■])/, '<i class="zi" aria-hidden="true">$1</i>');
      wrap.innerHTML = `
        <label for="r-${c.id}">${lab}</label>
        <input type="range" id="r-${c.id}" min="${c.min}" max="${c.max}" step="${c.step}" aria-label="${esc(c.label.replace(/^[●▲■]\s*/, ""))}">
        <div class="numbox">${c.unit === "$" ? "<span>$</span>" : ""}<input type="number" id="n-${c.id}" min="${c.min}" max="${c.max}" step="${c.step}" inputmode="decimal" aria-label="${esc(c.label.replace(/^[●▲■]\s*/, ""))} value">${c.unit === "%" ? "<span>%</span>" : ""}</div>`;
      $(c.group).appendChild(wrap);
      const r = wrap.querySelector("input[type=range]");
      const n = wrap.querySelector("input[type=number]");
      const apply = (raw, src) => {
        let v = parseFloat(raw);
        if (!isFinite(v)) return;                      // ignore half-typed values
        v = Math.min(c.max, Math.max(c.min, v));
        c.set(state.p, Math.round((v / c.scale) * 1e6) / 1e6);
        enforceThresholds(c.id);
        syncControls(src);
        schedule();
      };
      r.addEventListener("input", () => apply(r.value, r));
      n.addEventListener("input", () => apply(n.value, n));
      n.addEventListener("change", () => syncControls());   // normalise on blur
    }
  }

  /** Keep Amber below Red by at least one point. */
  function enforceThresholds(changed) {
    const p = state.p;
    if (p.redMin - p.amberMin < 0.0099) {
      if (changed === "amberMin") p.redMin = Math.min(1, Math.round((p.amberMin + 0.01) * 100) / 100);
      else p.amberMin = Math.max(0.01, Math.round((p.redMin - 0.01) * 100) / 100);
      if (p.redMin - p.amberMin < 0.0099) p.amberMin = Math.round((p.redMin - 0.01) * 100) / 100;
    }
  }

  function syncControls(except) {
    for (const c of CONTROLS) {
      const v = Math.round(c.get(state.p) * c.scale * 1000) / 1000;
      const r = $("r-" + c.id), n = $("n-" + c.id);
      if (r !== except) r.value = v;
      if (n !== except) n.value = v;
    }
  }

  /* ---------------- Render scheduling ---------------- */
  let pending = false;
  function schedule() {
    if (pending) return;
    pending = true;
    requestAnimationFrame(() => { pending = false; render(); });
  }

  function safe(name, fn) {
    try { fn(); } catch (e) { console.error(name, e); }
  }

  function render() {
    if (!state.fds.length) return;
    try { state.res = E.analyse(state.fds, state.p); } catch (e) { console.error(e); return; }
    safe("heatmap", updateHeatmap);
    safe("tiles", renderZoneTiles);
    safe("legend", renderLegend);
    safe("detail", renderDetail);
    safe("money", renderMoney);
    safe("sens", renderSensitivity);
    safe("agency", renderAgency);
    safe("pilot", renderPilot);
    safe("story", renderStory);
  }

  /* ---------------- Heat map ---------------- */
  let hmCells = [];      // [row][col] -> element
  let hmFlights = [], hmDates = [];
  let focusRC = [0, 0];

  function buildHeatmap() {
    const hm = $("heatmap");
    hm.innerHTML = "";
    hmFlights = [...new Set(state.fds.map((f) => f.flight))];
    const d0 = state.fds.map((f) => f.date).sort();
    hmDates = [];
    if (d0.length) {
      const first = Date.parse(d0[0]), last = Date.parse(d0[d0.length - 1]);
      const days = Math.round((last - first) / 86400000);
      if (days <= 120) for (let i = 0; i <= days; i++) hmDates.push(new Date(first + i * 86400000).toISOString().slice(0, 10));
      else hmDates = [...new Set(d0)];
    }
    hm.style.gridTemplateColumns = `5.6rem repeat(${hmDates.length}, minmax(2.05rem, 1fr))`;
    const byKey = new Map(state.fds.map((f) => [f.key, f]));
    const head = document.createElement("div");
    head.setAttribute("role", "row");
    head.style.display = "contents";
    head.innerHTML = `<div class="hm-corner" role="columnheader">${hmDates.length ? MON[new Date(hmDates[0] + "T00:00:00Z").getUTCMonth()] + " " + hmDates[0].slice(0, 4) : ""}</div>` +
      hmDates.map((d) => { const dt = new Date(d + "T00:00:00Z"); const we = [0, 6].includes(dt.getUTCDay()); return `<div class="hm-col${we ? " we" : ""}" role="columnheader" aria-label="${dateLong(d)}"><span>${DOW[dt.getUTCDay()][0]}</span><b>${dt.getUTCDate()}</b></div>`; }).join("");
    hm.appendChild(head);
    hmCells = hmFlights.map((fl, ri) => {
      const row = document.createElement("div");
      row.setAttribute("role", "row");
      row.style.display = "contents";
      row.innerHTML = `<div class="hm-rowh" role="rowheader">Flight ${esc(fl)}</div>`;
      hm.appendChild(row);
      return hmDates.map((d, ci) => {
        const fd = byKey.get(`${fl}|${d}`);
        const el = document.createElement("div");
        el.setAttribute("role", "gridcell");
        el.tabIndex = -1;
        el.dataset.r = ri; el.dataset.c = ci;
        if (fd) { el.className = "cell"; el.dataset.key = fd.key; el.innerHTML = `<i class="zi" aria-hidden="true"></i><span class="v"></span>`; }
        else { el.className = "cell empty"; el.setAttribute("aria-label", `Flight ${fl}, ${dateLong(d)}: no data`); el.innerHTML = `<span class="v" aria-hidden="true">–</span>`; }
        row.appendChild(el);
        return el;
      });
    });
    // first focusable cell
    const first = hmCells.flat().find((c) => c.dataset.key);
    if (first) { first.tabIndex = 0; focusRC = [+first.dataset.r, +first.dataset.c]; }
  }

  function lfColor(lf) {
    const i = lf < 0.4 ? 0 : lf < 0.5 ? 1 : lf < 0.6 ? 2 : lf < 0.7 ? 3 : lf < 0.8 ? 4 : lf < 0.9 ? 5 : 6;
    return { bg: LF_RAMP[i], fg: i >= 3 ? "#fff" : "#0b0b0b" };
  }

  function updateHeatmap() {
    const byKey = new Map(state.res.fds.map((f) => [f.key, f]));
    for (const row of hmCells) for (const el of row) {
      const k = el.dataset.key;
      if (!k) continue;
      const f = byKey.get(k);
      el.classList.remove("GREEN", "AMBER", "RED", "mode-zone", "mode-lf");
      el.classList.add(f.zone, state.colorMode === "zone" ? "mode-zone" : "mode-lf");
      const zi = el.firstChild, v = el.lastChild;
      if (state.colorMode === "zone") {
        el.style.backgroundColor = ""; el.style.color = "";
        zi.textContent = ICON[f.zone]; zi.style.color = "";
      } else {
        const c = lfColor(f.lf);
        el.style.backgroundColor = c.bg; el.style.color = c.fg;
        zi.textContent = ICON[f.zone]; zi.style.color = c.fg;
      }
      v.textContent = Math.round(f.lf * 100);
      el.setAttribute("aria-label", `Flight ${f.flight}, ${dateLong(f.date)}: ${int(f.total)} of ${state.p.capacity} seats sold, load factor ${pctFix(f.lf)}, ${f.zone} zone, commission ${money(f.flat)} at flat 3% versus ${money(f.tiered)} tiered`);
      el.setAttribute("aria-selected", String(state.selected === k));
    }
  }

  function renderLegend() {
    const p = state.p;
    if (state.colorMode === "zone") {
      $("hmLegend").innerHTML =
        badge("GREEN", ` &lt; ${pctSmart(p.amberMin)} · ${pctSmart(p.rates.GREEN)}`) +
        badge("AMBER", ` ${pctSmart(p.amberMin)}–${pctSmart(p.redMin)} · ${pctSmart(p.rates.AMBER)}`) +
        badge("RED", ` ≥ ${pctSmart(p.redMin)} · ${pctSmart(p.rates.RED)}`);
    } else {
      const labels = ["<40", "40", "50", "60", "70", "80", "90+"];
      $("hmLegend").innerHTML = `<div class="lf-legend">Load factor <div class="ramp">${LF_RAMP.map((c, i) => `<i style="background:${c}" title="${labels[i]}%"></i>`).join("")}</div> <span>&lt;40% → 90%+</span></div>`;
    }
    $("hmSub").textContent = state.colorMode === "zone"
      ? "Each square is one flight-day, coloured by zone. The number is the load factor (%). Hover for details, click to open."
      : "Each square is one flight-day, coloured by how full it was. The number is the load factor (%). Hover for details, click to open.";
  }

  function renderZoneTiles() {
    const r = state.res, p = state.p;
    const desc = { GREEN: `LF below ${pctSmart(p.amberMin)}`, AMBER: `LF ${pctSmart(p.amberMin)} to ${pctSmart(p.redMin)}`, RED: `LF ${pctSmart(p.redMin)} and above` };
    const el = $("zoneTiles");
    if (!el.children.length) el.innerHTML = Z.map((z) => `<div class="ztile ${z}"><div class="big num" id="zt-${z}">0</div><div><div class="t1"><i class="zi ${z}" aria-hidden="true">${ICON[z]}</i> ${z} flight-days</div><div class="t2" id="ztd-${z}"></div></div></div>`).join("");
    for (const z of Z) {
      tween($("zt-" + z), r.byZone[z].n, int, 350);
      $("ztd-" + z).textContent = `${desc[z]} · agents earn ${pctSmart(p.rates[z])}`;
    }
  }

  function tipHtml(f) {
    return `<div class="h">Flight ${esc(f.flight)} · ${dateShort(f.date)}</div><table>
      <tr><td>Tickets sold</td><td>${int(f.total)} of ${state.p.capacity}</td></tr>
      <tr><td>Load factor</td><td>${pctFix(f.lf)}</td></tr>
      <tr><td>Zone</td><td>${ICON[f.zone]} ${f.zone} · ${pctSmart(f.rate)}</td></tr>
      <tr><td>Commissionable tickets</td><td>${int(f.comm)}</td></tr>
      <tr><td>Commission at flat 3%</td><td>${money(f.flat)}</td></tr>
      <tr><td>Commission, tiered</td><td>${money(f.tiered)}</td></tr></table>`;
  }

  function showTip(el, x, y) {
    const f = state.res && state.res.fds.find((d) => d.key === el.dataset.key);
    if (!f) return hideTip();
    const tip = $("tip");
    tip.innerHTML = tipHtml(f);
    tip.classList.add("show");
    const r = tip.getBoundingClientRect();
    let left = x + 16, top = y + 16;
    if (left + r.width > window.innerWidth - 8) left = x - r.width - 16;
    if (top + r.height > window.innerHeight - 8) top = y - r.height - 16;
    tip.style.left = Math.max(8, left) + "px";
    tip.style.top = Math.max(8, top) + "px";
  }
  function hideTip() { $("tip").classList.remove("show"); }

  function bindHeatmap() {
    const hm = $("heatmap");
    hm.addEventListener("mousemove", (e) => {
      const el = e.target.closest(".cell");
      if (el && el.dataset.key) showTip(el, e.clientX, e.clientY); else hideTip();
    });
    hm.addEventListener("mouseleave", hideTip);
    hm.addEventListener("click", (e) => {
      const el = e.target.closest(".cell");
      if (el && el.dataset.key) { focusCell(+el.dataset.r, +el.dataset.c, false); select(el.dataset.key); }
    });
    hm.addEventListener("focusin", (e) => {
      const el = e.target.closest(".cell");
      if (el && el.dataset.key) { const r = el.getBoundingClientRect(); showTip(el, r.right - 8, r.bottom - 8); }
    });
    hm.addEventListener("focusout", hideTip);
    hm.addEventListener("keydown", (e) => {
      const [r, c] = focusRC;
      const mv = { ArrowLeft: [0, -1], ArrowRight: [0, 1], ArrowUp: [-1, 0], ArrowDown: [1, 0] }[e.key];
      if (mv) {
        e.preventDefault(); e.stopPropagation();
        let nr = r, nc = c;
        for (let i = 0; i < 400; i++) {             // skip empty cells
          nr = Math.min(hmCells.length - 1, Math.max(0, nr + mv[0]));
          nc = Math.min(hmDates.length - 1, Math.max(0, nc + mv[1]));
          if (hmCells[nr][nc].dataset.key) break;
          if ((mv[0] && (nr === 0 || nr === hmCells.length - 1)) || (mv[1] && (nc === 0 || nc === hmDates.length - 1))) { if (!hmCells[nr][nc].dataset.key) { nr = r; nc = c; } break; }
        }
        focusCell(nr, nc, true);
      } else if (e.key === "Enter" || e.key === " ") {
        e.preventDefault(); e.stopPropagation();
        const el = hmCells[r][c];
        if (el.dataset.key) select(el.dataset.key);
      } else if (e.key === "Escape") hideTip();
    });
  }

  function focusCell(r, c, move) {
    const prev = hmCells[focusRC[0]] && hmCells[focusRC[0]][focusRC[1]];
    if (prev) prev.tabIndex = -1;
    focusRC = [r, c];
    const el = hmCells[r][c];
    el.tabIndex = 0;
    if (move) el.focus();
  }

  function select(key) {
    state.selected = key;
    for (const row of hmCells) for (const el of row) if (el.dataset.key) el.setAttribute("aria-selected", String(el.dataset.key === key));
    renderDetail();
  }

  /* ---------------- Seat / plane panel ---------------- */
  const SEATS_PER_ROW = 5, SEAT_Y = [60, 71, 87, 98, 109];
  let seatEls = [];
  function buildPlane() {
    const cap = state.p.capacity;
    const rows = Math.ceil(cap / SEATS_PER_ROW);
    const pitch = Math.min(12, 600 / rows);
    const svg = $("plane");
    const startX = 100 + (rows - 1) * pitch;  // front of the plane is on the right
    let s = `<g fill="#ecebe7" stroke="#d3d2cc" stroke-width="1.5">
      <polygon points="345,55 430,55 392,6 368,6"/><polygon points="345,125 430,125 392,174 368,174"/>
      <polygon points="62,58 100,58 74,20 58,20"/></g>
      <path d="M70,52 H700 C742,52 756,80 756,90 C756,100 742,128 700,128 H70 C54,128 44,108 44,90 C44,72 54,52 70,52 Z" fill="#fcfcfb" stroke="#b9b8b1" stroke-width="2"/>
      <g>`;
    for (let i = 0; i < cap; i++) {
      const row = Math.floor(i / SEATS_PER_ROW), col = i % SEATS_PER_ROW;
      const x = startX - row * pitch, y = SEAT_Y[col];
      s += `<g><rect class="seat empty" x="${x.toFixed(1)}" y="${y}" width="${(pitch * 0.78).toFixed(1)}" height="9" rx="2" stroke-width="1"/><circle class="dot" cx="${(x + pitch * 0.39).toFixed(1)}" cy="${y + 4.5}" r="2" opacity="0"/></g>`;
    }
    s += `</g><text x="736" y="94" font-size="10" fill="#6f6e68" text-anchor="middle" aria-hidden="true">▶</text>`;
    svg.innerHTML = s;
    seatEls = [...svg.querySelectorAll(".seat")].map((r) => ({ r, d: r.nextElementSibling }));
  }

  function renderDetail() {
    const r = state.res;
    if (!r) return;
    let f = r.fds.find((d) => d.key === state.selected);
    if (!f) { f = r.fds.find((d) => d.zone === "GREEN") || r.fds[0]; if (!f) return; state.selected = f.key; updateHeatmap(); }
    const cap = state.p.capacity;
    $("dTitle").textContent = `Flight ${f.flight} · ${dateLong(f.date)}`;
    $("dLine").innerHTML = `${int(f.total)} of ${cap} sold <span aria-hidden="true">·</span> <i class="zi ${f.zone}" aria-hidden="true">${ICON[f.zone]}</i> ${f.zone} <span aria-hidden="true">·</span> agents earn ${pctSmart(f.rate)}`;
    $("dBadge").innerHTML = badge(f.zone, ` · LF ${pctFix(f.lf)}`);
    const sold = Math.min(cap, Math.max(0, Math.round(f.total)));
    const comm = Math.min(sold, Math.max(0, Math.round(f.comm)));
    seatEls.forEach((s, i) => {
      const isSold = i < sold;
      s.r.setAttribute("class", isSold ? `seat sold ${f.zone}` : "seat empty");
      const isComm = isSold && comm > 0 && Math.floor(((i + 1) * comm) / sold) > Math.floor((i * comm) / sold);
      s.d.setAttribute("opacity", isComm ? "1" : "0");
      s.d.style.fill = f.zone === "AMBER" ? "#0b0b0b" : "#fff";
    });
    const lg = $("lgSold");
    lg.style.background = ZCOL[f.zone]; lg.style.borderColor = ZCOL[f.zone];
    tween($("dSold"), f.total, (v) => `${int(v)}`);
    tween($("dComm"), f.comm, int);
    tween($("dFlat"), f.flat, (v) => money(v));
    tween($("dTier"), f.tiered, (v) => money(v));
    $("dSold").title = `${int(f.avail)} seats left`;
  }

  /* ---------------- Money ---------------- */
  function renderMoney() {
    const r = state.res, t = r.totals, be = r.breakEven, ct = r.costTest;
    tween($("mCurTotal"), t.flat, (v) => money(v));
    tween($("mNewTotal"), t.totalNew, (v) => money(v));
    const net = $("mNet");
    tween(net, t.net, (v) => money(v, { sign: true }));
    net.className = "hero " + (t.net >= 0 ? "net-pos" : "net-neg");
    net.setAttribute("aria-label", `Net impact ${t.net >= 0 ? "gain" : "loss"} of ${money(Math.abs(t.net))}`);
    tween($("mExisting"), t.tiered, (v) => `${money(v)} (${money(v - t.flat, { sign: true })} vs 3%)`);
    tween($("mIncComm"), t.incComm, (v) => money(v));
    tween($("mInc"), t.inc, (v) => int(v));
    $("mIncNote").textContent = state.p.cannib > 0 ? `(${int(t.trueInc)} truly new)` : "";
    $("mBeA").textContent = be.netZero.tickets == null ? "Not reachable" : `${tickets(be.netZero.tickets)} tickets`;
    $("mBeA").title = be.netZero.reason || "";
    $("mBeB").textContent = be.coverExtra.tickets == null ? "Not reachable" : `${tickets(be.coverExtra.tickets)} tickets`;
    const test = $("mTest");
    test.className = "test " + (ct.pass ? "pass" : "fail");
    test.innerHTML = ct.pass ? "✓ PASS" : "✗ FAIL";
    $("mTestNote").textContent = `(${money(ct.commPerTicket, { dp: 2 })} commission per extra ticket vs ${money(ct.nmr, { dp: 2 })} net marginal revenue)`;
    $("mFlatNote").textContent = be.flatRate.tickets == null
      ? `Why total commission can't drop back to the 3% level: ${be.flatRate.reason}`
      : `Total commission falls back to an average of 3% after ${tickets(be.flatRate.tickets)} extra tickets.`;

    // Zone bars
    const max = Math.max(1, ...Z.map((z) => Math.max(r.byZone[z].flat, r.byZone[z].tiered)));
    const zb = $("zoneBars");
    if (!zb.children.length) {
      zb.innerHTML = Z.map((z) => `<div class="grp"><div class="bar" id="bf-${z}" style="background:var(--current)"><span></span></div><div class="bar" id="bt-${z}" style="background:var(--tiered)"><span></span></div></div>`).join("");
      $("zoneBarsX").innerHTML = Z.map((z) => `<div><i class="zi ${z}" aria-hidden="true">${ICON[z]}</i> ${z}</div>`).join("");
    }
    for (const z of Z) {
      const bf = $("bf-" + z), bt = $("bt-" + z);
      bf.style.height = (r.byZone[z].flat / max) * 82 + "%";
      bt.style.height = (r.byZone[z].tiered / max) * 82 + "%";
      bf.firstChild.textContent = money(r.byZone[z].flat);
      bt.firstChild.textContent = money(r.byZone[z].tiered);
      bf.title = `${z}: ${money(r.byZone[z].flat)} at flat 3%`;
      bt.title = `${z}: ${money(r.byZone[z].tiered)} tiered`;
    }
    zb.setAttribute("aria-label", "Commission by zone. " + Z.map((z) => `${z}: flat ${money(r.byZone[z].flat)}, tiered ${money(r.byZone[z].tiered)}`).join("; "));

    renderWaterfall(t);
  }

  function renderWaterfall(t) {
    const steps = [
      { label: "Revenue from extra tickets", v: t.incRev },
      { label: "Commission on extra tickets", v: -t.incComm },
      { label: "Variable cost of extra passengers", v: -t.incVar },
      { label: "Extra commission on today's bookings", v: -t.delta },
    ];
    let run = 0;
    const bars = steps.map((s) => { const a = run; run += s.v; return { ...s, from: a, to: run }; });
    bars.push({ label: "Net impact vs today", v: run, from: 0, to: run, total: true });
    const lo = Math.min(0, ...bars.map((b) => Math.min(b.from, b.to)));
    const hi = Math.max(0, ...bars.map((b) => Math.max(b.from, b.to)));
    const span = hi - lo || 1;
    const H = 250, pad = 22;
    const y = (v) => pad + ((hi - v) / span) * (H - 2 * pad);
    const wf = $("wf");
    if (!wf.children.length) {
      wf.innerHTML = `<div class="zero"></div>` + bars.map((_, i) => `<div class="wb" id="wb${i}"></div><div class="wv" id="wv${i}"></div>`).join("");
      $("wfX").innerHTML = bars.map((b) => `<div>${b.label}</div>`).join("");
    }
    wf.querySelector(".zero").style.top = y(0) + "px";
    const n = bars.length;
    bars.forEach((b, i) => {
      const el = $("wb" + i), lv = $("wv" + i);
      const top = y(Math.max(b.from, b.to)), bot = y(Math.min(b.from, b.to));
      el.style.left = `calc(${(i / n) * 100}% + 14%/${n})`;
      el.style.width = `calc(${100 / n}% - 28%/${n})`;
      el.style.top = top + "px";
      el.style.height = Math.max(2, bot - top) + "px";
      el.style.background = b.total ? (b.v >= 0 ? "var(--pos)" : "var(--neg)") : b.v >= 0 ? "#7fb0e9" : "#e89a9a";
      el.title = `${b.label}: ${money(b.v, { sign: true })}`;
      lv.style.left = `${((i + 0.5) / n) * 100}%`;
      lv.style.top = (b.v >= 0 || b.total && b.v >= 0 ? top - 19 : bot + 3) + "px";
      lv.textContent = money(b.v, { sign: true });
    });
    wf.setAttribute("aria-label", "Net impact waterfall. " + bars.map((b) => `${b.label}: ${money(b.v, { sign: true })}`).join("; "));
  }

  /* ---------------- Sensitivity ---------------- */
  function renderSensitivity() {
    const s = E.sensitivity(state.fds, state.p);
    const lim = Math.max(1, ...s.grid.flat().map(Math.abs));
    const p = state.p;
    const cell = (v, mine) => {
      const a = Math.min(1, Math.abs(v) / lim);
      const bg = v >= 0 ? `rgba(42,120,214,${0.12 + 0.55 * a})` : `rgba(208,59,59,${0.15 + 0.6 * a})`;
      const fg = a > 0.6 ? "#fff" : "#0b0b0b";
      return `<td class="${mine ? "mine" : ""}" style="background:${bg};color:${fg}" title="${mine ? "Your current settings" : ""}">${v < 0 ? "▼ " : ""}${money(v, { sign: true })}</td>`;
    };
    const near = (a, b) => Math.abs(a - b) < 1e-6;
    $("sens").innerHTML = `<thead><tr><th scope="col">Extra sales on Green ↓ · moved from other flights →</th>${s.cannibLevels.map((c) => `<th scope="col">${pctSmart(c)} moved</th>`).join("")}</tr></thead><tbody>` +
      s.levels.map((u, i) => `<tr><th scope="row">+${pctSmart(u)} on Green${p.uplift.GREEN > 0 ? ` (+${pctSmart((u * p.uplift.AMBER) / p.uplift.GREEN)} Amber)` : ""}</th>${s.grid[i].map((v, j) => cell(v, near(u, p.uplift.GREEN) && near(s.cannibLevels[j], p.cannib))).join("")}</tr>`).join("") + "</tbody>";
    $("sensNote").innerHTML = "<b>Where it turns negative:</b> net impact stays positive once Green flights gain at least " +
      s.cannibLevels.map((c, j) => `${s.breakEvenUplift[j] == null ? "— (never)" : "+" + pctFix(s.breakEvenUplift[j], 1)} extra sales at ${pctSmart(c)} moved`).join(", ") +
      ". Outlined cell = your current settings (if on the grid). ▼ marks a loss.";
  }

  /* ---------------- Agency ---------------- */
  function deskList(start) {
    return state.res.fds.filter((f) => f.date >= start).sort((a, b) => a.date.localeCompare(b.date) || a.flight.localeCompare(b.flight)).slice(0, 5);
  }
  function pickDeskStart() {
    const dates = [...new Set(state.res.fds.map((f) => f.date))].sort();
    let best = dates[0], bestScore = -1;
    for (const d of dates) {
      const l = deskList(d);
      if (l.length < 5) continue;
      const score = new Set(l.map((f) => f.zone)).size * 10 + (l.some((f) => f.zone === "GREEN") ? 1 : 0);
      if (score > bestScore) { bestScore = score; best = d; }
    }
    return best;
  }

  function renderAgency() {
    const r = state.res, p = state.p;
    const sel = $("deskDate");
    const dates = [...new Set(r.fds.map((f) => f.date))].sort();
    if (sel.options.length !== dates.length) {
      sel.innerHTML = dates.map((d) => `<option value="${d}">${dateLong(d)}</option>`).join("");
      state.deskStart = pickDeskStart();
    }
    if (!state.deskStart) state.deskStart = dates[0];
    sel.value = state.deskStart;
    $("deskRows").innerHTML = deskList(state.deskStart).map((f) => {
      const fare = f.comm > 0 ? f.commRev / f.comm : r.fares[f.zone];
      return `<div class="flight-row">
        <div class="fr-f"><b>Flight ${esc(f.flight)}</b><small>${dateShort(f.date)}</small></div>
        <div class="fill-wrap"><div class="fill" aria-hidden="true"><i style="width:${Math.min(100, f.lf * 100)}%;background:${ZCOL[f.zone]}"></i></div><div class="fill-l">${int(f.avail)} seats left · ${pctFix(f.lf, 0)} full</div></div>
        <div>${badge(f.zone, ` · ${pctSmart(f.rate)} commission`)}</div>
        <div class="earn"><b>${money(fare * f.rate, { dp: 2 })}</b><small>you earn per ticket (avg fare ${money(fare)})</small></div>
        <div class="earn"><b style="color:var(--ink2)">${money(fare * p.flatRate, { dp: 2 })}</b><small>today at flat 3%</small></div>
      </div>`;
    }).join("");

    const arch = E.archetypes(r, p);
    $("arch").innerHTML = arch.map((a) => {
      const up = a.change > 0.5, down = a.change < -0.5;
      const color = up ? "var(--pos)" : down ? "var(--neg)" : "var(--ink2)";
      return `<div class="a"><div class="n">${a.name === "Mixed" ? "Mixed (like the data)" : a.name}</div>
        <div class="mixbar" aria-hidden="true">${Z.map((z) => `<i style="width:${(a.mix[z] || 0) * 100}%;background:${ZCOL[z]}"></i>`).join("")}</div>
        <div class="mix">${Z.map((z) => `${ICON[z]} ${Math.round((a.mix[z] || 0) * 100)}%`).join(" · ")}</div>
        <div class="chg" style="color:${color}">${up ? "▲ " : down ? "▼ " : ""}${money(a.change, { sign: true })}</div>
        <div class="pct" style="color:${color}">${a.changePct > 0 ? "+" : a.changePct < 0 ? MINUS : ""}${Math.abs(a.changePct * 100).toFixed(0)}% of earnings · ${a.outcome === "winner" ? "Winner" : a.outcome === "loser" ? "Loser" : "No change"}</div>
        <div class="mix">${money(a.flat)} → ${money(a.tiered)} a year</div></div>`;
    }).join("");
    $("archSub").textContent = `Commission change for an agency selling ${money(p.agencyRevenue)} of commissionable tickets a year, by where it sells (no agency IDs in the data, so these are archetypes).`;

    $("cliffs").innerHTML = E.cliffs(r, p).map((c) => `<div class="cliff"><div class="ic" aria-hidden="true">⚠</div><div>
      <b>${pctSmart(c.at)} line (seat ${c.seat} of ${p.capacity}):</b> ${badge(c.from, " " + pctSmart(c.rateFrom))} → ${badge(c.to, " " + pctSmart(c.rateTo))}<br>
      ${c.drop > 0 ? `Selling seat ${c.seat} cuts agents' commission on an average flight near the line by <b class="amt">${money(c.lost)}</b>.` : c.drop < 0 ? `Crossing the line <b>raises</b> commission by <b class="amt">${money(-c.lost)}</b>.` : "No rate change at this line."}
      <span class="note" style="display:block;margin:.2rem 0 0">Flight-days within 2 points of the line: ${c.justBelow} just below, ${c.justAbove} just above
      <span class="flag ${c.bunching ? "on" : "off"}">${c.bunching ? "⚑ Possible bunching" : "✓ No bunching today"}</span></span></div></div>`).join("");
  }

  /* ---------------- Pilot ---------------- */
  function renderPilot() {
    const r = state.res, pl = E.pilot(r, state.p);
    const P = pl.groups.pilot, C = pl.groups.control;
    const lfOf = (fl) => pl.flights.find((f) => f.flight === fl);
    $("pPilot").textContent = P.flights.length ? P.flights.map((f) => "Flight " + f).join(", ") : "—";
    $("pCtrl").textContent = C.flights.length ? C.flights.map((f) => "Flight " + f).join(", ") : "—";
    $("pPilotNote").textContent = P.flights.length ? `Avg LF ${P.flights.map((f) => pctFix(lfOf(f).avgLf, 0)).join(", ")} · ${P.flightDays} flight-days in the sample` : "";
    $("pCtrlNote").textContent = C.flights.length ? `Avg LF ${C.flights.map((f) => pctFix(lfOf(f).avgLf, 0)).join(", ")} · ${C.flightDays} flight-days in the sample` : "Add more routes for a control group";
    $("pWeeks").textContent = pl.suggestedWeeks ? `${pl.suggestedWeeks} weeks` : "—";
    $("pWeeksNote").textContent = `to detect +${pctSmart(pl.headline.mde)} agency sales`;
    $("pilotSub").textContent = `Routes are split so pilot and control look alike on load factor. Pilot routes move to tiered commission; control routes stay on flat 3%.`;
    const row = (label, a, b, f) => `<tr><td>${label}</td><td>${f(a)}</td><td>${f(b)}</td></tr>`;
    $("pKpi").innerHTML = `<thead><tr><th>KPI (baseline from sample)</th><th>Pilot</th><th>Control</th></tr></thead><tbody>
      ${row("Commissionable tickets per flight-day", P.commTicketsPerDay, C.commTicketsPerDay, (v) => v.toFixed(1))}
      ${row("Average load factor", P.avgLf, C.avgLf, (v) => pctFix(v))}
      ${row("Total commission cost (pilot tiered, control 3%)", P.commission, C.commission, (v) => money(v))}
      ${row("Net revenue after commission", P.netRevenue, C.netRevenue, (v) => money(v))}</tbody>`;
    $("pNote").textContent = `Duration: two-sample test on commissionable tickets per flight-day (95% confidence, 80% power; mean ${pl.mean.toFixed(1)}, sd ${pl.sd.toFixed(1)}), about ${pl.perWeek.toFixed(0)} flight-days a week per group. ` +
      pl.sizes.map((s) => `+${pctSmart(s.mde)} lift: ${s.weeks ? Math.ceil(s.weeks) + " weeks" : "—"}`).join(" · ") +
      `. Minimum ${pl.cfg.minWeeks} weeks to cover the 21-day zone lock plus travel. With so few routes, compare pilot vs control AND vs each group's own pre-pilot baseline (difference-in-differences); adding routes shortens the pilot.`;
  }

  /* ---------------- Presenter mode ---------------- */
  const STEPS = {
    1: { kicker: "Step 1 of 4 · The problem", title: "Flat 3% pays the same on full flights as on empty ones", tab: "flights", color: "lf" },
    2: { kicker: "Step 2 of 4 · The solution", title: "Pay agents more where we have seats to sell", tab: "flights", color: "zone" },
    3: { kicker: "Step 3 of 4 · The money", title: "Costs more on today's bookings, earns far more from the extra ones", tab: "money", color: null },
    4: { kicker: "Step 4 of 4 · Agencies & pilot", title: "Agencies that help fill seats win, and we test it before rolling out", tab: "agency", color: null },
  };

  function renderStory() {
    if (!state.presenting) return;
    const s = STEPS[state.step], r = state.res, p = state.p;
    $("storyKicker").textContent = s.kicker;
    $("storyTitle").textContent = s.title;
    let text = "";
    if (state.step === 1) {
      const full = r.fds.filter((f) => f.zone !== "GREEN");
      const fullFlat = full.reduce((a, f) => a + f.flat, 0);
      text = `Today agents earn 3% everywhere. <b>${money(fullFlat)} of ${money(r.totals.flat)} (${pctFix(r.totals.flat ? fullFlat / r.totals.flat : 0, 0)})</b> went to flight-days already at least ${pctSmart(p.amberMin)} full, where the seats would sell anyway. Darker squares = fuller flights.`;
    } else if (state.step === 2) {
      text = `<b>${ICON.GREEN} ${r.byZone.GREEN.n} Green</b> days pay ${pctSmart(p.rates.GREEN)}, <b>${ICON.AMBER} ${r.byZone.AMBER.n} Amber</b> pay ${pctSmart(p.rates.AMBER)}, <b>${ICON.RED} ${r.byZone.RED.n} Red</b> pay ${pctSmart(p.rates.RED)}. Click any square to see the plane.`;
    } else if (state.step === 3) {
      const t = r.totals;
      text = `On today's bookings the tiered model costs <b>${money(t.delta, { sign: true })}</b> vs 3%. With ${int(t.inc)} extra tickets, net impact is <b>${money(t.net, { sign: true })}</b>. It breaks even after <b>${r.breakEven.netZero.tickets == null ? "— (not reachable)" : tickets(r.breakEven.netZero.tickets)}</b> extra tickets. Cost test: <b>${r.costTest.pass ? "✓ PASS" : "✗ FAIL"}</b>.`;
    } else {
      const a = E.archetypes(r, p), pl = E.pilot(r, p);
      const g = a.find((x) => x.name.startsWith("Green")), rd = a.find((x) => x.name.startsWith("Red"));
      text = `Green-focused agencies <b>${money(g.change, { sign: true })}</b> a year per $100k sold; Red-focused <b>${money(rd.change, { sign: true })}</b>. Pilot: <b>${pl.groups.pilot.flights.map((f) => "Flight " + f).join(", ")}</b> vs control <b>${pl.groups.control.flights.map((f) => "Flight " + f).join(", ") || "—"}</b> for about <b>${pl.suggestedWeeks || "—"} weeks</b>.`;
    }
    $("storyText").innerHTML = text;
    document.querySelectorAll("#story .steps button").forEach((b) => b.setAttribute("aria-current", +b.dataset.step === state.step ? "step" : "false"));
    $("storyPrev").disabled = state.step === 1;
    $("storyNext").textContent = state.step === 4 ? "Finish ✓" : "Next →";
  }

  function goStep(n) {
    state.step = Math.min(4, Math.max(1, n));
    const s = STEPS[state.step];
    setColorMode(s.color || state.userColorMode, false);
    setTab(s.tab);
    if (state.step === 2 && state.res) {
      const cur = state.res.fds.find((f) => f.key === state.selected);
      if (!cur || cur.zone !== "GREEN") { const g = state.res.fds.find((f) => f.zone === "GREEN"); if (g) select(g.key); }
    }
    render();
    window.scrollTo({ top: 0, behavior: reduceMotion ? "auto" : "smooth" });
  }

  function setPresenting(on) {
    state.presenting = on;
    document.body.classList.toggle("presenting", on);
    setControlsVisible(!on);
    if (on) goStep(1);
    else { setColorMode(state.userColorMode, false); render(); }
  }

  function setControlsVisible(v) {
    document.body.classList.toggle("hide-controls", !v);
    $("btnControls").setAttribute("aria-pressed", String(v));
  }

  /* ---------------- Tabs & colour mode ---------------- */
  function setTab(name) {
    state.tab = name;
    for (const t of ["flights", "money", "agency"]) {
      const on = t === name;
      $("tab-" + t).setAttribute("aria-selected", String(on));
      $("tab-" + t).tabIndex = on ? 0 : -1;
      $("panel-" + t).hidden = !on;
    }
    hideTip();
  }

  function setColorMode(mode, user = true) {
    state.colorMode = mode;
    if (user) state.userColorMode = mode;
    $("modeZone").setAttribute("aria-pressed", String(mode === "zone"));
    $("modeLf").setAttribute("aria-pressed", String(mode === "lf"));
    if (state.res) { updateHeatmap(); renderLegend(); }
  }

  /* ---------------- Data loading ---------------- */
  function loadDataset(input, source, isSample) {
    const { rows, issues } = E.normaliseRows(input);
    const fds = E.buildFlightDays(rows, state.p.capacity);
    if (!fds.length) throw new Error("No flight-days found.");
    state.rows = rows; state.fds = fds; state.source = source; state.isSample = isSample;
    state.check = E.dataCheck(fds);
    state.selected = null; state.deskStart = null; state.res = null;
    $("deskDate").innerHTML = "";
    $("dataChip").textContent = `${isSample ? "Embedded sample" : "Loaded"}: ${source} · ${rows.length} rows`;
    $("dataChip").title = source;
    buildHeatmap();
    renderFooter(issues);
    render();
    return { rows: rows.length, flightDays: fds.length, issues };
  }

  function renderFooter(issues = []) {
    const c = state.check;
    const okFlat = Math.abs(c.flat - 14952) < 1, okTier = Math.abs(c.tiered - 17312) < 5;
    const okZones = c.flightDays === 62 && c.zones.GREEN === 38 && c.zones.AMBER === 11 && c.zones.RED === 13;
    const mark = (ok) => (state.isSample ? (ok ? ' <span class="ok">✓</span>' : ' <span class="bad">✗</span>') : "");
    $("footer").innerHTML = `<b>Data check</b> <span>(default rules: 5% / 2.5% / 1%, 70% and 80% lines, final LF)</span>
      <span>Flight-days: <b class="num">${c.flightDays}</b>${mark(c.flightDays === 62)}</span>
      <span>Zones: <b class="num">${c.zones.GREEN} Green / ${c.zones.AMBER} Amber / ${c.zones.RED} Red</b>${mark(okZones)}</span>
      <span>Flat 3% total: <b class="num">${money(c.flat)}</b>${mark(okFlat)}</span>
      <span>Tiered total: <b class="num">${money(c.tiered)}</b>${mark(okTier)}</span>
      <span>${state.isSample ? "Targets: 62 · 38/11/13 · $14,952 · ≈$17,312" : "Targets apply to the original sample only"}</span>
      ${issues.length ? `<span title="${esc(issues.map((i) => `${i.message}: ${i.count}`).join("\n"))}">⚠ ${issues.reduce((a, i) => a + i.count, 0)} data issues (hover)</span>` : "<span>No data issues</span>"}
      <span>Zones use final LF as a proxy for LF at booking.</span>`;
  }

  async function readFile(file) {
    const name = file.name.toLowerCase();
    toast(`Reading ${file.name}…`);
    try {
      let input;
      if (name.endsWith(".json")) input = JSON.parse(await file.text());
      else if (name.endsWith(".csv") || name.endsWith(".txt")) input = parseCSV(await file.text());
      else if (name.endsWith(".xlsx")) input = await parseXLSX(await file.arrayBuffer());
      else throw new Error("Use an .xlsx, .csv or .json file.");
      const info = loadDataset(input, file.name, false);
      toast(`Loaded ${info.rows} rows · ${info.flightDays} flight-days from ${file.name}`);
    } catch (e) {
      console.error(e);
      toast(`Couldn't load ${file.name}: ${e.message}. Kept the previous data.`, true);
    }
  }

  function parseCSV(text) {
    const rows = [];
    let row = [], cur = "", q = false;
    for (let i = 0; i < text.length; i++) {
      const ch = text[i];
      if (q) {
        if (ch === '"') { if (text[i + 1] === '"') { cur += '"'; i++; } else q = false; }
        else cur += ch;
      } else if (ch === '"') q = true;
      else if (ch === ",") { row.push(cur); cur = ""; }
      else if (ch === "\n" || ch === "\r") {
        if (ch === "\r" && text[i + 1] === "\n") i++;
        row.push(cur); cur = "";
        if (row.some((v) => v !== "")) rows.push(row);
        row = [];
      } else cur += ch;
    }
    row.push(cur);
    if (row.some((v) => v !== "")) rows.push(row);
    return rows;
  }

  /* Minimal offline .xlsx reader: unzips with the browser's DecompressionStream and
     streams the sheet XML, stopping once it is well past the last data row (the
     sample workbook has ~1M formula-only rows). */
  async function parseXLSX(buf) {
    if (typeof DecompressionStream === "undefined") throw new Error("This browser can't read .xlsx offline; save as CSV instead");
    const dv = new DataView(buf), u8 = new Uint8Array(buf);
    let eocd = -1;
    for (let i = buf.byteLength - 22; i >= Math.max(0, buf.byteLength - 70000); i--) if (dv.getUint32(i, true) === 0x06054b50) { eocd = i; break; }
    if (eocd < 0) throw new Error("Not a valid .xlsx file");
    const count = dv.getUint16(eocd + 10, true);
    let off = dv.getUint32(eocd + 16, true);
    const entries = {};
    const dec = new TextDecoder();
    for (let i = 0; i < count; i++) {
      if (dv.getUint32(off, true) !== 0x02014b50) break;
      const method = dv.getUint16(off + 10, true), csize = dv.getUint32(off + 20, true);
      const nlen = dv.getUint16(off + 28, true), elen = dv.getUint16(off + 30, true), clen = dv.getUint16(off + 32, true);
      const local = dv.getUint32(off + 42, true);
      const name = dec.decode(u8.subarray(off + 46, off + 46 + nlen));
      entries[name] = { method, csize, local };
      off += 46 + nlen + elen + clen;
    }
    const streamOf = (name) => {
      const e = entries[name];
      if (!e) return null;
      const ln = dv.getUint16(e.local + 26, true), le = dv.getUint16(e.local + 28, true);
      const start = e.local + 30 + ln + le;
      const blob = new Blob([u8.subarray(start, start + e.csize)]);
      return e.method === 0 ? blob.stream() : blob.stream().pipeThrough(new DecompressionStream("deflate-raw"));
    };
    const textOf = async (name) => { const s = streamOf(name); return s ? await new Response(s).text() : ""; };
    const unx = (s) => s.replace(/&lt;/g, "<").replace(/&gt;/g, ">").replace(/&quot;/g, '"').replace(/&apos;/g, "'").replace(/&#(\d+);/g, (_, d) => String.fromCharCode(+d)).replace(/&amp;/g, "&");

    const wb = await textOf("xl/workbook.xml");
    const rels = await textOf("xl/_rels/workbook.xml.rels");
    const sheets = [...wb.matchAll(/<sheet\b[^>]*?name="([^"]*)"[^>]*?r:id="([^"]*)"/g)].map((m) => ({ name: unx(m[1]), rid: m[2] }));
    const pick = sheets.find((s) => s.name.trim().toUpperCase() === "TKT DATA") || sheets[0];
    let target = "worksheets/sheet1.xml";
    if (pick) {
      const m = rels.match(new RegExp(`<Relationship\\b[^>]*Id="${pick.rid}"[^>]*Target="([^"]*)"`)) || rels.match(new RegExp(`<Relationship\\b[^>]*Target="([^"]*)"[^>]*Id="${pick.rid}"`));
      if (m) target = m[1];
    }
    const path = target.startsWith("/") ? target.slice(1) : "xl/" + target.replace(/^\.\//, "");
    const sst = [...(await textOf("xl/sharedStrings.xml")).matchAll(/<si>([\s\S]*?)<\/si>/g)].map((m) => unx([...m[1].matchAll(/<t[^>]*>([\s\S]*?)<\/t>/g)].map((t) => t[1]).join("")));

    const stream = streamOf(path);
    if (!stream) throw new Error("Couldn't find the worksheet in the file");
    const reader = stream.pipeThrough(new TextDecoderStream()).getReader();
    const out = [];
    let buffer = "", emptyRun = 0, done = false;
    const colIdx = (ref) => { let n = 0; for (const ch of ref.replace(/\d+/g, "")) n = n * 26 + (ch.charCodeAt(0) - 64); return n - 1; };
    while (!done) {
      const { value, done: d } = await reader.read();
      if (d) done = true; else buffer += value;
      let end;
      while ((end = buffer.indexOf("</row>")) !== -1) {
        const chunk = buffer.slice(0, end); buffer = buffer.slice(end + 6);
        const start = chunk.lastIndexOf("<row");
        const rowXml = start >= 0 ? chunk.slice(start) : chunk;
        const vals = [];
        for (const m of rowXml.matchAll(/<c\b([^>]*?)(?:\/>|>([\s\S]*?)<\/c>)/g)) {
          const attrs = m[1], inner = m[2] || "";
          const ref = (attrs.match(/\br="([A-Z]+)\d+"/) || [])[1];
          if (!ref) continue;
          const ci = colIdx(ref);
          if (ci > 5) continue;                       // only A–F (ignore derived columns)
          const type = (attrs.match(/\bt="([^"]+)"/) || [])[1];
          let v = (inner.match(/<v>([\s\S]*?)<\/v>/) || [])[1];
          if (type === "s") v = sst[+v];
          else if (type === "inlineStr") v = unx([...inner.matchAll(/<t[^>]*>([\s\S]*?)<\/t>/g)].map((t) => t[1]).join(""));
          else if (type === "str") v = v == null ? v : unx(v);
          else if (type === "e") v = null;
          else if (v != null) v = parseFloat(v);
          vals[ci] = v;
        }
        if (vals.some((v) => v != null && v !== "")) { out.push(vals); emptyRun = 0; }
        else if (out.length && ++emptyRun > 2000) { done = true; break; }
      }
      if (done) { try { await reader.cancel(); } catch (_) { /* ignore */ } }
      if (buffer.length > 5e6) buffer = buffer.slice(-1e6);
    }
    if (out.length < 2) throw new Error("The sheet looks empty");
    const width = Math.max(...out.map((r) => r.length));
    return out.map((r) => Array.from({ length: width }, (_, i) => (r[i] == null ? "" : r[i])));
  }

  let toastTimer;
  function toast(msg, err = false) {
    const t = $("toast");
    t.textContent = msg;
    t.classList.toggle("err", err);
    t.classList.add("show");
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => t.classList.remove("show"), err ? 6000 : 3500);
  }

  /* ---------------- Wiring ---------------- */
  function resetAll() {
    state.p = E.clone(E.DEFAULTS);
    syncControls();
    setColorMode("zone");
    render();
    toast("Reset to defaults");
  }

  function wire() {
    $("btnReset").addEventListener("click", resetAll);
    $("btnLoad").addEventListener("click", () => $("file").click());
    $("file").addEventListener("change", (e) => { const f = e.target.files[0]; if (f) readFile(f); e.target.value = ""; });
    $("btnPresent").addEventListener("click", () => setPresenting(!state.presenting));
    $("btnControls").addEventListener("click", () => setControlsVisible(document.body.classList.contains("hide-controls")));
    $("storyPrev").addEventListener("click", () => goStep(state.step - 1));
    $("storyNext").addEventListener("click", () => (state.step === 4 ? setPresenting(false) : goStep(state.step + 1)));
    $("storyExit").addEventListener("click", () => setPresenting(false));
    document.querySelectorAll("#story .steps button").forEach((b) => b.addEventListener("click", () => goStep(+b.dataset.step)));
    $("modeZone").addEventListener("click", () => setColorMode("zone"));
    $("modeLf").addEventListener("click", () => setColorMode("lf"));
    $("deskDate").addEventListener("change", (e) => { state.deskStart = e.target.value; renderAgency(); });
    const tabs = ["flights", "money", "agency"];
    tabs.forEach((t, i) => {
      $("tab-" + t).addEventListener("click", () => setTab(t));
      $("tab-" + t).addEventListener("keydown", (e) => {
        if (e.key === "ArrowRight" || e.key === "ArrowLeft") {
          e.preventDefault(); e.stopPropagation();
          const n = tabs[(i + (e.key === "ArrowRight" ? 1 : tabs.length - 1)) % tabs.length];
          setTab(n); $("tab-" + n).focus();
        }
      });
    });
    document.addEventListener("keydown", (e) => {
      const tag = (e.target.tagName || "").toLowerCase();
      if (["input", "select", "textarea"].includes(tag) || e.metaKey || e.ctrlKey || e.altKey) return;
      if (state.presenting && (e.key === "ArrowRight" || e.key === "PageDown" || (e.key === " " && tag !== "button"))) { e.preventDefault(); if (state.step < 4) goStep(state.step + 1); }
      else if (state.presenting && (e.key === "ArrowLeft" || e.key === "PageUp")) { e.preventDefault(); goStep(state.step - 1); }
      else if (e.key === "Escape" && state.presenting) setPresenting(false);
      else if (e.key === "p" || e.key === "P") setPresenting(!state.presenting);
      else if (e.key === "c" || e.key === "C") setControlsVisible(document.body.classList.contains("hide-controls"));
      else if (e.key === "r" || e.key === "R") resetAll();
      else if (!state.presenting && ["1", "2", "3"].includes(e.key)) setTab(tabs[+e.key - 1]);
    });
    let dragDepth = 0;
    window.addEventListener("dragenter", (e) => { if ([...(e.dataTransfer?.types || [])].includes("Files")) { dragDepth++; document.body.classList.add("dragging"); } });
    window.addEventListener("dragleave", () => { dragDepth = Math.max(0, dragDepth - 1); if (!dragDepth) document.body.classList.remove("dragging"); });
    window.addEventListener("dragover", (e) => e.preventDefault());
    window.addEventListener("drop", (e) => {
      e.preventDefault(); dragDepth = 0; document.body.classList.remove("dragging");
      const f = e.dataTransfer?.files?.[0];
      if (f) readFile(f);
    });
    window.addEventListener("scroll", hideTip, { passive: true });
  }

  /* ---------------- Boot ---------------- */
  function boot() {
    buildControls();
    syncControls();
    buildPlane();
    bindHeatmap();
    wire();
    try {
      const data = JSON.parse($("dataset").textContent);
      loadDataset(data, data.source || "embedded data", true);
    } catch (e) {
      console.error(e);
      toast("Embedded data could not be read. Load a file instead.", true);
    }
  }
  window.App = { state, loadDataset, render, goStep, setPresenting, parseCSV, parseXLSX };
  boot();
})();
