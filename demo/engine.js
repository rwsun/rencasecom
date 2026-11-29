/* ==========================================================================
   Commission engine: pure functions, no DOM. Inlined into demo/index.html by
   demo/build.py and also loadable in Node (module.exports) for tests.
   Mirrors the Python package commission_engine (same formulas and defaults).
   ========================================================================== */
(function (root) {
  "use strict";

  const ZONES = ["GREEN", "AMBER", "RED"];

  const DEFAULTS = Object.freeze({
    capacity: 250,
    flatRate: 0.03,
    amberMin: 0.70,             // LF >= amberMin -> AMBER (inclusive)
    redMin: 0.80,               // LF >= redMin   -> RED   (inclusive)
    rates: { GREEN: 0.05, AMBER: 0.025, RED: 0.01 },
    uplift: { GREEN: 0.20, AMBER: 0.05, RED: 0.0 },
    varCost: 60,
    cannib: 0,
    upliftLevels: [0, 0.05, 0.10, 0.20, 0.30],
    cannibLevels: [0, 0.25, 0.50],
    agencyRevenue: 100000,
    archetypes: {
      "Green-focused": { GREEN: 0.80, AMBER: 0.15, RED: 0.05 },
      "Mixed": "actual",
      "Red-focused": { GREEN: 0.05, AMBER: 0.15, RED: 0.80 },
    },
    cliffWindow: 0.05,
    bunchingWindow: 0.02,
    pilot: { alpha: 0.05, power: 0.80, mdes: [0.10, 0.20, 0.30], headlineMde: 0.20, minWeeks: 6 },
  });

  const clone = (o) => JSON.parse(JSON.stringify(o));
  const r9 = (x) => Math.round(x * 1e9) / 1e9;
  const num = (v) => (typeof v === "number" ? v : parseFloat(String(v).replace(/[$,\s]/g, "")));
  const safeDiv = (a, b, fallback = 0) => (b && isFinite(a / b) ? a / b : fallback);
  const sum = (arr, f) => arr.reduce((s, x) => s + (f ? f(x) : x), 0);

  /* ---------------- Data normalisation ---------------- */

  const ALIASES = {
    flightnumber: "flight", flight: "flight", flightno: "flight",
    traveldate: "date", date: "date", departuredate: "date",
    bookingclass: "cls", class: "cls", cls: "cls", rbd: "cls",
    saletype: "sale", sale: "sale", comm: "sale",
    revenue: "revenue", tickets: "tickets", numtickets: "tickets",
  };
  const normKey = (k) => String(k).toLowerCase().replace(/[^a-z0-9]/g, "");

  function normSale(v) {
    if (v === 1 || v === true) return "COMM";
    if (v === 0 || v === false) return "NON";
    const s = String(v ?? "").toUpperCase().replace(/[\s_-]/g, "");
    if (s.startsWith("NON") && s.includes("COMMISSIONABLE")) return "NON";
    if (s.includes("COMMISSIONABLE")) return "COMM";
    return null;
  }

  function normDate(v) {
    if (v == null || v === "") return null;
    if (typeof v === "number" && isFinite(v)) {             // Excel serial date
      const d = new Date(Math.round((v - 25569) * 86400000));
      return isNaN(d) ? null : d.toISOString().slice(0, 10);
    }
    if (v instanceof Date) return isNaN(v) ? null : v.toISOString().slice(0, 10);
    const s = String(v).trim();
    let m = s.match(/^(\d{4})-(\d{1,2})-(\d{1,2})/);
    if (m) return `${m[1]}-${m[2].padStart(2, "0")}-${m[3].padStart(2, "0")}`;
    m = s.match(/^(\d{1,2})\/(\d{1,2})\/(\d{4})/);          // M/D/YYYY
    if (m) return `${m[3]}-${m[1].padStart(2, "0")}-${m[2].padStart(2, "0")}`;
    if (/^\d+(\.\d+)?$/.test(s)) return normDate(parseFloat(s));
    const d = new Date(s);
    return isNaN(d) ? null : new Date(Date.UTC(d.getFullYear(), d.getMonth(), d.getDate())).toISOString().slice(0, 10);
  }

  /**
   * Normalise raw rows into {flight, date, cls, sale: "COMM"|"NON", revenue, tickets}.
   * Accepts: {columns:[...], rows:[[...]]}, an array of arrays with a header row,
   * or an array of objects with keys like "Flight Number", "$ Revenue", "# Tickets".
   * Drops blank/invalid rows, drops exact duplicates, sums key duplicates.
   * @returns {{rows: object[], issues: {code:string, message:string, count:number}[]}}
   */
  function normaliseRows(input) {
    let records = [];
    if (input && Array.isArray(input.rows) && Array.isArray(input.columns)) {
      records = input.rows.map((r) => Object.fromEntries(input.columns.map((c, i) => [c, r[i]])));
    } else if (Array.isArray(input) && input.length && Array.isArray(input[0])) {
      const [head, ...rest] = input;
      records = rest.map((r) => Object.fromEntries(head.map((c, i) => [c, r[i]])));
    } else if (Array.isArray(input)) {
      records = input;
    } else {
      throw new Error("Unrecognised data format: expected rows of flight, date, class, sale type, revenue, tickets.");
    }
    const issues = [];
    const bump = (code, message) => {
      const it = issues.find((i) => i.code === code);
      if (it) it.count++; else issues.push({ code, message, count: 1 });
    };
    const out = [];
    let mappedOnce = null;
    for (const rec of records) {
      if (!rec || typeof rec !== "object") continue;
      const m = {};
      for (const [k, v] of Object.entries(rec)) {
        const canon = ALIASES[normKey(k)];
        if (canon && !(canon in m)) m[canon] = v;
      }
      if (!mappedOnce) mappedOnce = m;
      const vals = Object.values(m);
      if (!vals.length || vals.every((v) => v == null || v === "")) continue; // blank row
      const flight = m.flight == null || m.flight === "" ? null : String(m.flight).trim().replace(/\.0+$/, "");
      const date = normDate(m.date);
      const cls = m.cls == null || m.cls === "" ? null : String(m.cls).trim().toUpperCase();
      const sale = normSale(m.sale);
      const revenue = num(m.revenue);
      const tickets = num(m.tickets);
      if (!flight || !date || !cls) { bump("missing_key", "Rows missing flight, date or class (dropped)"); continue; }
      if (!sale) { bump("bad_sale_type", "Unrecognised sale type (dropped)"); continue; }
      if (!isFinite(revenue) || !isFinite(tickets)) { bump("bad_number", "Missing/non-numeric revenue or tickets (dropped)"); continue; }
      if (revenue < 0 || tickets < 0) bump("negative", "Negative revenue or tickets (kept)");
      out.push({ flight, date, cls, sale, revenue, tickets });
    }
    if (!out.length) {
      const need = ["flight", "date", "cls", "sale", "revenue", "tickets"].filter((k) => !(mappedOnce && k in mappedOnce));
      throw new Error(need.length ? `Missing columns: ${need.join(", ")}` : "No valid rows found.");
    }
    const seen = new Set();
    const byKey = new Map();
    for (const r of out) {
      const exact = `${r.flight}|${r.date}|${r.cls}|${r.sale}|${r.revenue}|${r.tickets}`;
      if (seen.has(exact)) { bump("exact_duplicate", "Exact duplicate rows (dropped)"); continue; }
      seen.add(exact);
      const key = `${r.flight}|${r.date}|${r.cls}|${r.sale}`;
      const prev = byKey.get(key);
      if (prev) { prev.revenue += r.revenue; prev.tickets += r.tickets; bump("key_duplicate", "Rows with the same flight/date/class/sale type (summed)"); }
      else byKey.set(key, { ...r });
    }
    return { rows: [...byKey.values()], issues };
  }

  /* ---------------- Flight-days & zones ---------------- */

  /** Aggregate rows to flight-days. LF uses ALL tickets (both sale types). */
  function buildFlightDays(rows, capacity = DEFAULTS.capacity) {
    const map = new Map();
    for (const r of rows) {
      const key = `${r.flight}|${r.date}`;
      let fd = map.get(key);
      if (!fd) {
        fd = { key, flight: r.flight, date: r.date, total: 0, revenue: 0, comm: 0, commRev: 0, nonComm: 0, nonCommRev: 0 };
        map.set(key, fd);
      }
      fd.total += r.tickets; fd.revenue += r.revenue;
      if (r.sale === "COMM") { fd.comm += r.tickets; fd.commRev += r.revenue; }
      else { fd.nonComm += r.tickets; fd.nonCommRev += r.revenue; }
    }
    const fds = [...map.values()];
    for (const fd of fds) {
      fd.lf = safeDiv(fd.total, capacity, 0);
      fd.avail = Math.max(0, capacity - fd.total);
      fd.dow = new Date(fd.date + "T00:00:00Z").getUTCDay();
    }
    fds.sort((a, b) => (a.flight === b.flight ? a.date.localeCompare(b.date) : a.flight.localeCompare(b.flight, undefined, { numeric: true })));
    return fds;
  }

  /** Zone for a load factor. Lower bounds inclusive: exactly 70% = AMBER, exactly 80% = RED. */
  function zoneOf(lf, p) {
    const x = r9(lf);
    if (x >= r9(p.redMin)) return "RED";
    if (x >= r9(p.amberMin)) return "AMBER";
    return "GREEN";
  }

  /* ---------------- Core analysis ---------------- */

  function zoneFares(fds) {
    const overall = safeDiv(sum(fds, (f) => f.commRev), sum(fds, (f) => f.comm), 0);
    const out = {};
    for (const z of ZONES) {
      const zf = fds.filter((f) => f.zone === z);
      out[z] = safeDiv(sum(zf, (f) => f.commRev), sum(zf, (f) => f.comm), overall);
    }
    return out;
  }

  /**
   * Full analysis for one parameter set.
   * Net impact = incremental revenue - commission on incremental tickets
   *            - variable cost x incremental tickets - change in commission on existing bookings.
   * Incremental tickets = commissionable tickets x uplift(zone), capped at seats left.
   * A cannibalisation share c of them is displaced from other flights: tiered commission
   * is still paid on them but they add no revenue or variable cost.
   */
  function analyse(fdsIn, pIn, opts = {}) {
    const p = pIn;
    const c = Math.min(1, Math.max(0, p.cannib || 0));
    const uplift = opts.uplift || p.uplift;
    const fds = fdsIn.map((f) => {
      const zone = zoneOf(f.lf, p);
      const rate = p.rates[zone] || 0;
      const flat = f.commRev * p.flatRate;
      const tiered = f.commRev * rate;
      return { ...f, zone, rate, flat, tiered, delta: tiered - flat };
    });
    const fares = zoneFares(fds);
    for (const f of fds) {
      const inc = Math.min(Math.max(0, f.comm) * Math.max(0, uplift[f.zone] || 0), f.avail);
      f.inc = inc;
      f.fare = fares[f.zone];
      f.trueInc = inc * (1 - c);
      f.incRev = f.trueInc * f.fare;
      f.incComm = inc * f.fare * f.rate;
      f.incVar = f.trueInc * p.varCost;
      f.net = f.incRev - f.incComm - f.incVar - f.delta;
    }
    const keys = ["comm", "commRev", "total", "flat", "tiered", "delta", "inc", "trueInc", "incRev", "incComm", "incVar", "net"];
    const agg = (list) => {
      const o = { n: list.length };
      for (const k of keys) o[k] = sum(list, (f) => f[k]);
      return o;
    };
    const byZone = {};
    for (const z of ZONES) {
      const zl = fds.filter((f) => f.zone === z);
      const a = agg(zl);
      a.rate = p.rates[z] || 0;
      a.fare = fares[z];
      a.commPerTicket = a.rate * a.fare;
      a.nmr = (1 - c) * (a.fare - p.varCost);
      a.pass = a.commPerTicket < a.nmr;
      byZone[z] = a;
    }
    const totals = agg(fds);
    totals.totalNew = totals.tiered + totals.incComm;

    // Weights for per-ticket maths: mix of incremental tickets, else all in GREEN.
    let w = Object.fromEntries(ZONES.map((z) => [z, safeDiv(byZone[z].inc, totals.inc, 0)]));
    let weightsBasis = "uplift mix";
    if (!(totals.inc > 0)) { w = { GREEN: 1, AMBER: 0, RED: 0 }; weightsBasis = "all in GREEN (no uplift set)"; }
    const fbar = sum(ZONES, (z) => w[z] * fares[z]);
    const k = sum(ZONES, (z) => w[z] * (p.rates[z] || 0) * fares[z]);      // commission per new ticket
    const m = sum(ZONES, (z) => w[z] * ((1 - c) * (fares[z] - p.varCost) - (p.rates[z] || 0) * fares[z]));
    const nmr = (1 - c) * (fbar - p.varCost);
    const costTest = {
      commPerTicket: k, nmr, pass: k < nmr, basis: weightsBasis,
      fullyLoaded: totals.inc > 0 ? (totals.incComm + totals.delta) / totals.inc : null,
    };
    costTest.fullyLoadedPass = costTest.fullyLoaded == null ? null : costTest.fullyLoaded < nmr;

    const D = totals.delta;
    const need = (numr, den) => (numr <= 0 ? 0 : den > 0 ? numr / den : null);
    const nA = need(D, m);
    const nCover = need(D, (1 - c) * fbar - k);
    const nFlat = need(totals.tiered - p.flatRate * totals.commRev, p.flatRate * (1 - c) * fbar - k);
    const breakEven = {
      margin: m, weights: w, basis: weightsBasis, extraCommission: D,
      netZero: { tickets: nA, reason: nA == null ? "Each new ticket loses money after commission and variable cost." : "" },
      coverExtra: { tickets: nCover, reason: nCover == null ? "Commission exceeds the net fare on each new ticket." : "" },
      flatRate: {
        tickets: nFlat,
        reason: nFlat == null
          ? `New tickets carry ${(safeDiv(k, fbar) * 100).toFixed(1)}% average commission, above the flat ${(p.flatRate * 100).toFixed(1)}%, so extra volume can't bring total commission back to the 3% level.`
          : "",
      },
      seatsAvailable: sum(fds.filter((f) => w[f.zone] > 0), (f) => f.avail),
    };
    return { params: p, fds, byZone, totals, fares, costTest, breakEven };
  }

  /* ---------------- Sensitivity ---------------- */

  /** Uplift profile for a sensitivity level: level = GREEN uplift, other zones keep their ratio to GREEN. */
  function upliftProfile(level, p) {
    const g = p.uplift.GREEN;
    if (!(g > 0)) return { GREEN: level, AMBER: level, RED: level };
    return Object.fromEntries(ZONES.map((z) => [z, (level * (p.uplift[z] || 0)) / g]));
  }

  function sensitivity(fds, p) {
    const levels = p.upliftLevels || DEFAULTS.upliftLevels;
    const cl = p.cannibLevels || DEFAULTS.cannibLevels;
    const grid = levels.map((u) => cl.map((c) => analyse(fds, { ...p, cannib: c }, { uplift: upliftProfile(u, p) }).totals.net));
    // Break-even GREEN uplift per cannibalisation level (bisection on [0, 100%]).
    const breakEvenUplift = cl.map((c) => {
      const f = (u) => analyse(fds, { ...p, cannib: c }, { uplift: upliftProfile(u, p) }).totals.net;
      if (f(0) >= 0) return 0;
      if (f(1) < 0) return null;
      let lo = 0, hi = 1;
      for (let i = 0; i < 30; i++) { const mid = (lo + hi) / 2; if (f(mid) >= 0) hi = mid; else lo = mid; }
      return hi;
    });
    return { levels, cannibLevels: cl, grid, breakEvenUplift };
  }

  /* ---------------- Agency perspective ---------------- */

  function archetypes(res, p) {
    const rev = p.agencyRevenue || DEFAULTS.agencyRevenue;
    const totalRev = res.totals.commRev;
    const actual = Object.fromEntries(ZONES.map((z) => [z, safeDiv(res.byZone[z].commRev, totalRev, 1 / 3)]));
    return Object.entries(p.archetypes || DEFAULTS.archetypes).map(([name, mixIn]) => {
      const mix = mixIn === "actual" ? actual : mixIn;
      const flat = rev * p.flatRate;
      const tiered = rev * sum(ZONES, (z) => (mix[z] || 0) * (p.rates[z] || 0));
      const change = tiered - flat;
      return { name, mix, flat, tiered, change, changePct: safeDiv(change, flat, 0), outcome: change > 0.5 ? "winner" : change < -0.5 ? "loser" : "neutral" };
    });
  }

  function cliffs(res, p) {
    const fds = res.fds;
    const avgAll = safeDiv(sum(fds, (f) => f.commRev), fds.length, 0);
    const bounds = [
      { at: p.amberMin, from: "GREEN", to: "AMBER" },
      { at: p.redMin, from: "AMBER", to: "RED" },
    ];
    return bounds.map((b) => {
      const w = p.cliffWindow ?? DEFAULTS.cliffWindow;
      const bw = p.bunchingWindow ?? DEFAULTS.bunchingWindow;
      const near = fds.filter((f) => r9(f.lf) >= r9(b.at - w) && r9(f.lf) < r9(b.at + w));
      const avgRev = near.length ? safeDiv(sum(near, (f) => f.commRev), near.length, 0) : avgAll;
      const drop = (p.rates[b.from] || 0) - (p.rates[b.to] || 0);
      const below = fds.filter((f) => r9(f.lf) >= r9(b.at - bw) && r9(f.lf) < r9(b.at)).length;
      const above = fds.filter((f) => r9(f.lf) >= r9(b.at) && r9(f.lf) < r9(b.at + bw)).length;
      return {
        ...b, seat: Math.ceil(r9(b.at * p.capacity)), rateFrom: p.rates[b.from] || 0, rateTo: p.rates[b.to] || 0,
        drop, avgRev, lost: avgRev * drop, near: near.length, justBelow: below, justAbove: above,
        bunching: below >= 3 && below > 1.5 * Math.max(above, 0.0001),
      };
    });
  }

  /* ---------------- Pilot ---------------- */

  function invNorm(pr) { // Acklam's approximation of the inverse standard normal CDF
    const a = [-39.69683028665376, 220.9460984245205, -275.9285104469687, 138.357751867269, -30.66479806614716, 2.506628277459239];
    const b = [-54.47609879822406, 161.5858368580409, -155.6989798598866, 66.80131188771972, -13.28068155288572];
    const c = [-0.007784894002430293, -0.3223964580411365, -2.400758277161838, -2.549732539343734, 4.374664141464968, 2.938163982698783];
    const d = [0.007784695709041462, 0.3224671290700398, 2.445134137142996, 3.754408661907416];
    const pl = 0.02425;
    let q, r;
    if (pr < pl) { q = Math.sqrt(-2 * Math.log(pr)); return (((((c[0] * q + c[1]) * q + c[2]) * q + c[3]) * q + c[4]) * q + c[5]) / ((((d[0] * q + d[1]) * q + d[2]) * q + d[3]) * q + 1); }
    if (pr > 1 - pl) { q = Math.sqrt(-2 * Math.log(1 - pr)); return -(((((c[0] * q + c[1]) * q + c[2]) * q + c[3]) * q + c[4]) * q + c[5]) / ((((d[0] * q + d[1]) * q + d[2]) * q + d[3]) * q + 1); }
    q = pr - 0.5; r = q * q;
    return (((((a[0] * r + a[1]) * r + a[2]) * r + a[3]) * r + a[4]) * r + a[5]) * q / (((((b[0] * r + b[1]) * r + b[2]) * r + b[3]) * r + b[4]) * r + 1);
  }

  /**
   * Pilot design: flights ranked by average LF and assigned A-B-B-A (balanced on LF);
   * KPIs per group with pilot costed under tiers and control under flat 3%;
   * flight-days per group to detect a relative lift in commissionable tickets.
   */
  function pilot(res, p) {
    const cfg = p.pilot || DEFAULTS.pilot;
    const fds = res.fds;
    const flights = [...new Set(fds.map((f) => f.flight))].map((fl) => {
      const l = fds.filter((f) => f.flight === fl);
      return { flight: fl, avgLf: safeDiv(sum(l, (f) => f.lf), l.length, 0), n: l.length };
    }).sort((a, b) => a.avgLf - b.avgLf);
    flights.forEach((f, i) => { f.group = [0, 3].includes(i % 4) ? "pilot" : "control"; });
    if (flights.length === 1) flights[0].group = "pilot";
    const kpi = (g) => {
      const set = new Set(flights.filter((f) => f.group === g).map((f) => f.flight));
      const l = fds.filter((f) => set.has(f.flight));
      const commission = sum(l, (f) => (g === "pilot" ? f.tiered : f.flat));
      return {
        flights: [...set], flightDays: l.length,
        commTicketsPerDay: safeDiv(sum(l, (f) => f.comm), l.length, 0),
        avgLf: safeDiv(sum(l, (f) => f.lf), l.length, 0),
        commission, netRevenue: sum(l, (f) => f.revenue) - commission,
      };
    };
    const groups = { pilot: kpi("pilot"), control: kpi("control") };
    const xs = fds.map((f) => f.comm);
    const mu = safeDiv(sum(xs), xs.length, 0);
    const sd = xs.length > 1 ? Math.sqrt(sum(xs, (x) => (x - mu) ** 2) / (xs.length - 1)) : 0;
    const z = invNorm(1 - cfg.alpha / 2) + invNorm(cfg.power);
    const dates = fds.map((f) => f.date).sort();
    const spanDays = dates.length ? (Date.parse(dates[dates.length - 1]) - Date.parse(dates[0])) / 86400000 + 1 : 0;
    const smaller = Math.min(groups.pilot.flightDays, groups.control.flightDays) || groups.pilot.flightDays;
    const perWeek = spanDays ? smaller / (spanDays / 7) : 0;
    const sizes = cfg.mdes.map((mde) => {
      const delta = mde * mu;
      const n = delta > 0 ? Math.ceil((2 * z * z * sd * sd) / (delta * delta)) : null;
      const weeks = n && perWeek ? n / perWeek : null;
      return { mde, flightDaysPerGroup: n, weeks };
    });
    const head = sizes.find((s) => s.mde === cfg.headlineMde) || sizes[0];
    const suggestedWeeks = head && head.weeks ? Math.max(cfg.minWeeks, Math.ceil(head.weeks)) : null;
    return { flights, groups, mean: mu, sd, perWeek, sizes, headline: head, suggestedWeeks, cfg };
  }

  /* ---------------- Validation helper ---------------- */

  /** Totals at default rules, for the on-screen data check. */
  function dataCheck(fds) {
    const r = analyse(fds, clone(DEFAULTS));
    return {
      flightDays: fds.length,
      zones: Object.fromEntries(ZONES.map((z) => [z, r.byZone[z].n])),
      flat: r.totals.flat,
      tiered: r.totals.tiered,
    };
  }

  const Engine = { ZONES, DEFAULTS, clone, normaliseRows, normDate, buildFlightDays, zoneOf, zoneFares, analyse, upliftProfile, sensitivity, archetypes, cliffs, pilot, dataCheck, invNorm };
  root.Engine = Engine;
  if (typeof module !== "undefined" && module.exports) module.exports = Engine;
})(typeof window !== "undefined" ? window : globalThis);
