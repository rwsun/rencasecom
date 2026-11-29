// Run: node demo/test_engine.mjs  — checks the engine embedded in index.html against the case targets.
import { readFileSync } from "node:fs";
import vm from "node:vm";
import assert from "node:assert/strict";
const html = readFileSync(new URL("../index.html", import.meta.url), "utf8");
const engine = html.match(/<script id="engine">\n([\s\S]*?)\n<\/script>/)[1];
const data = JSON.parse(html.match(/<script id="dataset" type="application\/json">([\s\S]*?)<\/script>/)[1]);
const ctx = {}; vm.createContext(ctx); vm.runInContext(engine, ctx);
const E = ctx.Engine;
const { rows } = E.normaliseRows(data);
const fds = E.buildFlightDays(rows);
const chk = E.dataCheck(fds);
assert.equal(chk.flightDays, 62);
assert.deepEqual({ ...chk.zones }, { GREEN: 38, AMBER: 11, RED: 13 });
assert.ok(Math.abs(chk.flat - 14952) < 1, "flat 3% = $14,952");
assert.ok(Math.abs(chk.tiered - 17312) < 5, "tiered ≈ $17,312");
// boundaries: exactly 70% = AMBER, exactly 80% = RED
const p = E.clone(E.DEFAULTS);
assert.equal(E.zoneOf(175 / 250, p), "AMBER"); assert.equal(E.zoneOf(174 / 250, p), "GREEN");
assert.equal(E.zoneOf(200 / 250, p), "RED"); assert.equal(E.zoneOf(199 / 250, p), "AMBER");
// zero commissionable tickets / zero rates / zero uplift never produce NaN
const zero = E.analyse(fds.map((f) => ({ ...f, comm: 0, commRev: 0 })), { ...p, rates: { GREEN: 0, AMBER: 0, RED: 0 }, uplift: { GREEN: 0, AMBER: 0, RED: 0 } });
assert.ok(Object.values(zero.totals).every(Number.isFinite), "no NaN with zeros");
// net impact formula reconciles
const r = E.analyse(fds, p), t = r.totals;
assert.ok(Math.abs(t.net - (t.incRev - t.incComm - t.incVar - t.delta)) < 1e-6);
assert.ok(Math.abs(r.byZone.GREEN.tiered + r.byZone.AMBER.tiered + r.byZone.RED.tiered - t.tiered) < 1e-6, "zones sum to total");
console.log("OK", { flat: chk.flat.toFixed(2), tiered: chk.tiered.toFixed(2), zones: { ...chk.zones }, net: t.net.toFixed(0) });
