/* Carte Lovelace « cozybox-room-card » : état et pilotage d'un radiateur, sur une carte compacte.
 *
 *   type: custom:cozybox-room-card
 *   entity: climate.chambre   # facultatif : sans `entity`, une tuile par radiateur Cozybox
 *
 * Une carte : nom de la pièce et température mesurée, puis la consigne (ou − / + en mode manuel) et les trois modes
 * (Manuel, Programme, Arrêt), enfin un filet en bas : température mesurée (remplissage, orange pendant la chauffe) et
 * consigne (repère). La flamme à côté du nom dit que le radiateur chauffe, quel que soit le mode.
 *
 * Envois : les − / + attendent 800 ms après le dernier appui avant d'envoyer la consigne (on appuie souvent
 * plusieurs fois). Tant qu'un envoi est en cours, toutes les autres actions de la carte sont bloquées. La valeur
 * demandée reste affichée jusqu'à ce que le radiateur la confirme : pas de retour en arrière visible, sauf refus.
 * Pendant les vacances tout est verrouillé (le mode vacances prend le pas).
 */

const MODES = [
  { hvac: "heat", pilot: "manual", icon: "mdi:hand-back-right", label: "Manuel" },
  { hvac: "auto", pilot: "program", icon: "mdi:calendar-clock", label: "Programme" },
  { hvac: "off", pilot: "off", icon: "mdi:power", label: "Arrêt" },
];
const STEP = 0.5;
const DEBOUNCE_MS = 800; // délai après le dernier appui sur − / + avant d'envoyer la consigne
const CONFIRM_MS = 15000; // au-delà, on réaffiche ce que contient le radiateur

const STYLE = `
  :host { display: block; }
  .tiles { display: grid; grid-template-columns: repeat(auto-fit, minmax(320px, 1fr)); gap: 12px; align-items: start; }
  ha-card { padding: 14px 16px 0; overflow: hidden; container-type: inline-size; }
  ha-card.gone { opacity: .55; }
  .nm { display: flex; align-items: center; justify-content: space-between; gap: 8px; font-weight: 500; font-size: 1.15em; }
  .nm .left { display: flex; align-items: center; gap: 6px; min-width: 0; }
  .nm .left span { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .nm ha-icon { --mdc-icon-size: 22px; color: var(--state-climate-heat-color, #ff8100); flex: none; }
  .t { font-size: 2.1em; font-weight: 500; line-height: 1; white-space: nowrap; }
  .t small { font-size: .5em; font-weight: 400; color: var(--secondary-text-color); }
  ha-card.off .nm, ha-card.off .t { color: var(--secondary-text-color); }
  .row { display: flex; align-items: center; justify-content: space-between; gap: 10px; margin-top: 10px; min-height: 48px; }
  .info { font-size: 1.05em; color: var(--secondary-text-color); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; min-width: 0; }
  .info.err { color: var(--error-color, #db4437); }
  .info ha-icon { --mdc-icon-size: 20px; vertical-align: -3px; }
  .spin { animation: spin 1s linear infinite; display: inline-block; }
  @keyframes spin { to { transform: rotate(360deg); } }
  .modes { display: flex; gap: 6px; flex: none; }
  button { font: inherit; border: 0; cursor: pointer; color: var(--primary-text-color); }
  button[disabled] { opacity: .4; cursor: default; }
  .mode { width: 52px; height: 44px; border-radius: 12px; background: var(--secondary-background-color);
          display: flex; align-items: center; justify-content: center; padding: 0; }
  .mode ha-icon { --mdc-icon-size: 24px; }
  .mode.on { background: var(--primary-color); color: var(--text-primary-color, #fff); }
  .adj { display: flex; align-items: center; gap: 14px; min-width: 0; }
  .adj .v { font-size: 1.5em; font-weight: 500; white-space: nowrap; }
  .adj .v small { font-size: .65em; font-weight: 400; color: var(--secondary-text-color); }
  .step { width: 52px; height: 44px; border-radius: 12px; background: transparent; border: 1px solid var(--divider-color);
          display: flex; align-items: center; justify-content: center; padding: 0; flex: none; }
  .step ha-icon { --mdc-icon-size: 24px; }
  .edge { position: relative; margin: 12px -16px 0; height: 6px; background: var(--secondary-background-color); }
  .edge .fill { position: absolute; left: 0; top: 0; bottom: 0; background: var(--secondary-text-color); opacity: .6; }
  .edge .fill.heat { background: var(--state-climate-heat-color, #ff8100); opacity: 1; }
  .edge .fill.dim { background: var(--divider-color); opacity: 1; }
  /* Carte étroite (téléphone) : boutons plus petits pour que − / valeur / + et les trois modes tiennent sur la ligne. */
  @container (max-width: 400px) {
    .mode, .step { width: 40px; height: 40px; }
    .modes { gap: 4px; }
    .adj { gap: 8px; }
    .adj .v { font-size: 1.3em; }
  }
  .edge .mark { position: absolute; top: -3px; width: 3px; height: 12px; background: var(--primary-text-color); }
`;

const fmtAuto = (v) => Number(v).toLocaleString("fr-FR", { minimumFractionDigits: 0, maximumFractionDigits: 1 });
const fmt1 = (v) => Number(v).toLocaleString("fr-FR", { minimumFractionDigits: 1, maximumFractionDigits: 1 });
const temp = (v) => (v == null ? "—" : fmt1(v)) + "<small> °C</small>";
const clamp = (v, lo, hi) => Math.min(hi, Math.max(lo, v));
const pct = (v, lo, hi) => (hi > lo ? Math.round(clamp((v - lo) / (hi - lo), 0, 1) * 100) : 0);

class CozyboxRoomCard extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({ mode: "open" });
    this._ovr = {}; // entity -> { pilot?, target?, since } : ce que l'utilisateur a demandé, affiché en attendant la confirmation
    this._busy = {}; // entity -> true pendant un appel de service
    this._timer = {}; // entity -> minuteur du délai de 800 ms des − / +
    this._errors = {};
  }

  setConfig(config) {
    this._config = config;
    this._entities = config.entity ? [config.entity] : null;
  }

  getCardSize() {
    return 2;
  }

  static getStubConfig() {
    return {};
  }

  set hass(hass) {
    const prev = this._hass;
    this._hass = hass;
    const ids = this._ids();
    if (prev && ids.length === this._last && !ids.some((e) => prev.states[e] !== hass.states[e])) return;
    this._last = ids.length;
    // Pas de rendu au milieu d'une série d'appuis sur − / + : il se ferait sous le doigt.
    if (Object.keys(this._timer).length) return;
    this._render();
  }

  disconnectedCallback() {
    Object.values(this._timer).forEach(clearTimeout);
    this._timer = {};
  }

  _ids() {
    if (this._entities) return this._entities;
    const h = this._hass;
    return Object.keys(h.states)
      .filter((e) => e.startsWith("climate.") && h.states[e].attributes.schedule)
      .sort((a, b) => this._name(a).localeCompare(this._name(b)));
  }

  _name(entity) {
    const h = this._hass;
    const reg = h.entities?.[entity];
    const area = h.areas?.[reg?.area_id || h.devices?.[reg?.device_id]?.area_id];
    return (this._entities && this._config.name) || area?.name || h.states[entity]?.attributes.friendly_name || entity;
  }

  /** Mode de pilotage de l'état du radiateur : « auto » (programmation adaptative) et « externe » comptent comme Programme. */
  _pilotOf(a) {
    return ["auto", "external"].includes(a.pilot_mode) ? "program" : a.pilot_mode;
  }

  /** Ce que l'utilisateur a demandé, tant que le radiateur ne l'a pas confirmé (ou 15 s au plus). */
  _override(entity) {
    const o = this._ovr[entity];
    if (!o) return null;
    const st = this._hass?.states[entity];
    const a = st?.attributes || {};
    const confirmed =
      (o.pilot === undefined || this._pilotOf(a) === o.pilot) &&
      (o.target === undefined || (a.temperature != null && Math.abs(a.temperature - o.target) < 0.05));
    if (confirmed || Date.now() - o.since > CONFIRM_MS) {
      delete this._ovr[entity];
      return null;
    }
    return o;
  }

  _render() {
    const ids = this._ids();
    const tiles = ids.map((e) => this._tile(e)).join("") || '<ha-card>Aucun radiateur Cozybox trouvé.</ha-card>';
    this.shadowRoot.innerHTML = `<style>${STYLE}</style><div class="tiles">${tiles}</div>`;
    const root = this.shadowRoot;
    root.querySelectorAll("[data-mode]").forEach((b) => b.addEventListener("click", () => this._setMode(b.dataset.entity, b.dataset.mode)));
    root.querySelectorAll("[data-step]").forEach((b) => b.addEventListener("click", () => this._step(b.dataset.entity, Number(b.dataset.step))));
    // Les confirmations se font attendre : on repasse sur l'état réel quand le délai de confirmation est écoulé.
    clearTimeout(this._expiry);
    const pending = Object.values(this._ovr).map((o) => o.since + CONFIRM_MS - Date.now());
    if (pending.length) this._expiry = setTimeout(() => this._render(), Math.max(200, Math.min(...pending) + 50));
  }

  _tile(entity) {
    const st = this._hass.states[entity];
    if (!st) return `<ha-card>Entité introuvable : ${entity}</ha-card>`;
    const a = st.attributes;
    const name = this._name(entity);
    if (st.state === "unavailable") {
      return `<ha-card class="gone"><div class="nm"><div class="left"><span>${name}</span></div><div class="t">${temp(null)}</div></div>
        <div class="row"><span class="info"><ha-icon icon="mdi:wifi-off"></ha-icon> Hors ligne</span>${this._modes(entity, "", true)}</div>
        <div class="edge"></div></ha-card>`;
    }
    const o = this._override(entity);
    const pilot = o?.pilot ?? this._pilotOf(a);
    const holiday = !!a.holiday;
    const busy = !!this._busy[entity];
    // Bloqué : envoi en cours, ou mode demandé pas encore confirmé par le radiateur.
    const locked = busy || o?.pilot !== undefined;
    const heating = a.hvac_action === "heating" && pilot !== "off";
    const target = o?.target ?? a.temperature;
    const lo = a.min_temp ?? 7;
    const hi = a.max_temp ?? 28;

    let middle;
    if (this._errors[entity]) {
      middle = `<span class="info err">${this._errors[entity]}</span>`;
    } else if (locked && o?.pilot !== undefined) {
      middle = '<span class="info"><ha-icon class="spin" icon="mdi:loading"></ha-icon> Envoi au radiateur…</span>';
    } else if (holiday) {
      const until = a.holiday_until ? new Date(a.holiday_until) : null;
      const when = until ? `Retour ${until.toLocaleString("fr-FR", { day: "numeric", month: "short", hour: "numeric" })}` : "Vacances";
      middle = `<span class="info"><ha-icon icon="mdi:airplane"></ha-icon> ${when}</span>`;
    } else if (pilot === "off") {
      middle = '<span class="info">À l\'arrêt</span>';
    } else if (pilot === "manual") {
      const base = target ?? lo;
      middle = `<div class="adj">
        <button class="step" aria-label="Baisser la consigne" data-entity="${entity}" data-step="-1" ${busy || base <= lo ? "disabled" : ""}><ha-icon icon="mdi:minus"></ha-icon></button>
        <span class="v">${fmt1(base)}<small> °C</small></span>
        <button class="step" aria-label="Augmenter la consigne" data-entity="${entity}" data-step="1" ${busy || base >= hi ? "disabled" : ""}><ha-icon icon="mdi:plus"></ha-icon></button></div>`;
    } else {
      middle = `<span class="info">${target == null ? "" : `consigne ${fmtAuto(target)} °C`}</span>`;
    }

    const cur = a.current_temperature;
    const showMark = pilot !== "off" && target != null;
    const fill =
      cur == null ? "" : `<span class="fill ${pilot === "off" ? "dim" : heating ? "heat" : ""}" style="width:${pct(cur, lo, hi)}%"></span>`;
    const mark = showMark ? `<span class="mark" style="left:${pct(target, lo, hi)}%"></span>` : "";
    const modesDisabled = locked || holiday || !!this._timer[entity];
    return `<ha-card class="${pilot === "off" ? "off" : ""}">
      <div class="nm"><div class="left"><span>${name}</span>${heating ? '<ha-icon icon="mdi:fire" title="En chauffe"></ha-icon>' : ""}</div><div class="t">${temp(cur)}</div></div>
      <div class="row">${middle}${this._modes(entity, pilot, modesDisabled)}</div>
      <div class="edge">${fill}${mark}</div>
    </ha-card>`;
  }

  _modes(entity, pilot, disabled) {
    return `<div class="modes">${MODES.map(
      (m) => `<button class="mode ${pilot === m.pilot ? "on" : ""}" aria-label="${m.label}" title="${m.label}" data-entity="${entity}" data-mode="${m.hvac}"
        ${disabled ? "disabled" : ""}><ha-icon icon="${m.icon}"></ha-icon></button>`
    ).join("")}</div>`;
  }

  /** − / + : la valeur affichée bouge à chaque appui, l'envoi n'a lieu que 800 ms après le dernier. */
  _step(entity, direction) {
    if (this._busy[entity]) return;
    const a = this._hass.states[entity].attributes;
    const lo = a.min_temp ?? 7;
    const hi = a.max_temp ?? 28;
    const o = this._override(entity);
    const base = o?.target ?? a.temperature ?? lo;
    const target = clamp(Math.round((base + direction * STEP) / STEP) * STEP, lo, hi);
    this._ovr[entity] = { ...(o || {}), target, since: Date.now() };
    this._errors[entity] = "";
    clearTimeout(this._timer[entity]);
    this._timer[entity] = setTimeout(() => this._sendTarget(entity), DEBOUNCE_MS);
    this._render();
  }

  async _sendTarget(entity) {
    delete this._timer[entity];
    const target = this._ovr[entity]?.target;
    if (target === undefined) return;
    await this._call(entity, "set_temperature", { temperature: target }, () => delete this._ovr[entity]);
  }

  _setMode(entity, hvac) {
    if (this._busy[entity] || this._timer[entity]) return;
    const pilot = MODES.find((m) => m.hvac === hvac).pilot;
    this._ovr[entity] = { pilot, since: Date.now() };
    this._call(entity, "set_hvac_mode", { hvac_mode: hvac }, () => delete this._ovr[entity]);
  }

  /** Appel de service : bloque la carte pendant l'envoi ; si le radiateur refuse, on retire la demande et on le dit. */
  async _call(entity, service, data, onFail) {
    this._errors[entity] = "";
    this._busy[entity] = true;
    this._render();
    try {
      await this._hass.callService("climate", service, { entity_id: entity, ...data });
    } catch (err) {
      onFail();
      this._errors[entity] = `Refusé : ${err.message || err}`;
      setTimeout(() => {
        this._errors[entity] = "";
        if (!Object.keys(this._timer).length) this._render();
      }, 6000);
    }
    this._busy[entity] = false;
    this._render();
  }
}

if (!customElements.get("cozybox-room-card")) customElements.define("cozybox-room-card", CozyboxRoomCard);
window.customCards = window.customCards || [];
window.customCards.push({
  type: "cozybox-room-card",
  name: "Cozybox : pièce",
  description: "État, consigne et mode (manuel / programme / arrêt) d'un radiateur, sur une carte compacte.",
});
