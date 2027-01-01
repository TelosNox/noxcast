// Noxcast weather card: the coming days one below the other, each with the PV yield Noxcast expects
// where its forecast reaches. Plain custom element, no build step.
// The weather is Noxcast's own weather entity, the same that drives the PV forecast.
//
// type: custom:noxcast-weather-card
// days: 5                              # 1 to 10; days beyond the Noxcast horizon show weather only
// show_pv: true                        # PV yield per day where Noxcast has a forecast
// pv_bar: line                         # share of the clear-sky yield: line (row edge), fill (row background), none
// pv_today: expected                   # today: expected (actual + corrected rest) or forecast (made the day before)
// temperature: sensor.outdoor_temp     # optional: measured outside values above the days
// humidity: sensor.outdoor_humidity
// name: Außen                          # label of the measured values
// site: 01J…                         # several sites: which one (set in the visual editor); the first without it
// look: noxcast                        # noxcast: the Noxcast panel look; plain: Home Assistant card
const { WS_SCHEMA, ask, askSites, esc, num, siteArg, siteChoice, siteGone } = await import(new URL("./noxcast-common.js" + new URL(import.meta.url).search, import.meta.url).href);

const W_TEXT = {
  de: { site: "Standort", outside: "Außen", humidity: "Feuchte", kwh: "kWh", noWeather: "Noch kein Wetter von Noxcast",
    days: "Tage", show_pv: "PV-Ertrag pro Tag", temperature: "Außentemperatur (optional)",
    humidity_s: "Außenfeuchte (optional)", name: "Bezeichnung der Außenwerte", look: "Aussehen",
    pv_bar: "Balken: Anteil am Ertrag bei klarem Himmel", line: "Linie am Zeilenrand", fill: "Zeilenhintergrund", none: "Kein Balken",
    pv_today: "PV-Ertrag heute", expected: "Erwartung (Ist + korrigierter Rest)", forecast: "Prognose vom Vortag",
    outdated: "Noxcast wurde aktualisiert – bitte Seite neu laden" },
  en: { site: "Site", outside: "Outside", humidity: "humidity", kwh: "kWh", noWeather: "No weather from Noxcast yet",
    days: "Days", show_pv: "PV yield per day", temperature: "Outside temperature (optional)",
    humidity_s: "Outside humidity (optional)", name: "Label of the outside values", look: "Look",
    pv_bar: "Bar: share of the clear-sky yield", line: "Line at the row edge", fill: "Row background", none: "No bar",
    pv_today: "PV yield today", expected: "Expected (actual + corrected rest)", forecast: "Forecast from the day before",
    outdated: "Noxcast was updated – please reload the page" },
};

const W_ICON = { sunny: "mdi:weather-sunny", "clear-night": "mdi:weather-night", partlycloudy: "mdi:weather-partly-cloudy",
  cloudy: "mdi:weather-cloudy", fog: "mdi:weather-fog", windy: "mdi:weather-windy", "windy-variant": "mdi:weather-windy-variant",
  rainy: "mdi:weather-rainy", pouring: "mdi:weather-pouring", "lightning-rainy": "mdi:weather-lightning-rainy",
  lightning: "mdi:weather-lightning", hail: "mdi:weather-hail", snowy: "mdi:weather-snowy", "snowy-rainy": "mdi:weather-snowy-rainy",
  exceptional: "mdi:alert-circle-outline" };
const W_COLOR = { sunny: "#F2B233", "clear-night": "#F2B233", partlycloudy: "#C27A06", rainy: "#2F80C8", pouring: "#2F80C8",
  "lightning-rainy": "#2F80C8", snowy: "#2F80C8", "snowy-rainy": "#2F80C8", hail: "#2F80C8" };
const W_REFRESH_MS = 15 * 60 * 1000;
const W_RETRY_MS = [5000, 10000, 30000, 60000];

// the sites to choose from in the form, which Home Assistant asks for without waiting: known since the first card
// and whether a card's site is gone, since the form does not see the card's settings
let W_SITES = [], W_GONE = false;

class NoxcastWeatherCard extends HTMLElement {
  static getStubConfig() { return { days: 5 }; }

  static getConfigForm() {
    const t = W_TEXT[(document.documentElement.lang || "en").slice(0, 2)] || W_TEXT.en;
    return {
      schema: [
        ...(siteChoice(W_SITES, W_GONE) ? [{ name: "site", selector: { select: { mode: "dropdown", options: W_SITES.map((s) => ({ value: s.id, label: s.name })) } } }] : []),
        { name: "days", selector: { number: { min: 1, max: 10, step: 1, mode: "box" } } },
        { name: "show_pv", selector: { boolean: {} } },
        { name: "pv_bar", selector: { select: { mode: "dropdown", options: ["line", "fill", "none"].map((value) => ({ value, label: t[value] })) } } },
        { name: "pv_today", selector: { select: { mode: "dropdown", options: ["expected", "forecast"].map((value) => ({ value, label: t[value] })) } } },
        { name: "temperature", selector: { entity: { domain: "sensor", device_class: "temperature" } } },
        { name: "humidity", selector: { entity: { domain: "sensor", device_class: "humidity" } } },
        { name: "name", selector: { text: {} } },
        { name: "look", selector: { select: { mode: "dropdown", options: [{ value: "noxcast", label: "Noxcast" }, { value: "plain", label: "Home Assistant" }] } } },
      ],
      computeLabel: (s) => (s.name === "humidity" ? t.humidity_s : t[s.name] || s.name),
    };
  }

  setConfig(config) {
    const site = this._config && this._config.site;
    this._config = { days: 5, show_pv: true, pv_bar: "line", pv_today: "expected", look: "noxcast", ...(config || {}) };
    if (this._hass && site !== this._config.site) {      // another site: nothing of the old one stays
      this._srcWeather = this._days = this._pv = this._gone = this._siteName = null;
      this._unsubscribe(); this._loadSource(); this._refresh();
    }
    if (this._hass) { this._resubscribe(); this._render(); }
  }

  getCardSize() { return 2 + Math.ceil((Number(this._config.days) || 5) / 2); }
  getGridOptions() { return { columns: 6, min_columns: 3, rows: "auto" }; }

  set hass(hass) {
    const first = !this._hass;
    this._hass = hass;
    if (!this.shadowRoot) this.attachShadow({ mode: "open" });
    this._listenReady();
    if (first) {
      this._loadSource(); this._refresh();
      askSites(hass).then((list) => { W_SITES = list; }).catch(() => {});
    }
    // an outside sensor reports every minute or so: only its values are replaced then, rebuilding the card would
    // make the days and their icons flicker
    const sig = [this._config.temperature, this._config.humidity].map((id) => id && hass.states[id] && hass.states[id].state).join("|");
    const dark = !!(hass.themes && hass.themes.darkMode), slot = this.shadowRoot.getElementById("nx-head");
    if (dark !== this._darkShown || !slot) { this._sig = sig; this._render(); }
    else if (sig !== this._sig) { this._sig = sig; slot.innerHTML = this._head(); }
  }

  connectedCallback() {
    if (!this._timer) this._timer = setInterval(() => this._refresh(), W_REFRESH_MS);
    if (this._hass) {
      this._listenReady();
      if (this._entity) this._resubscribe(); else this._loadSource();
      this._refresh();
    }
  }

  disconnectedCallback() {
    clearInterval(this._timer);
    this._timer = null;
    clearTimeout(this._srcRetry);
    this._srcRetry = null;
    clearTimeout(this._pvRetry);
    this._pvRetry = null;
    this._unsubscribe();
    if (this._readyConn) this._readyConn.removeEventListener("ready", this._onReady);
    this._readyConn = null;
  }

  // after a reconnect (Home Assistant restarted) ask for the source again and subscribe anew
  _listenReady() {
    const conn = this._hass && this._hass.connection;
    if (!conn || this._readyConn === conn) return;
    if (this._readyConn) this._readyConn.removeEventListener("ready", this._onReady);
    this._onReady = this._onReady || (() => { this._srcTries = 0; this._pvTries = 0; this._unsubscribe(); this._loadSource(); this._refresh(); });
    conn.addEventListener("ready", this._onReady);
    this._readyConn = conn;
  }

  get _t() { return W_TEXT[(this._hass.language || "en").slice(0, 2)] || W_TEXT.en; }
  get _lang() { return this._hass.language || "en"; }
  get _entity() { return this._srcWeather; }

  // Noxcast's weather entity. Right after a Home Assistant start Noxcast may not be loaded yet (no answer, or
  // no weather in it): asked again until it is there, instead of keeping "no weather" until the page reloads
  async _loadSource() {
    clearTimeout(this._srcRetry);
    this._srcRetry = null;
    const site = this._config.site;
    try {
      const src = await ask(this._hass, { type: "noxcast/card_config", ...siteArg(site) });
      const gone = src ? null : await siteGone(this._hass, site);
      if (site !== this._config.site) return;     // changed meanwhile: its own request is on the way
      this._srcWeather = (src && src.weather) || null;
      this._siteName = (src && src.site) || null;
      this._gone = gone;
      if (gone) W_GONE = true;
    } catch (err) {
      if (site !== this._config.site) return;
      this._srcWeather = null;
    }
    if (!this._srcWeather) this._retrySource();
    this._render();
    this._resubscribe();
  }

  _retrySource() {
    if (!this.isConnected || this._srcRetry) return;
    const delay = W_RETRY_MS[Math.min(this._srcTries || 0, W_RETRY_MS.length - 1)];
    this._srcTries = (this._srcTries || 0) + 1;
    this._srcRetry = setTimeout(() => { this._srcRetry = null; if (this.isConnected) this._loadSource(); }, delay);
  }

  // PV per day from Noxcast; without Noxcast (or an older version) the card shows weather only
  async _refresh() {
    if (!this._hass || !this._config.show_pv) return;
    clearTimeout(this._pvRetry);
    this._pvRetry = null;
    const site = this._config.site;
    try {
      const today = await ask(this._hass, { type: "noxcast/today", ...siteArg(site) });
      if (site !== this._config.site) return;
      // right after a Home Assistant start Noxcast answers before its first computation, with no day: asked again
      // soon instead of showing the days without PV until the next regular refresh
      if (!today.day_start && !(today.days || []).length) throw new Error("Noxcast is still starting");
      this._outdated = today.v !== WS_SCHEMA;
      this._pv = new Map((this._outdated ? [] : today.days || []).map((d) => [d.date, d]));
      this._tz = today.time_zone;
      this._pvTries = 0;
    } catch (err) {
      if (site !== this._config.site) return;
      if (this.isConnected) {                    // Noxcast may still be starting
        clearTimeout(this._pvRetry);             // two requests may have failed at once: keep one retry
        this._pvRetry = setTimeout(() => { this._pvRetry = null; if (this.isConnected) this._refresh(); },
          W_RETRY_MS[Math.min(this._pvTries || 0, W_RETRY_MS.length - 1)]);
        this._pvTries = (this._pvTries || 0) + 1;
      }
    }
    this._render();
  }

  async _resubscribe() {
    const id = this._entity;
    if (!id || !this._hass || !this.isConnected || this._subFor === id) return;
    this._unsubscribe();
    this._subFor = id;
    try {
      this._unsub = await this._hass.connection.subscribeMessage((msg) => { this._days = msg.forecast || []; this._render(); },
        { type: "weather/subscribe_forecast", forecast_type: "daily", entity_id: id });
      this._srcTries = 0;
    } catch (err) {
      this._subFor = null;
      this._days = null;
      this._render();
      this._retrySource();                       // the entity may not exist yet right after a start
    }
  }

  _unsubscribe() {
    if (this._unsub) { try { this._unsub(); } catch (err) { /* connection already gone */ } }
    this._unsub = null;
    this._subFor = null;
  }


  // local calendar date of a timestamp in the Home Assistant time zone
  _date(ms) {
    const tz = this._tz || this._hass.config.time_zone;
    return new Intl.DateTimeFormat("en-CA", { timeZone: tz, year: "numeric", month: "2-digit", day: "2-digit" }).format(new Date(ms));
  }

  _num(v, d = 0) { return num(v, this._lang, d); }

  // today the same number as the sensor "expected today" or "forecast today", so the card does not show a third one;
  // the running weather forecast only until the day-ahead forecast or the expected curve exists
  _wh(pv, isToday) {
    if (!isToday) return pv.wh;
    const v = this._config.pv_today === "forecast" ? pv.day_ahead_wh : pv.expected_wh;
    return v == null ? pv.wh : v;
  }

  // the measured outside values above the days
  _head() {
    const t = this._t, c = this._config;
    const st = (id) => (id && this._hass.states[id]) || null;
    const temp = st(c.temperature), hum = st(c.humidity);
    const tv = temp && !isNaN(parseFloat(temp.state)) ? parseFloat(temp.state) : null;
    const hv = hum && !isNaN(parseFloat(hum.state)) ? parseFloat(hum.state) : null;
    return temp || hum ? `<div class="head">
        <span class="lbl">${esc(c.name || t.outside)}</span>
        ${tv === null ? "" : `<span class="now">${this._num(tv, 1)}°</span>`}
        ${hv === null ? "" : `<span class="hum">${this._num(hv)} % ${t.humidity}</span>`}
      </div>` : "";
  }

  _render() {
    if (!this.shadowRoot || !this._hass) return;
    const t = this._t, c = this._config, dark = this._hass.themes && this._hass.themes.darkMode;
    this._darkShown = !!dark;
    const today = this._date(Date.now());
    const pvColor = dark ? "#F2B233" : "#9A6400";
    const bar = c.show_pv ? c.pv_bar || "line" : "none";
    const rows = (this._days || []).filter((f) => this._date(Date.parse(f.datetime)) >= today).slice(0, Number(c.days) || 5).map((f) => {
      const date = this._date(Date.parse(f.datetime));
      const label = new Date(f.datetime).toLocaleDateString(this._lang, { weekday: "short", timeZone: this._tz || this._hass.config.time_zone });
      const pv = c.show_pv && this._pv && this._pv.get(date);
      const wh = pv ? this._wh(pv, date === today) : null;
      const rain = Number(f.precipitation) >= 0.5 ? `${this._num(f.precipitation, Number(f.precipitation) < 10 ? 1 : 0)} mm` : "";
      // the day's forecast as a share of its clear-sky yield; cloud enhancement can exceed it slightly
      const share = pv && pv.clear_wh ? `${Math.min(100, (100 * wh) / pv.clear_wh).toFixed(1)}%` : null;
      const shown = share !== null && bar !== "none";
      return `<div class="day${shown ? ` bar-${bar}" style="--share:${share}` : ""}">
        <span class="d">${esc(label)}</span>
        <ha-icon icon="${W_ICON[f.condition] || "mdi:weather-cloudy"}" style="color:${W_COLOR[f.condition] || "var(--secondary-text-color)"}"></ha-icon>
        <span class="tmp">${f.temperature == null ? "–" : `${Math.round(f.temperature)}°`} <span class="lo">${f.templow == null ? "" : `${Math.round(f.templow)}°`}</span></span>
        <span class="rain">${rain}</span>
        <span class="pv" style="color:${pvColor}">${pv ? `${this._num(wh / 1000, 1)} <small>${t.kwh}</small>` : ""}</span>
      </div>`;
    }).join("");
    const head = `<div id="nx-head" class="slot">${this._head()}</div>`;
    const body = (this._outdated ? `<div class="muted">${t.outdated}</div>` : "")
      + (this._entity ? `<div class="rows ${bar}">${rows}</div>` : `<div class="muted">${this._gone ? esc(this._gone) : t.noWeather}</div>`);
    this.shadowRoot.innerHTML = `<style>
      ha-card { padding: 16px 18px; display: flex; flex-direction: column; gap: 10px; }
      ha-card.nx { border-radius: 20px; border: var(--nx-edge-width, 2px) solid transparent;   /* edge width: set --nx-edge-width in a theme */
        background: linear-gradient(var(--ha-card-background, var(--card-background-color, #fff)), var(--ha-card-background, var(--card-background-color, #fff))) padding-box,
          linear-gradient(135deg, rgba(245,165,36,.55), rgba(127,127,127,.14) 28%, rgba(127,127,127,.14) 72%, rgba(139,92,246,.55)) border-box;
        box-shadow: 0 18px 40px -24px rgba(40,24,80,.35); }
      .slot { display: contents; }
      .head { display: flex; flex-direction: column; }
      .lbl { font-size: 12px; font-weight: 600; letter-spacing: .09em; text-transform: uppercase; color: var(--secondary-text-color); }
      .now { font-size: 44px; font-weight: 500; letter-spacing: -.02em; line-height: 1.1; }
      .hum { font-size: 17px; color: var(--secondary-text-color); }
      .day { display: grid; grid-template-columns: 2.4em 28px 1fr auto auto; align-items: center; gap: 8px; min-height: 44px;
        border-bottom: 1px solid var(--divider-color); font-size: 16px; }
      .day:last-child { border-bottom-color: transparent; }
      .day.bar-line { border-bottom: none; background: linear-gradient(90deg, ${pvColor} var(--share), var(--divider-color) var(--share))
        no-repeat left bottom / 100% 3px; }
      .day.bar-fill { border-bottom-color: transparent; margin: 0 -8px; padding: 0 8px; border-radius: 10px;
        background: linear-gradient(90deg, rgba(242,178,51,.22) var(--share), rgba(127,127,127,.06) var(--share)); }
      .rows.fill { display: flex; flex-direction: column; gap: 6px; }
      .rows.fill .day { border-bottom-color: transparent; }
      .d { color: var(--secondary-text-color); }
      ha-icon { --mdc-icon-size: 24px; display: flex; }
      .lo { color: var(--secondary-text-color); }
      .rain { font-size: 12px; color: #2F80C8; white-space: nowrap; }
      .pv { font-weight: 500; white-space: nowrap; font-variant-numeric: tabular-nums; text-align: right; min-width: 3.6em; }
      .pv small { font-weight: 400; font-size: 11px; }
      .muted { color: var(--secondary-text-color); }
    </style>
    <ha-card class="${c.look === "plain" ? "" : "nx"}">${this._siteName ? `<div class="lbl">${esc(this._siteName)}</div>` : ""}${head}${body}</ha-card>`;
  }
}

if (!customElements.get("noxcast-weather-card")) customElements.define("noxcast-weather-card", NoxcastWeatherCard);
window.customCards = window.customCards || [];
const W_DE = (document.documentElement.lang || "en").startsWith("de");
if (!window.customCards.some((c) => c.type === "noxcast-weather-card")) window.customCards.push({ type: "noxcast-weather-card", name: W_DE ? "Noxcast Wetter" : "Noxcast weather",
  description: W_DE ? "Die nächsten Tage untereinander, mit dem PV-Ertrag, den Noxcast je Tag erwartet"
    : "The coming days one below the other, with the PV yield Noxcast expects per day", preview: true });
