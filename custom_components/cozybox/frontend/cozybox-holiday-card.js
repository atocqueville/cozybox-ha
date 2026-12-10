/* Carte Lovelace « cozybox-holiday-card » : mode vacances global (tous les radiateurs en absence).
 *
 * Une date de retour est OBLIGATOIRE : à cette date l'absence prend fin et chaque radiateur reprend
 * son programme. « Quitter les vacances » ramène aussi toujours au programme.
 *
 *   type: custom:cozybox-holiday-card
 *   entity: binary_sensor.maison_mode_vacances
 */

const STYLE = `
  ha-card { padding: 16px 20px; }
  .row { display: flex; align-items: center; gap: 16px; flex-wrap: wrap; }
  .icon { --mdc-icon-size: 28px; color: var(--secondary-text-color); flex: none; }
  .icon.on { color: var(--info-color, #2196f3); }
  .txt { flex: 1 1 220px; min-width: 0; }
  .title { font-size: 1.15em; font-weight: 500; }
  .state { color: var(--secondary-text-color); margin-top: 2px; }
  .state.on { color: var(--info-color, #2196f3); }
  .ctl { display: flex; align-items: center; gap: 12px; flex-wrap: wrap; margin-left: auto; }
  ha-selector { min-width: 240px; }
  .err { color: var(--error-color, #db4437); margin-top: 8px; }
`;

class CozyboxHolidayCard extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({ mode: "open" });
    this._val = { date: "" };
    this._error = "";
    this._busy = false;
  }

  setConfig(config) {
    if (!config.entity) throw new Error("Indiquez `entity` : le capteur « Mode vacances » de Cozybox.");
    this._config = config;
  }

  getCardSize() {
    return 3;
  }

  static getStubConfig() {
    return { entity: "binary_sensor.maison_mode_vacances" };
  }

  set hass(hass) {
    const prev = this._hass?.states[this._config.entity];
    this._hass = hass;
    if (prev !== hass.states[this._config.entity] || !this.shadowRoot.innerHTML) this._render();
  }

  _render() {
    const st = this._hass.states[this._config.entity];
    const root = this.shadowRoot;
    if (!st) {
      root.innerHTML = `<style>${STYLE}</style><ha-card>Entité introuvable : ${this._config.entity}</ha-card>`;
      return;
    }
    const on = st.state === "on";
    const until = st.attributes.until ? new Date(st.attributes.until) : null;
    const fmt = (d) => d.toLocaleString("fr-FR", { weekday: "long", day: "numeric", month: "long", hour: "2-digit", minute: "2-digit" });
    root.innerHTML = `<style>${STYLE}</style><ha-card>
      <div class="row">
        <ha-icon class="icon ${on ? "on" : ""}" icon="mdi:palm-tree"></ha-icon>
        <div class="txt">
          <div class="title">Vacances</div>
          <div class="state ${on ? "on" : ""}">${on
            ? `Absence partout${until ? ` jusqu'au ${fmt(until)}` : " (fin en cours…)"}, puis retour au programme`
            : "Désactivées : chaque radiateur suit son programme"}</div>
        </div>
        <div class="ctl">${on
          ? `<ha-button id="stop" variant="warning" appearance="filled" ${this._busy ? "disabled" : ""}>Quitter les vacances</ha-button>`
          : `<ha-selector id="day"></ha-selector>
             <ha-button id="start" appearance="filled" ${this._val.date && !this._busy ? "" : "disabled"}>Démarrer</ha-button>`}
        </div>
      </div>
      ${this._error ? `<div class="err">${this._error}</div>` : ""}
    </ha-card>`;
    const bind = (id, selector, label, key) => {
      const sel = root.querySelector(id);
      if (!sel) return;
      sel.hass = this._hass;
      sel.selector = selector;
      sel.label = label;
      sel.required = true;
      sel.value = this._val[key] || undefined;
      sel.addEventListener("value-changed", (ev) => {
        this._val[key] = ev.detail.value || "";
        const start = root.querySelector("#start");
        if (this._val.date) start.removeAttribute("disabled"); else start.setAttribute("disabled", "");
      });
    };
    bind("#day", { date: {} }, "Jour de retour", "date");
    root.querySelector("#start")?.addEventListener("click", () => {
      const { date } = this._val;
      if (!date || this._busy) return;
      const until = `${date.slice(0, 10)} 12:00:00`; // retour à midi le jour choisi
      if (new Date(until.replace(" ", "T")) <= new Date()) {
        this._error = "Le jour de retour doit être à venir (retour à midi).";
        this._render();
        return;
      }
      this._call("start_holiday", { until });
    });
    root.querySelector("#stop")?.addEventListener("click", () => { if (!this._busy) this._call("stop_holiday", {}); });
  }

  async _call(service, data) {
    this._busy = true;
    this._error = "";
    this._render();
    try {
      await this._hass.callService("cozybox", service, data);
      this._val = { date: "" };
    } catch (err) {
      this._error = `Refusé : ${err.message || err}`;
    }
    this._busy = false;
    this._render();
  }
}

if (!customElements.get("cozybox-holiday-card")) customElements.define("cozybox-holiday-card", CozyboxHolidayCard);
window.customCards = window.customCards || [];
window.customCards.push({
  type: "cozybox-holiday-card",
  name: "Cozybox : vacances",
  description: "Mode vacances global avec date de retour obligatoire.",
});
