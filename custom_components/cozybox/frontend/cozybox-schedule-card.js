/* Carte Lovelace « cozybox-schedule-card » : programme hebdomadaire d'un radiateur.
 *
 * La carte s'adapte à ce que sait faire le radiateur (attribut `program_spec` de son entité climate) : la
 * journée est entièrement couverte par des plages de présence jour / absence / présence nuit, au quart
 * d'heure, 8 changements par jour au maximum, 1 h au moins entre deux changements. Un pinceau par niveau.
 * Les plages sont peintes sur une grille 7 jours puis envoyées d'un coup avec le service cozybox.set_schedule
 * (seuls les jours modifiés sont envoyés).
 *
 * Configuration :
 *   type: custom:cozybox-schedule-card
 *   (rien d'autre : tous les radiateurs Cozybox sont trouvés, un onglet par pièce)
 *   entity: climate.chambre            # facultatif : un seul radiateur
 *   entities: [climate.a, climate.b]   # facultatif : liste explicite
 *   name: Grande chambre               # facultatif (un seul radiateur)
 * Le nom d'un onglet est la zone (pièce) du radiateur dans Home Assistant, sinon son nom.
 */

const DAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"];
const DAY_LABELS = ["Lun", "Mar", "Mer", "Jeu", "Ven", "Sam", "Dim"];
const DAY_MINUTES = 1440;

const OPTION_TAGS = [
  ["occupancy_reaction", "Réaction à la présence", "Le radiateur peut afficher une consigne plus haute que celle de la plage quand il détecte une présence."],
  ["open_window_detection", "Fenêtre ouverte", "Le radiateur se met en veille quand il détecte une fenêtre ouverte."],
  ["schedule_learning", "Planning adaptatif", "Le radiateur adapte son programme à vos habitudes."],
  ["heating_anticipation", "Anticipation de chauffe", "Le radiateur démarre plus tôt pour atteindre la consigne à l'heure de la plage."],
];

/** Tous les réglages du radiateur, en pastilles ; bordure bleue = actif. */
const optionTags = (a) => OPTION_TAGS.filter(([key]) => a.options && key in a.options)
  .map(([key, label, tip]) => `<span class="chip tag ${a.options[key] ? "on" : ""}" title="${tip}">${label}</span>`).join("");

const COLORS = {
  presence_day: "var(--accent-color, #ff9800)",
  absence: "#2e9e6b",
  presence_night: "#4f9bd9",
};
const colorOf = (key) => COLORS[key] || "var(--primary-color)";

const pad = (n) => String(n).padStart(2, "0");
const rowsOf = (spec) => DAY_MINUTES / spec.step_minutes;
const timeOf = (cell, spec) => {
  const minutes = cell * spec.step_minutes;
  return minutes >= DAY_MINUTES ? "24:00" : `${pad(Math.floor(minutes / 60))}:${pad(minutes % 60)}`;
};
const cellOf = (hhmm, spec) => {
  const [h, m] = hhmm.split(":").map(Number);
  return Math.round((h * 60 + m) / spec.step_minutes);
};

/** {day: [{start, end, level}]} -> {day: (niveau|null)[]}. */
export function slotsToCells(schedule, spec) {
  const n = rowsOf(spec);
  const out = {};
  for (const day of DAYS) {
    const cells = new Array(n).fill(null);
    for (const s of (schedule && schedule[day]) || []) {
      for (let c = cellOf(s.start, spec); c < cellOf(s.end, spec) && c < n; c++) cells[c] = s.level;
    }
    out[day] = cells;
  }
  return out;
}

/** (niveau|null)[] -> [{start, end, level}] (cases consécutives de même niveau fusionnées). */
export function cellsToSlots(cells, spec) {
  const n = rowsOf(spec);
  const slots = [];
  let start = null;
  for (let c = 0; c <= n; c++) {
    const level = c < n ? cells[c] : null;
    if (start !== null && level !== cells[start]) {
      slots.push({ start: timeOf(start, spec), end: timeOf(c, spec), level: cells[start] });
      start = null;
    }
    if (start === null && level) start = c;
  }
  return slots;
}

/** Erreur de validation d'un jour (miroir de WeekSchedule.validate côté Python), ou null. */
export function dayProblem(cells, spec) {
  const slots = cellsToSlots(cells, spec);
  if (cells.some((c) => !c)) return "journée à couvrir en entier";
  if (slots.length > spec.max_per_day) return `${spec.max_per_day} changements au maximum`;
  if (spec.min_gap_minutes) {
    for (const s of slots.slice(1, -1)) {
      const len = cellOf(s.end, spec) * spec.step_minutes - cellOf(s.start, spec) * spec.step_minutes;
      if (len < spec.min_gap_minutes) return `${spec.min_gap_minutes / 60} h au moins entre deux changements`;
    }
  }
  return null;
}

const STYLE = `
  :host { display: block; }
  ha-card { padding: 12px 20px 12px; }
  .tabs { display: flex; gap: 0; margin-bottom: 8px; flex-wrap: wrap; border-bottom: 1px solid var(--divider-color); align-self: flex-end; }
  .tab { border: 0; border-bottom: 3px solid transparent; margin-bottom: -1px; padding: 8px 18px; cursor: pointer;
         background: none; color: var(--secondary-text-color); font: inherit; font-weight: 500; }
  .tab:hover { color: var(--primary-text-color); }
  .tab.on { color: var(--primary-text-color); border-bottom-color: #2e9e6b; }
  .head { display: flex; justify-content: space-between; align-items: baseline; flex-wrap: wrap; gap: 8px; }
  .title { font-size: 1.2em; font-weight: 500; }
  .temps { display: flex; align-items: center; gap: 18px; flex-wrap: wrap; margin: 6px 0 2px; }
  .stepper { display: inline-flex; align-items: center; gap: 8px; }
  .stepper .lbl { color: var(--secondary-text-color); }
  .stepper b { min-width: 4.5em; text-align: center; font-size: 1.15em; }
  .round { width: 32px; height: 32px; border-radius: 50%; border: 1px solid var(--divider-color); background: none;
           color: var(--primary-text-color); font-size: 1.2em; cursor: pointer; }
  .round[disabled] { opacity: .3; cursor: default; }
  .meta { color: var(--secondary-text-color); font-size: .9em; }
  .chip { display: inline-block; padding: 2px 10px; border-radius: 12px; font-size: .8em; margin-left: 6px;
          background: var(--secondary-background-color); color: var(--primary-text-color); }
  .chip.warn { background: var(--warning-color, #f59e0b); color: #000; }
  .chip.tag { background: transparent; border: 1.5px solid var(--divider-color); color: var(--secondary-text-color); margin: 2px 6px 2px 0; }
  .chip.tag.on { border-color: var(--info-color, #2196f3); color: var(--primary-text-color); }
  .banner { margin: 8px 0; padding: 8px 12px; border-radius: 8px; background: var(--info-color, #2196f3); color: #fff; }
  .brushes { display: flex; flex-wrap: wrap; gap: 6px 8px; margin: 10px 0 6px; align-items: center; }
  .brush { display: inline-flex; align-items: center; gap: 6px; border: 2px solid var(--divider-color); border-radius: 16px;
           padding: 4px 12px; cursor: pointer; background: none; color: var(--primary-text-color); font: inherit; font-size: .9em; }
  .brush.on { border-color: var(--primary-text-color); font-weight: 500; }
  .sw { display: inline-block; width: 12px; height: 12px; border-radius: 3px; border: 1px solid var(--divider-color); }
  .hint { font-size: .85em; color: var(--secondary-text-color); }
  .grid { display: grid; grid-template-columns: 34px repeat(7, 1fr); column-gap: 3px; user-select: none; }
  .col { touch-action: none; display: grid; grid-template-rows: repeat(var(--rows, 48), 1fr); height: var(--gridh, 624px); row-gap: 0; }
  .colhead { text-align: center; font-size: .85em; font-weight: 500; padding-bottom: 4px; }
  .colhead.bad { color: var(--error-color, #db4437); }
  .colhead small { display: block; font-weight: 400; color: var(--secondary-text-color); }
  .cell { background: var(--secondary-background-color); cursor: pointer; position: relative; }
  /* Trait blanc à chaque heure, sur toute la ligne (il traverse aussi l'espace entre deux jours). */
  .cell.h::after { content: ""; position: absolute; top: 0; left: 0; width: calc(100% + 3px); height: 1px;
                   background: rgba(255, 255, 255, .7); pointer-events: none; }
  .grid > div:last-child .cell.h::after { width: 100%; }
  .cell.on { background: var(--lv); }
  .cell.first { border-radius: 4px 4px 0 0; }
  .cell.last { border-radius: 0 0 4px 4px; }
  .hours { display: grid; grid-template-rows: repeat(var(--rows, 48), 1fr); height: var(--gridh, 624px); font-size: .7em; color: var(--secondary-text-color); }
  .hours span { transform: translateY(-7px); }
  button.act { border: 0; border-radius: 8px; padding: 8px 14px; cursor: pointer; font: inherit;
               background: var(--secondary-background-color); color: var(--primary-text-color); }
  button.act.primary { background: var(--primary-color); color: var(--text-primary-color, #fff); }
  button.act[disabled] { opacity: .45; cursor: default; }
  .toprow { display: flex; align-items: flex-start; justify-content: space-between; gap: 12px; flex-wrap: wrap; }
  .actions { display: flex; gap: 8px; margin-left: auto; align-items: center; flex-wrap: wrap; justify-content: flex-end; }
  .msg { font-size: .9em; }
  .msg.err { color: var(--error-color, #db4437); }
  .msg.ok { color: var(--success-color, #43a047); }
`;

class CozyboxScheduleCard extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({ mode: "open" });
    this._draft = {}; // entity -> {day: (niveau|null)[]}
    this._brush = {}; // entity -> niveau du pinceau
    this._msg = null;
    this._busy = false;
    this._paint = null;
    this._temps = {}; // entity -> {niveau: température en cours de réglage (avant relecture)}
    this._timers = {};
  }

  setConfig(config) {
    this._config = config;
    this._auto = !config.entities && !config.entity;
    this._entities = config.entities || (config.entity ? [config.entity] : []);
    this._current = this._entities[0];
  }

  getCardSize() {
    return 9;
  }

  static getStubConfig() {
    return {};
  }

  /** Radiateurs Cozybox : entités climate qui exposent un programme. */
  _discover(hass) {
    return Object.keys(hass.states)
      .filter((e) => e.startsWith("climate.") && hass.states[e].attributes.schedule)
      .sort((a, b) => this._name(a, hass).localeCompare(this._name(b, hass)));
  }

  set hass(hass) {
    const prev = this._hass;
    this._hass = hass;
    let listChanged = false;
    if (this._auto) {
      const found = this._discover(hass);
      if (found.join() !== this._entities.join()) {
        this._entities = found;
        listChanged = true;
        if (!found.includes(this._current)) this._current = found[0];
      }
    }
    const e = this._current;
    const changed = listChanged || !prev || prev.states[e] !== hass.states[e];
    if (changed && !this._paint) this._render();
  }

  // --- données

  get _stateObj() {
    return this._hass?.states[this._current];
  }

  get _spec() {
    return this._stateObj?.attributes.program_spec;
  }

  _server() {
    return slotsToCells(this._stateObj?.attributes.schedule, this._spec);
  }

  _cells() {
    if (!this._draft[this._current]) this._draft[this._current] = this._server();
    return this._draft[this._current];
  }

  _dirtyDays() {
    const server = this._server();
    const draft = this._cells();
    return DAYS.filter((d) => draft[d].some((v, i) => v !== server[d][i]));
  }

  _problems() {
    const spec = this._spec;
    const cells = this._cells();
    return Object.fromEntries(DAYS.map((d) => [d, dayProblem(cells[d], spec)]).filter(([, p]) => p));
  }

  _activeBrush() {
    const levels = this._spec.levels;
    const chosen = this._brush[this._current];
    return levels.some((l) => l.key === chosen) ? chosen : levels[0].key;
  }

  _name(entity = this._current, hass = this._hass) {
    if (this._entities.length === 1 && this._config.name) return this._config.name;
    const area = hass?.areas?.[hass.entities?.[entity]?.area_id || hass.devices?.[hass.entities?.[entity]?.device_id]?.area_id];
    return area?.name || hass?.states[entity]?.attributes.friendly_name || entity;
  }

  // --- rendu

  _render() {
    const st = this._stateObj;
    const root = this.shadowRoot;
    if (!st) {
      root.innerHTML = `<style>${STYLE}</style><ha-card><div class="meta">${this._current ? `Entité introuvable : ${this._current}` : "Aucun radiateur Cozybox trouvé."}</div></ha-card>`;
      return;
    }
    const a = st.attributes;
    const spec = this._spec;
    const rows = rowsOf(spec);
    const perHour = 60 / spec.step_minutes;
    const cells = this._cells();
    const dirty = this._dirtyDays();
    const problems = this._problems();
    const brush = this._activeBrush();
    const numbers = this._numbers();
    const levelTemps = a.level_temperatures || {};
    const canEdit = !a.holiday && st.state !== "unavailable" && true;
    const temp = (v) => (v == null ? "—" : `${Number(v).toLocaleString("fr-FR", { maximumFractionDigits: 1 })} °C`);

    const tabs = this._entities.length >= 1
      ? `<div class="tabs">${this._entities.map((e) => `<button class="tab ${e === this._current ? "on" : ""}" data-tab="${e}">${this._name(e)}</button>`).join("")}</div>`
      : "";

    const steppers = spec.levels
      .filter((l) => l.temperature_editable && numbers[l.key])
      .map((l) => {
        const value = this._temps[this._current]?.[l.key] ?? levelTemps[l.key];
        return `<span class="stepper" title="${canEdit ? "" : "Réglable hors vacances"}">
          <span class="lbl">${l.label}</span>
          <button class="round" data-step="${l.key}" data-delta="-0.5" ${canEdit ? "" : "disabled"} aria-label="${l.label} moins">−</button>
          <b>${temp(value)}</b>
          <button class="round" data-step="${l.key}" data-delta="0.5" ${canEdit ? "" : "disabled"} aria-label="${l.label} plus">+</button>
        </span>`;
      })
      .join("");
    const brushes = spec.levels
      .map((l) => `<button class="brush ${brush === l.key ? "on" : ""}" data-brush="${l.key}"><span class="sw" style="background:${colorOf(l.key)}"></span>${l.label}${levelTemps[l.key] != null ? ` · ${temp(levelTemps[l.key])}` : ""}</button>`)
      .join("");

    const hoursCol = `<div class="hours">${Array.from({ length: rows }, (_, i) => (i % (perHour * 2) === 0 ? `<span>${pad(i / perHour)}h</span>` : "<span></span>")).join("")}</div>`;
    const columns = DAYS.map((day, di) => {
      const col = cells[day]
        .map((lv, i) => {
          const first = lv && cells[day][i - 1] !== lv;
          const last = lv && cells[day][i + 1] !== lv;
          return `<div class="cell ${lv ? "on" : ""} ${i % perHour === 0 ? "h" : ""} ${first ? "first" : ""} ${last ? "last" : ""}" style="--lv:${lv ? colorOf(lv) : "transparent"}" data-day="${di}" data-cell="${i}"></div>`;
        })
        .join("");
      const n = cellsToSlots(cells[day], spec).length;
      const unit = "changement";
      return `<div><div class="colhead ${problems[day] ? "bad" : ""}" title="${problems[day] || ""}">${DAY_LABELS[di]}<small>${n} ${unit}${n > 1 ? "s" : ""}</small></div><div class="col" data-col="${di}">${col}</div></div>`;
    }).join("");

    const chips = optionTags(a);
    const headHtml = !tabs || chips
      ? `<div class="head">${tabs ? "" : `<div class="title">${this._name()}</div>`}<div class="meta">${chips}</div></div>`
      : "";
    const problemList = Object.entries(problems).map(([d, p]) => `${DAY_LABELS[DAYS.indexOf(d)]} : ${p}`).join(" · ");
    root.innerHTML = `<style>${STYLE} .grid { --rows: ${rows}; }</style><ha-card>
      <div class="toprow">${tabs}
      <div class="actions">
        <button class="act primary" id="save" ${!dirty.length || problemList || this._busy ? "disabled" : ""}>${this._busy ? "Envoi…" : "Enregistrer"}</button>
        <button class="act" id="cancel" ${!dirty.length || this._busy ? "disabled" : ""}>Annuler</button>
        ${problemList ? `<span class="msg err">${problemList}</span>` : ""}
        ${this._msg ? `<span class="msg ${this._msg.kind}">${this._msg.text}</span>` : ""}
        ${dirty.length && !this._msg && !problemList ? `<span class="msg meta">${dirty.length} jour${dirty.length > 1 ? "s" : ""} modifié${dirty.length > 1 ? "s" : ""}, non enregistré${dirty.length > 1 ? "s" : ""}.</span>` : ""}
      </div>
      </div>
      ${headHtml}
      <div class="temps">${steppers}</div>
      ${a.holiday ? '<div class="banner">Mode vacances actif : le programme ci-dessous reprendra au retour.</div>' : ""}
      <div class="brushes">${brushes}</div>
      <div class="grid" id="grid"><div><div class="colhead">&nbsp;<small>&nbsp;</small></div>${hoursCol}</div>${columns}</div>
    </ha-card>`;
    this._bind();
    this._fit();
    requestAnimationFrame(() => this._fit());
  }

  /** Conteneur défilant de la vue HA qui héberge la carte (à travers les shadow roots). */
  _scroller() {
    let n = this;
    while (n) {
      n = n.assignedSlot || n.parentNode || n.host;
      if (n && n.nodeType === 1) {
        const oy = getComputedStyle(n).overflowY;
        if ((oy === "auto" || oy === "scroll") && n.clientHeight > 300) return n;
      }
    }
    return document.scrollingElement;
  }

  /** La grille occupe toute la hauteur restante : aucun défilement. */
  _fit() {
    const grid = this.shadowRoot.querySelector("#grid");
    if (!grid) return;
    const rows = rowsOf(this._spec);
    const min = rows * 4;
    const colhead = grid.querySelector(".colhead");
    const top = grid.getBoundingClientRect().top + (colhead ? colhead.offsetHeight : 0);
    let h = Math.max(min, Math.floor(window.innerHeight - top - 16));
    grid.style.setProperty("--gridh", `${h}px`);
    // Correction mesurée : on retire ce qui déborde encore dans le conteneur de la vue.
    const sc = this._scroller();
    const over = sc ? sc.scrollHeight - sc.clientHeight : 0;
    if (over > 0) {
      h = Math.max(min, h - over);
      grid.style.setProperty("--gridh", `${h}px`);
    }
  }

  connectedCallback() {
    this._onResize = () => this._fit();
    window.addEventListener("resize", this._onResize);
  }

  disconnectedCallback() {
    window.removeEventListener("resize", this._onResize);
  }

  _bind() {
    const root = this.shadowRoot;
    root.querySelectorAll("[data-tab]").forEach((b) => b.addEventListener("click", () => {
      this._current = b.dataset.tab;
      this._msg = null;
      this._render();
    }));
    root.querySelectorAll("[data-brush]").forEach((b) => b.addEventListener("click", () => {
      this._brush[this._current] = b.dataset.brush;
      this._render();
    }));
    root.querySelectorAll("[data-step]").forEach((b) => b.addEventListener("click", () => this._step(b.dataset.step, Number(b.dataset.delta))));
    root.querySelector("#save")?.addEventListener("click", () => this._save());
    root.querySelector("#cancel")?.addEventListener("click", () => {
      delete this._draft[this._current];
      this._msg = null;
      this._render();
    });
    const grid = root.querySelector("#grid");
    grid?.addEventListener("pointerdown", (ev) => this._down(ev));
    grid?.addEventListener("pointermove", (ev) => this._move(ev));
    window.addEventListener("pointerup", () => this._up(), { once: true });
  }

  // --- peinture (souris et tactile)

  _cellAt(ev) {
    const el = this.shadowRoot.elementFromPoint(ev.clientX, ev.clientY);
    return el && el.dataset && el.dataset.cell !== undefined ? el : null;
  }

  _down(ev) {
    const el = this._cellAt(ev);
    if (!el) return;
    ev.preventDefault();
    const day = DAYS[Number(el.dataset.day)];
    const cell = Number(el.dataset.cell);
    const brush = this._activeBrush();
    this._paint = { value: brush, day };
    this._msg = null;
    this._set(day, cell);
  }

  _move(ev) {
    if (!this._paint) return;
    const el = this._cellAt(ev);
    if (el && DAYS[Number(el.dataset.day)] === this._paint.day) this._set(this._paint.day, Number(el.dataset.cell));
  }

  _up() {
    if (!this._paint) return;
    this._paint = null;
    this._render();
  }

  _set(day, cell) {
    const cells = this._cells()[day];
    if (cells[cell] === this._paint.value) return;
    cells[cell] = this._paint.value;
    const el = this.shadowRoot.querySelector(`[data-day="${DAYS.indexOf(day)}"][data-cell="${cell}"]`);
    if (el) {
      el.classList.toggle("on", !!this._paint.value);
      el.style.setProperty("--lv", this._paint.value ? colorOf(this._paint.value) : "transparent");
    }
  }

  // --- températures des niveaux

  /** Entités `number` des niveaux, sur le même appareil que le climate : {niveau: entity_id}. */
  _numbers() {
    const h = this._hass;
    const device = h.entities?.[this._current]?.device_id;
    const out = {};
    for (const e of Object.values(h.entities || {})) {
      if (e.platform !== "cozybox" || !e.entity_id.startsWith("number.") || e.device_id !== device) continue;
      const level = h.states[e.entity_id]?.attributes.level;
      if (level) out[level] = e.entity_id;
    }
    return out;
  }

  _step(level, delta) {
    const a = this._stateObj.attributes;
    const e = this._current;
    const id = this._numbers()[level];
    const current = this._temps[e]?.[level] ?? a.level_temperatures?.[level] ?? 19;
    const next = Math.min(a.max_temp ?? 28, Math.max(7, current + delta));
    this._temps[e] = { ...(this._temps[e] || {}), [level]: next };
    this._msg = null;
    this._render();
    const key = `${e}/${level}`;
    clearTimeout(this._timers[key]);
    // Un seul envoi une fois les clics terminés (chaque commande part vers le cloud).
    this._timers[key] = setTimeout(async () => {
      const forget = () => {
        if (this._temps[e]) delete this._temps[e][level];
        this._render();
      };
      try {
        await this._hass.callService("number", "set_value", { entity_id: id, value: next });
        setTimeout(forget, 15000);
      } catch (err) {
        this._msg = { kind: "err", text: `Refusé : ${err.message || err}` };
        forget();
      }
    }, 800);
  }

  async _save() {
    const days = this._dirtyDays();
    const cells = this._cells();
    const spec = this._spec;
    const schedule = Object.fromEntries(days.map((d) => [d, cellsToSlots(cells[d], spec)]));
    this._busy = true;
    this._msg = null;
    this._render();
    try {
      await this._hass.callService("cozybox", "set_schedule", { entity_id: this._current, schedule });
      delete this._draft[this._current];
      this._msg = { kind: "ok", text: "Programme envoyé au radiateur (relecture sous ~10 s)." };
    } catch (err) {
      this._msg = { kind: "err", text: `Refusé : ${err.message || err}` };
    }
    this._busy = false;
    this._render();
  }
}

if (!customElements.get("cozybox-schedule-card")) customElements.define("cozybox-schedule-card", CozyboxScheduleCard);
window.customCards = window.customCards || [];
window.customCards.push({
  type: "cozybox-schedule-card",
  name: "Cozybox : programme",
  description: "Éditeur du programme hebdomadaire d'un radiateur (présence jour / absence / présence nuit).",
});
