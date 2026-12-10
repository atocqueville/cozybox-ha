/* Carte Lovelace « cozybox-room-card » : mode et consigne d'un radiateur.
 *
 *   type: custom:cozybox-room-card
 *   entity: climate.chambre   # facultatif : sans `entity`, une tuile par radiateur Cozybox
 *
 * Le cadran est la carte « thermostat » native de Home Assistant (intégrée telle quelle), rendue
 * inactive hors du mode manuel. Dessous, trois modes : Manuel (la main : vous fixez la consigne),
 * Programme (le radiateur suit ses plages horaires), Arrêt.
 * Pendant les vacances tout est verrouillé (le mode vacances prend le pas).
 */

const MODES = [
  { hvac: "heat", pilot: "manual", icon: "mdi:hand-back-right", label: "Manuel" },
  { hvac: "auto", pilot: "program", icon: "mdi:calendar-clock", label: "Programme" },
  { hvac: "off", pilot: "off", icon: "mdi:power", label: "Arrêt" },
];

const STYLE = `
  :host { display: block; }
  .tiles { display: grid; grid-template-columns: repeat(auto-fit, minmax(260px, 1fr)); gap: 16px; align-items: start; }
  .tile { padding: 16px; }
  .top { display: flex; justify-content: flex-end; min-height: 0; align-items: baseline; gap: 8px; }
  .name { font-size: 1.2em; font-weight: 500; }
  .sub { color: var(--secondary-text-color); font-size: .9em; }
  .chip { display: inline-block; padding: 2px 10px; border-radius: 12px; font-size: .8em; margin-left: 6px;
          background: var(--secondary-background-color); color: var(--primary-text-color); }
  .chip.heat { background: var(--accent-color, #ff9800); color: #000; }
  .chip.warn { background: var(--warning-color, #f59e0b); color: #000; }
  .dial { margin: 4px 0 8px; }
  .dial { position: relative; }
  .dial.locked { opacity: .75; }
  /* Verrouille le cadran sauf la bande du haut (menu ⋮ : fiche de l'entité, options). */
  .dial.locked::after { content: ''; position: absolute; inset: 56px 0 0 0; }
  .dial hui-card, .dial * { --ha-card-background: transparent; }
  .caption { text-align: center; color: var(--secondary-text-color); font-size: .85em; margin-bottom: 10px; }
  .modes { display: grid; grid-template-columns: repeat(3, 1fr); gap: 6px; }
  .mode { border: 0; border-radius: 10px; padding: 10px 4px; cursor: pointer; font: inherit; display: flex;
          flex-direction: column; align-items: center; gap: 2px; background: var(--secondary-background-color);
          color: var(--primary-text-color); }
  .mode.on { background: var(--primary-color); color: var(--text-primary-color, #fff); }
  .mode[disabled] { opacity: .5; cursor: default; }
  .mode span { font-size: .8em; }
  .banner { margin-top: 10px; padding: 8px 12px; border-radius: 8px; background: var(--info-color, #2196f3); color: #fff; font-size: .9em; }
  .err { margin-top: 8px; color: var(--error-color, #db4437); font-size: .9em; }
`;

class CozyboxRoomCard extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({ mode: "open" });
    this._thermo = {}; // entity -> carte thermostat native
    this._errors = {};
  }

  setConfig(config) {
    this._config = config;
    this._entities = config.entity ? [config.entity] : null;
  }

  getCardSize() {
    return 4;
  }

  static getStubConfig() {
    return {};
  }

  set hass(hass) {
    const prev = this._hass;
    this._hass = hass;
    const ids = this._ids();
    if (!prev || ids.some((e) => prev.states[e] !== hass.states[e]) || ids.length !== this._last) {
      this._last = ids.length;
      this._render();
    } else {
      for (const el of Object.values(this._thermo)) el.hass = hass;
    }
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

  _render() {
    const ids = this._ids();
    const tiles = ids.map((e) => this._tile(e)).join("") || '<ha-card class="tile">Aucun radiateur Cozybox trouvé.</ha-card>';
    this.shadowRoot.innerHTML = `<style>${STYLE}</style><div class="tiles">${tiles}</div>`;
    this.shadowRoot.querySelectorAll("[data-mode]").forEach((b) =>
      b.addEventListener("click", () => this._setMode(b.dataset.entity, b.dataset.mode)));
    this.shadowRoot.querySelectorAll("[data-dial]").forEach(async (slot) => {
      const entity = slot.dataset.dial;
      if (!this._thermo[entity]) {
        const helpers = await window.loadCardHelpers();
        this._thermo[entity] = await helpers.createCardElement({ type: "thermostat", entity, name: this._name(entity), features: [] });
      }
      const el = this._thermo[entity];
      el.hass = this._hass;
      slot.replaceChildren(el);
    });
  }

  _tile(entity) {
    const st = this._hass.states[entity];
    if (!st) return `<ha-card class="tile">Entité introuvable : ${entity}</ha-card>`;
    const a = st.attributes;
    const holiday = !!a.holiday;
    const unavailable = st.state === "unavailable";
    // « auto » (programmation adaptative) et « externe » comptent comme le mode Programme.
    const mode = ["auto", "external"].includes(a.pilot_mode) ? "program" : a.pilot_mode;
    const manual = mode === "manual" && !holiday && !unavailable;
    const fmt = (v) => (v == null ? "—" : Number(v).toLocaleString("fr-FR", { minimumFractionDigits: 1, maximumFractionDigits: 1 }));
    const caption = holiday ? "Vacances : absence" : { manual: "Consigne manuelle : réglez avec + / −", program: `Programme : consigne de la plage ${fmt(a.temperature)} °C (lecture seule)`, off: "Radiateur à l'arrêt" }[mode] || "";
    return `<ha-card class="tile">
      <div class="top">
      </div>
      <div class="dial ${manual ? "" : "locked"}" data-dial="${entity}"></div>
      <div class="caption">${caption}</div>
      <div class="modes">${MODES.map((m) => `<button class="mode ${mode === m.pilot ? "on" : ""}" data-entity="${entity}" data-mode="${m.hvac}"
        ${holiday || unavailable ? "disabled" : ""}><ha-icon icon="${m.icon}"></ha-icon><span>${m.label}</span></button>`).join("")}</div>
      ${holiday ? '<div class="banner">Mode vacances actif : les changements sont bloqués jusqu\'au retour.</div>' : ""}
      ${this._errors[entity] ? `<div class="err">${this._errors[entity]}</div>` : ""}
    </ha-card>`;
  }

  async _call(entity, domain, service, data) {
    this._errors[entity] = "";
    try {
      await this._hass.callService(domain, service, { entity_id: entity, ...data });
    } catch (err) {
      this._errors[entity] = `Refusé : ${err.message || err}`;
      this._render();
    }
  }

  _setMode(entity, hvac) {
    this._call(entity, "climate", "set_hvac_mode", { hvac_mode: hvac });
  }
}

if (!customElements.get("cozybox-room-card")) customElements.define("cozybox-room-card", CozyboxRoomCard);
window.customCards = window.customCards || [];
window.customCards.push({
  type: "cozybox-room-card",
  name: "Cozybox : pièce",
  description: "Mode (manuel / programme / arrêt) et consigne d'un radiateur.",
});
