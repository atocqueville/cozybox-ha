/* Carte Lovelace « cozybox-holiday-card » : mode vacances global (tous les radiateurs en absence).
 *
 * Une date de retour est OBLIGATOIRE : à cette date l'absence prend fin et chaque radiateur reprend
 * son programme. « Quitter les vacances » ramène aussi toujours au programme.
 * Pendant un envoi la carte est bloquée ; l'état demandé reste affiché jusqu'à ce que le radiateur le confirme
 * (15 s au plus), sans retour en arrière visible. Un filet en bas de carte montre la part de la période écoulée.
 *
 *   type: custom:cozybox-holiday-card
 *   entity: binary_sensor.maison_mode_vacances
 */

const CONFIRM_MS = 15000;

const STYLE = `
  ha-card { padding: 16px; overflow: hidden; position: relative; }
  .head { display: flex; align-items: center; gap: 14px; }
  .ic { width: 48px; height: 48px; border-radius: 12px; flex: none; display: flex; align-items: center; justify-content: center;
        background: var(--secondary-background-color); color: var(--secondary-text-color); }
  .ic.on { background: color-mix(in srgb, var(--primary-color) 18%, transparent); color: var(--primary-color); }
  .ic ha-icon { --mdc-icon-size: 26px; }
  .txt { min-width: 0; }
  .title { font-size: 1.15em; font-weight: 500; }
  .sub { color: var(--secondary-text-color); font-size: 1.05em; }
  .row { display: flex; align-items: flex-start; gap: 16px; margin-top: 16px; }
  /* Le champ réserve 28 px sous lui pour un message d'aide (vide ici) : on les reprend pour garder des marges égales. */
  ha-selector { flex: 1; min-width: 0; margin-bottom: -28px; }
  button { font: inherit; border: 0; cursor: pointer; height: 56px; border-radius: 12px; padding: 0 24px; font-weight: 500; flex: none;
           display: flex; align-items: center; justify-content: center; gap: 8px; }
  button.start { background: var(--primary-color); color: var(--text-primary-color, #fff); }
  button.stop { background: color-mix(in srgb, var(--warning-color, #f59e0b) 22%, transparent); color: var(--warning-color, #f59e0b); flex: 1; }
  button[disabled] { background: var(--secondary-background-color); color: var(--disabled-text-color, var(--secondary-text-color)); cursor: default; }
  button ha-icon { --mdc-icon-size: 20px; }
  .spin { animation: spin 1s linear infinite; display: inline-block; }
  @keyframes spin { to { transform: rotate(360deg); } }
  .err { color: var(--error-color, #db4437); margin-top: 16px; }
  .edge { position: absolute; left: 0; right: 0; bottom: 0; height: 6px; background: var(--secondary-background-color); }
  .edge span { position: absolute; left: 0; top: 0; bottom: 0; background: var(--primary-color); }
`;

const dayFmt = (d) => d.toLocaleString("fr-FR", { weekday: "long", day: "numeric", month: "long", hour: "numeric" });

class CozyboxHolidayCard extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({ mode: "open" });
    this._val = { date: "" };
    this._error = "";
    this._busy = false;
    this._pending = null; // { on, until?, since } : état demandé, affiché en attendant la confirmation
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

  disconnectedCallback() {
    clearTimeout(this._expiry);
  }

  /** L'état demandé tant que le radiateur ne l'a pas confirmé (15 s au plus). */
  _pendingState(st) {
    const p = this._pending;
    if (!p) return null;
    if ((st.state === "on") === p.on || Date.now() - p.since > CONFIRM_MS) {
      this._pending = null;
      return null;
    }
    return p;
  }

  _render() {
    const st = this._hass.states[this._config.entity];
    const root = this.shadowRoot;
    if (!st) {
      root.innerHTML = `<style>${STYLE}</style><ha-card>Entité introuvable : ${this._config.entity}</ha-card>`;
      return;
    }
    const p = this._pendingState(st);
    const on = p ? p.on : st.state === "on";
    const locked = this._busy || !!p;
    const until = p?.on ? p.until : st.attributes.until ? new Date(st.attributes.until) : null;
    let progress = 0;
    if (on && until) {
      const from = p?.on ? p.since : new Date(st.last_changed).getTime();
      progress = Math.round(Math.min(1, Math.max(0, (Date.now() - from) / (until.getTime() - from))) * 100);
    }
    const sub = locked
      ? '<ha-icon class="spin" icon="mdi:loading" style="--mdc-icon-size:16px"></ha-icon> Envoi aux radiateurs…'
      : on
        ? until ? `Retour le ${dayFmt(until)}` : "Fin en cours…"
        : "Chaque radiateur suit son programme";
    root.innerHTML = `<style>${STYLE}</style><ha-card>
      <div class="head">
        <div class="ic ${on ? "on" : ""}"><ha-icon icon="mdi:palm-tree"></ha-icon></div>
        <div class="txt"><div class="title">${on ? "Vacances en cours" : "Vacances"}</div><div class="sub">${sub}</div></div>
      </div>
      <div class="row">${on
        ? `<button class="stop" id="stop" ${locked ? "disabled" : ""}>Quitter les vacances</button>`
        : `<ha-selector id="day"></ha-selector>
           <button class="start" id="start" ${this._val.date && !locked ? "" : "disabled"}>Démarrer</button>`}</div>
      ${this._error ? `<div class="err">${this._error}</div>` : ""}
      ${on ? `<div class="edge"><span style="width:${progress}%"></span></div>` : ""}
    </ha-card>`;
    const sel = root.querySelector("#day");
    if (sel) {
      sel.hass = this._hass;
      sel.selector = { date: {} };
      sel.label = "Jour de retour";
      sel.required = true;
      sel.disabled = locked;
      sel.value = this._val.date || undefined;
      sel.addEventListener("value-changed", (ev) => {
        this._val.date = ev.detail.value || "";
        const start = root.querySelector("#start");
        if (this._val.date) start.removeAttribute("disabled"); else start.setAttribute("disabled", "");
      });
    }
    root.querySelector("#start")?.addEventListener("click", () => {
      const { date } = this._val;
      if (!date || locked) return;
      const until = `${date.slice(0, 10)} 12:00:00`; // retour à midi le jour choisi
      const when = new Date(until.replace(" ", "T"));
      if (when <= new Date()) {
        this._error = "Le jour de retour doit être à venir (retour à midi).";
        this._render();
        return;
      }
      this._call("start_holiday", { until }, { on: true, until: when });
    });
    root.querySelector("#stop")?.addEventListener("click", () => { if (!locked) this._call("stop_holiday", {}, { on: false }); });
    // Au bout du délai de confirmation, on repasse sur l'état réel.
    clearTimeout(this._expiry);
    if (this._pending) this._expiry = setTimeout(() => this._render(), Math.max(200, this._pending.since + CONFIRM_MS - Date.now() + 50));
  }

  async _call(service, data, wanted) {
    this._busy = true;
    this._error = "";
    this._pending = { ...wanted, since: Date.now() };
    this._render();
    try {
      await this._hass.callService("cozybox", service, data);
      this._val = { date: "" };
    } catch (err) {
      this._pending = null;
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
