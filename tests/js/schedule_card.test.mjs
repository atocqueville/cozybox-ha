// Lancer : node tests/js/schedule_card.test.mjs
import assert from "node:assert/strict";
import { copyFileSync } from "node:fs";
import { tmpdir } from "node:os";

globalThis.window = globalThis;
globalThis.HTMLElement = class {};
globalThis.customElements = { get: () => true, define() {} };
const tmp = `${tmpdir()}/cozybox-schedule-card.mjs`;
copyFileSync(new URL("../../custom_components/cozybox/frontend/cozybox-schedule-card.js", import.meta.url), tmp);
const { slotsToCells, cellsToSlots, dayProblem } = await import(tmp);

// --- niveaux, 15 min, couverture totale, 8 changements, 1 h minimum
const NEO = {
  levels: [{ key: "presence_day" }, { key: "absence" }, { key: "presence_night" }],
  max_per_day: 8, step_minutes: 15, min_gap_minutes: 60,
};
const day = [
  { start: "00:00", end: "07:30", level: "presence_night" },
  { start: "07:30", end: "22:30", level: "presence_day" },
  { start: "22:30", end: "24:00", level: "presence_night" },
];
const neo = slotsToCells({ monday: day }, NEO).monday;
assert.equal(neo.length, 96);
assert.deepEqual(cellsToSlots(neo, NEO), day);
assert.equal(dayProblem(neo, NEO), null);
const hole = neo.slice();
hole[10] = null;
assert.match(dayProblem(hole, NEO), /couvrir/);
const short = neo.slice();
short.fill("absence", 40, 42); // 30 min au milieu d'une plage : deux changements de plus, plage trop courte
assert.match(dayProblem(short, NEO), /entre deux changements/);
console.log("ok");
