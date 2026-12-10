/* Carte Lovelace « cozybox-schedule-card » : programme hebdomadaire d'un radiateur.
 *
 * La carte s'adapte à ce que sait faire le radiateur (attribut `program_spec` de son entité climate) : la
 * journée est entièrement couverte par des plages de présence jour / absence / présence nuit, au quart
 * d'heure, 8 changements par jour au maximum, 1 h au moins entre deux changements. Un pinceau par niveau.
 * Les plages sont peintes sur une grille 7 jours. Dès que le doigt ou la souris est relâché, la modification est
 * envoyée (service cozybox.set_schedule, seuls les jours modifiés) ; un indicateur de chargement bloque la carte
 * que le service ait répondu (écritures confirmées par l'API Atlantic). Une plage invalide (écart trop court...) est annulée aussitôt.
 *
 * Configuration :
 *   type: custom:cozybox-schedule-card
 *   (rien d'autre : tous les radiateurs Cozybox sont trouvés, un onglet par pièce)
 *   entity: climate.chambre            # un seul radiateur : ni onglets ni titre, la carte ne montre que cette pièce
 *   entities: [climate.a, climate.b]   # facultatif : liste explicite (un onglet par radiateur)
 * Le nom d'un onglet est la zone (pièce) du radiateur dans Home Assistant, sinon son nom.
 */

const DAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"];
const DAY_LABELS = ["Lun", "Mar", "Mer", "Jeu", "Ven", "Sam", "Dim"];
const DAY_MINUTES = 1440;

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
  /* Vue pleine page (« panel ») : HA ne borne pas la hauteur de la vue, la carte prend donc celle de l'écran moins la barre du
     haut. Aucune taille en pixels : la grille se partage la hauteur restante (flex et fr). */
  :host { display: block; height: calc(100vh - var(--header-height, 56px)); height: calc(100dvh - var(--header-height, 56px)); }
  ha-card { display: flex; flex-direction: column; height: 100%; box-sizing: border-box; padding: 12px 16px 0; position: relative;
            overflow: hidden; container-type: inline-size; }
  .tabs { display: flex; gap: 0; margin-bottom: 8px; flex-wrap: wrap; border-bottom: 1px solid var(--divider-color); flex: none; }
  .tab { border: 0; border-bottom: 3px solid transparent; margin-bottom: -1px; padding: 8px 18px; cursor: pointer;
         background: none; color: var(--secondary-text-color); font: inherit; font-weight: 500; }
  .tab:hover { color: var(--primary-text-color); }
  .tab.on { color: var(--primary-text-color); border-bottom-color: #2e9e6b; }
  .meta { color: var(--secondary-text-color); font-size: .9em; }
  .banner { flex: none; margin: 0 0 8px; padding: 8px 12px; border-radius: 8px; background: var(--info-color, #2196f3); color: #fff; }

  /* Un niveau = pinceau + température : on touche la carte pour peindre avec, on règle la température avec - / +. */
  .levels { flex: none; display: flex; flex-wrap: wrap; gap: 8px; margin-bottom: 10px; }
  .level { display: flex; align-items: center; gap: 10px; padding: 6px 8px 6px 12px; border: 2px solid var(--divider-color);
           border-radius: 14px; cursor: pointer; }
  .level.on { border-color: var(--c); }
  .level .sw { flex: none; width: 14px; height: 14px; border-radius: 4px; }
  .level .nm { display: flex; align-items: center; gap: 8px; font-weight: 500; white-space: nowrap; }
  .level .short { display: none; }
  .ctl { display: inline-flex; align-items: center; gap: 4px; margin-left: auto; }
  .ctl b { min-width: 3.6em; text-align: center; font-weight: 500; }
  .round { width: 30px; height: 30px; flex: none; border-radius: 50%; border: 1px solid var(--divider-color); background: none;
           color: var(--primary-text-color); font-size: 1.2em; line-height: 1; cursor: pointer; padding: 0; }
  .round[disabled] { opacity: .3; cursor: default; }

  /* Grille : heures + 7 jours, qui se partagent toute la hauteur restante. */
  .grid { flex: 1; min-height: 280px; display: grid; grid-template-columns: 30px repeat(7, minmax(0, 1fr)); column-gap: 3px;
          user-select: none; -webkit-user-select: none; }
  .grid > div { display: grid; grid-template-rows: auto minmax(0, 1fr); min-height: 0; }
  .col { touch-action: none; display: grid; grid-template-rows: repeat(var(--rows, 96), minmax(0, 1fr)); min-height: 0; }
  .colhead { text-align: center; font-size: .85em; font-weight: 500; padding-bottom: 4px; line-height: 1.2; }
  .colhead.bad { color: var(--error-color, #db4437); }
  .colhead small { display: block; font-weight: 400; color: var(--secondary-text-color); font-size: .85em; }
  .cell { background: var(--secondary-background-color); cursor: pointer; position: relative; }
  /* Trait blanc à chaque heure, sur toute la ligne (il traverse aussi l'espace entre deux jours). */
  .cell.h::after { content: ""; position: absolute; top: 0; left: 0; width: calc(100% + 3px); height: 1px;
                   background: rgba(255, 255, 255, .7); pointer-events: none; }
  .grid > div:last-child .cell.h::after { width: 100%; }
  .cell.on { background: var(--lv); }
  .cell.first { border-radius: 4px 4px 0 0; }
  .cell.last { border-radius: 0 0 4px 4px; }
  .hours { display: grid; grid-template-rows: repeat(var(--rows, 96), minmax(0, 1fr)); min-height: 0; font-size: .7em; color: var(--secondary-text-color); }
  .hours span { transform: translateY(-7px); }

  /* Téléphone : niveaux sur une ligne de 3 (nom court au-dessus, réglage dessous), jours sans détail. */
  @container (max-width: 600px) {
    ha-card { padding: 8px 8px 0; }
    .levels { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 6px; margin-bottom: 8px; }
    .level { flex-direction: column; align-items: stretch; gap: 2px; padding: 6px 4px 4px; border-radius: 12px; text-align: center; }
    .level .nm { display: flex; align-items: center; justify-content: center; gap: 6px; font-size: .9em; }
    .level .long { display: none; }
    .level .short { display: inline; }
    .ctl { margin: 0; justify-content: space-between; }
    .ctl b { min-width: 0; flex: 1; font-size: .95em; }
    .ctl b small { display: none; }
    .round { width: 34px; height: 34px; }
    .grid { grid-template-columns: 24px repeat(7, minmax(0, 1fr)); column-gap: 2px; }
    .colhead small { display: none; }
    .colhead.bad::after { content: " !"; }
    .cell.h::after { width: calc(100% + 2px); }
    .hours { font-size: .65em; }
    .hours span { transform: translateY(-6px); }
  }

  /* Envoi en cours : la carte est bloquée sous un voile, avec un indicateur de chargement. */
  .loader { position: absolute; inset: 0; z-index: 3; display: flex; align-items: center; justify-content: center;
            background: rgba(0, 0, 0, .28); cursor: progress; }
  .spin { width: 40px; height: 40px; border-radius: 50%; border: 4px solid rgba(255, 255, 255, .35); border-top-color: #fff;
          animation: spin .8s linear infinite; }
  @keyframes spin { to { transform: rotate(360deg); } }
  .toast { position: absolute; left: 50%; bottom: 14px; transform: translateX(-50%); z-index: 4; max-width: calc(100% - 24px);
           padding: 10px 14px; border-radius: 12px; font-size: .9em; background: var(--card-background-color, #fff);
           border: 1px solid var(--divider-color); box-shadow: 0 4px 16px rgba(0, 0, 0, .35); }
  .toast.err { color: var(--error-color, #db4437); }
  .toast.ok { color: var(--success-color, #43a047); }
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
    if (changed && !this._paint) {
      // Rien en cours : la grille suit toujours ce que le radiateur contient.
      if (!this._locked() && this._draft[e] && !this._dirtyDays().length) delete this._draft[e];
      this._checkSettled();
      this._render();
    }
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

  /** Vue « sections » : la grille occupe toute la largeur de la section (12 colonnes sur 12). */
  getGridOptions() {
    return { columns: "full", min_columns: 6 };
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
    const canEdit = !a.holiday && st.state !== "unavailable";

    const tabs = this._entities.length > 1
      ? `<div class="tabs">${this._entities.map((e) => `<button class="tab ${e === this._current ? "on" : ""}" data-tab="${e}">${this._name(e)}</button>`).join("")}</div>`
      : "";

    const short = (label) => label.replace(/^Présence /i, "").replace(/^./, (c) => c.toUpperCase());
    const levels = spec.levels
      .map((l) => {
        const editable = l.temperature_editable && numbers[l.key];
        const value = this._temps[this._current]?.[l.key] ?? levelTemps[l.key];
        const shown = value == null ? "—" : Number(value).toLocaleString("fr-FR", { maximumFractionDigits: 1 });
        const ctl = editable
          ? `<span class="ctl" title="${canEdit ? "" : "Réglable hors vacances"}">
              <button class="round" data-step="${l.key}" data-delta="-0.5" ${canEdit ? "" : "disabled"} aria-label="${l.label} moins">−</button>
              <b>${shown}<small> °C</small></b>
              <button class="round" data-step="${l.key}" data-delta="0.5" ${canEdit ? "" : "disabled"} aria-label="${l.label} plus">+</button>
            </span>`
          : `<span class="ctl"><b>${shown}<small> °C</small></b></span>`;
        return `<div class="level ${brush === l.key ? "on" : ""}" data-brush="${l.key}" style="--c:${colorOf(l.key)}"><span class="nm"><span class="sw" style="background:${colorOf(l.key)}"></span><span class="long">${l.label}</span><span class="short">${short(l.label)}</span></span>${ctl}</div>`;
      })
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
      return `<div><div class="colhead ${problems[day] ? "bad" : ""}" title="${problems[day] || ""}">${DAY_LABELS[di]}<small>${n} chgt${n > 1 ? "s" : ""}</small></div><div class="col" data-col="${di}">${col}</div></div>`;
    }).join("");

    const problemList = Object.entries(problems).map(([d, p]) => `${DAY_LABELS[DAYS.indexOf(d)]} : ${p}`).join(" · ");
    root.innerHTML = `<style>${STYLE} .grid { --rows: ${rows}; }</style><ha-card>
      ${tabs}
      ${a.holiday ? '<div class="banner">Mode vacances actif : le programme ci-dessous reprendra au retour.</div>' : ""}
      <div class="levels">${levels}</div>
      <div class="grid" id="grid"><div><div class="colhead">&nbsp;<small>&nbsp;</small></div>${hoursCol}</div>${columns}</div>
      ${this._locked() ? '<div class="loader" role="status" aria-label="Envoi au radiateur"><span class="spin"></span></div>' : ""}
      ${this._msg ? `<div class="toast ${this._msg.kind}">${this._msg.text}</div>` : ""}
    </ha-card>`;
    this._bind();
  }

  connectedCallback() {
    this._onUp = () => this._up();
    window.addEventListener("pointerup", this._onUp);
    window.addEventListener("pointercancel", this._onUp);
  }

  disconnectedCallback() {
    window.removeEventListener("pointerup", this._onUp);
    window.removeEventListener("pointercancel", this._onUp);
    clearTimeout(this._settle);
  }

  _bind() {
    const root = this.shadowRoot;
    root.querySelectorAll("[data-tab]").forEach((b) => b.addEventListener("click", () => {
      if (this._locked()) return;
      this._current = b.dataset.tab;
      this._msg = null;
      this._render();
    }));
    root.querySelectorAll("[data-brush]").forEach((b) => b.addEventListener("click", () => {
      this._brush[this._current] = b.dataset.brush;
      this._render();
    }));
    root.querySelectorAll("[data-step]").forEach((b) => b.addEventListener("click", (ev) => {
      ev.stopPropagation();
      this._step(b.dataset.step, Number(b.dataset.delta));
    }));
    const grid = root.querySelector("#grid");
    grid?.addEventListener("pointerdown", (ev) => this._down(ev));
    grid?.addEventListener("pointermove", (ev) => this._move(ev));
  }

  // --- peinture (souris et tactile)

  _cellAt(ev) {
    const el = this.shadowRoot.elementFromPoint(ev.clientX, ev.clientY);
    return el && el.dataset && el.dataset.cell !== undefined ? el : null;
  }

  _down(ev) {
    if (this._locked()) return;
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
    this._commit();
  }

  _locked() {
    return this._busy;
  }

  _toast(kind, text, ms = 4500) {
    this._msg = { kind, text };
    clearTimeout(this._toastTimer);
    this._toastTimer = setTimeout(() => {
      this._msg = null;
      if (!this._paint) this._render();
    }, ms);
  }

  /** Ramène des jours à ce que le radiateur contient. */
  _revert(days) {
    const server = this._server();
    const draft = this._cells();
    for (const d of days) draft[d] = [...server[d]];
  }

  /** Fin d'un geste : envoie les jours modifiés ; ceux qui violent une règle sont annulés sur le champ. */
  async _commit() {
    let days = this._dirtyDays();
    const problems = this._problems();
    const bad = days.filter((d) => problems[d]);
    if (bad.length) {
      this._revert(bad);
      this._toast("err", bad.map((d) => `${DAY_LABELS[DAYS.indexOf(d)]} : ${problems[d]}. Modification annulée.`).join(" "), 6000);
      days = days.filter((d) => !problems[d]);
    }
    if (!days.length) {
      this._render();
      return;
    }
    const cells = this._cells();
    const spec = this._spec;
    const schedule = Object.fromEntries(days.map((d) => [d, cellsToSlots(cells[d], spec)]));
    this._busy = true;
    this._render();
    try {
      await this._hass.callService("cozybox", "set_schedule", { entity_id: this._current, schedule });
      // Le service a répondu (écritures confirmées par l'API) : on débloque. La grille garde la modification
      // affichée jusqu'à ce que l'état relu du radiateur la contienne (ou, à défaut, 15 s).
      clearTimeout(this._settle);
      this._settle = setTimeout(() => this._settled(), 15000);
    } catch (err) {
      this._revert(days);
      this._toast("err", `Refusé : ${err.message || err}`, 6000);
    }
    this._busy = false;
    this._render();
  }

  /** L'état relu contient la modification : la grille peut suivre à nouveau le radiateur. */
  _checkSettled() {
    if (this._settle && !this._busy && !this._dirtyDays().length) {
      clearTimeout(this._settle);
      this._settle = null;
      delete this._draft[this._current];
    }
  }

  /** Délai écoulé sans que l'état relu corresponde : on réaffiche ce que contient le radiateur. */
  _settled() {
    this._settle = null;
    if (this._paint || this._busy) return;
    delete this._draft[this._current];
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
}

if (!customElements.get("cozybox-schedule-card")) customElements.define("cozybox-schedule-card", CozyboxScheduleCard);
window.customCards = window.customCards || [];
window.customCards.push({
  type: "cozybox-schedule-card",
  name: "Cozybox : programme",
  description: "Éditeur du programme hebdomadaire d'un radiateur (présence jour / absence / présence nuit).",
});
