// Noxcast panel section "Diagnostics": data quality of every sensor Noxcast reads, learning runs,
// weather source, archive and excluded periods. Answers "why does it not learn?" without logs.
// Plain custom element, no build step. Data comes from the websocket command "noxcast/diagnostics".
const { WS_SCHEMA, ask, errorText, esc, escId, siteArg } = await import(new URL("./noxcast-common.js" + new URL(import.meta.url).search, import.meta.url).href);

const DIAG_TEXT = {
  de: {
    outdated: "Noxcast wurde aktualisiert – bitte Seite neu laden",
    adminOnly: "Die Diagnose können nur Administratoren sehen.",
    ok: "Alles in Ordnung", problems: "Hinweise", version: "Version", versionSub: "installiert", weather: "Wetterquelle", learning: "Letzter Lernlauf", learnTook: "Lernen", backtestTook: "Rückrechnung", archive: "Prognose-Archiv", fine: "5-Minuten-Archiv", fineSub: "je Sensor, für schärfere Schatten, max. 3 Jahre",
    lowCloud: "Regel für tiefe Wolken", lowOn: "an", lowOff: "aus",
    lowWait: (n, of) => `Noch zu wenig Tage für ein Urteil: ${n} von ${of}.`,
    lowVerdict: (without, withRule, days, worse) => `Fehler der Einstrahlung ohne Regel ${without}, mit Regel ${withRule} (${days} Tage, neuere zählen mehr). Dass die Regel hier schadet, ist zu ${worse} sicher; ausgeschaltet wird sie ab 90 %, wieder eingeschaltet unter 50 %.`,
    lowKept: "Das letzte Urteil gilt weiter.",
    lowNoSat: "Ohne Satellitenstrahlung (Optionen) gibt es kein neues Urteil.",
    lowHelp: "Die Regel: Bei mehr als 60 % tiefen Wolken senkt Noxcast in der dunklen Jahreszeit die Strahlung, je dichter die Decke, desto mehr, bis auf höchstens 30 % der Klarhimmel-Strahlung bei 100 %. Jeder Lernlauf prüft mit dem Satelliten, ob das an deinem Standort hilft, und schaltet die Regel aus, wenn sie klar schadet.",
    sensors: "Sensoren", arrays: "Gelernte Gruppen", exclusions: "Ausgeschlossene Zeiträume", none: "keine", include: "Wieder einbeziehen",
    includeAsk: "Diesen Zeitraum wieder beim Lernen einbeziehen? Danach wird neu gelernt, das dauert einige Minuten.",
    included: "Wieder einbezogen. Neu gelernt wird im Hintergrund; „Aktualisieren“ zeigt den neuen Lernlauf.",
    entity: "Entität", role: "Rolle", state: "Zustand", stats: "Statistik", coverage: "Abdeckung", since: "seit",
    days: "Tage", complete: "vollständig", hours: "Stunden", samples: "Stunden gelernt", mapCoverage: "Karte", efficiency: "Wirkungsgrad",
    checkArray: "Passt nicht zur Konfiguration – unter „Gelerntes“ an der Gruppe prüfen",
    ago: "vor", min: "min", h: "h", never: "noch nie", refresh: "Aktualisieren",
    help: "Abdeckung = Anteil der Stunden der letzten {days} Tage mit Langzeitstatistik. Unter 90 % lernt Noxcast mit Lücken; ohne Statistik (state_class fehlt) gar nicht.",
    roles: { pv: "PV-Leistung", house_load: "Hausverbrauch", consumer_power: "Verbraucher Leistung",
      consumer_energy: "Verbraucher Energie", remaining_time: "Restlaufzeit", elapsed_time: "Laufzeit", battery_soc: "Akku Ladestand",
      battery_max: "Akku Ladegrenze", battery_min: "Akku Entladegrenze" },
    issues: { missing: "existiert nicht", unavailable: "ist nicht verfügbar", noStats: "hat keine Langzeitstatistik (state_class fehlt?)",
      lowCoverage: "Statistik nur zu {p} vorhanden", learnError: "Lernlauf fehlgeschlagen: {e}", archiveError: "Archiv {n}: {e}",
      weatherStale: "Wetterprognose seit {t} nicht aktualisiert", noLearning: "Noch kein Lernlauf",
      arrayHints: "{n}: Die Messwerte passen nicht zur Konfiguration. Unter „Gelerntes“ an der Gruppe steht, was zu prüfen ist." },
  },
  en: {
    outdated: "Noxcast was updated – please reload the page",
    adminOnly: "Only administrators can see the diagnostics.",
    ok: "All good", problems: "Notes", version: "Version", versionSub: "installed", weather: "Weather source", learning: "Last learning run", learnTook: "Learning", backtestTook: "Backtest", archive: "Forecast archive", fine: "5-minute archive", fineSub: "per sensor, for sharper shading, at most 3 years",
    lowCloud: "Rule for low cloud", lowOn: "on", lowOff: "off",
    lowWait: (n, of) => `Too few days for a verdict yet: ${n} of ${of}.`,
    lowVerdict: (without, withRule, days, worse) => `Irradiance error without the rule ${without}, with it ${withRule} (${days} days, newer ones count more). That the rule does harm here is ${worse} certain; it is switched off from 90 % and on again below 50 %.`,
    lowKept: "The last verdict still holds.",
    lowNoSat: "Without satellite irradiance (options) there is no new verdict.",
    lowHelp: "The rule: with more than 60 % low cloud Noxcast lowers the irradiance in the dark season, the denser the deck, the more, down to at most 30 % of the clear-sky irradiance at 100 %. Every learning run checks with the satellite whether this helps at your place, and switches the rule off where it clearly does harm.",
    sensors: "Sensors", arrays: "Learned arrays", exclusions: "Excluded periods", none: "none", include: "Include again",
    includeAsk: "Include this period in learning again? Noxcast then learns again, which takes a few minutes.",
    included: "Included again. Learning runs in the background; “Refresh” shows the new run.",
    entity: "Entity", role: "Role", state: "State", stats: "Statistics", coverage: "Coverage", since: "since",
    days: "days", complete: "complete", hours: "hours", samples: "hours learned", mapCoverage: "Map", efficiency: "Efficiency",
    checkArray: "Does not fit the configuration – check the array under “Learned”",
    ago: "", min: "min ago", h: "h ago", never: "never", refresh: "Refresh",
    help: "Coverage = share of the hours of the last {days} days with long-term statistics. Below 90 % Noxcast learns with gaps; without statistics (missing state_class) not at all.",
    roles: { pv: "PV power", house_load: "House load", consumer_power: "Consumer power",
      consumer_energy: "Consumer energy", remaining_time: "Remaining time", elapsed_time: "Elapsed time", battery_soc: "Battery level",
      battery_max: "Battery upper limit", battery_min: "Battery lower limit" },
    issues: { missing: "does not exist", unavailable: "is unavailable", noStats: "has no long-term statistics (missing state_class?)",
      lowCoverage: "statistics only for {p} of the hours", learnError: "Learning failed: {e}", archiveError: "Archive {n}: {e}",
      weatherStale: "Weather forecast not updated for {t}", noLearning: "No learning run yet",
      arrayHints: "{n}: the measurements do not fit the configuration. The array under “Learned” shows what to check." },
  },
};

const STAT_ROLES = new Set(["pv", "house_load", "consumer_power", "consumer_energy", "battery_soc"]);

class NoxcastDiagnostics extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({ mode: "open" });
    this.shadowRoot.addEventListener("click", (ev) => {
      const path = ev.composedPath();
      const inc = path.find((n) => n.dataset && n.dataset.include);
      if (inc) this._include(inc.dataset.start, inc.dataset.end);
      else if (path.some((n) => n.dataset && n.dataset.refresh)) this._load();
    });
  }

  set hass(hass) {
    const first = !this._hass;
    this._hass = hass;
    if (first) this._load();
  }

  connectedCallback() { if (this._hass && this._data) this._load(); }

  get _dark() { return !!(this._hass && this._hass.themes && this._hass.themes.darkMode); }
  get _t() { return DIAG_TEXT[(this._hass.language || "en").slice(0, 2)] || DIAG_TEXT.en; }
  get _lang() { return this._hass.language || "en"; }

  // take an excluded period back into learning; the server relearns in the background
  async _include(start, end) {
    if (!confirm(this._t.includeAsk)) return;
    try {
      await ask(this._hass, { type: "noxcast/remove_exclusion", ...siteArg(this.site), start, end });
      this._notice = this._t.included;
    } catch (err) {
      this._notice = String((err && err.message) || err);
    }
    this._load();
  }

  async _load() {
    try {
      // a request lost while the connection is rebuilt never answers: give up after 20 s and try again
      const data = await ask(this._hass, { type: "noxcast/diagnostics", ...siteArg(this.site) });
      if (data.v !== WS_SCHEMA) { this._data = null; this._error = this._t.outdated; this._render(); return; }
      this._data = data;
      this._error = null;
    } catch (err) {
      if (err && err.code === "unauthorized") { this._data = null; this._error = this._t.adminOnly; this._render(); return; }
      this._error = errorText(err, this._hass.language);
      clearTimeout(this._retry);                // Noxcast may still be starting after a restart
      this._retry = setTimeout(() => { if (this.isConnected) this._load(); }, 10000);
    }
    this._render();
  }

  _issues(e) {
    const t = this._t.issues, out = [];
    for (const s of e.sensors) {
      const name = `<span class="mono">${escId(s.entity_id)}</span>`;
      if (s.state === null) out.push(["bad", `${name} ${t.missing}`]);
      else if (s.state === "unavailable") out.push(["warn", `${name} ${t.unavailable}`]);
      if (STAT_ROLES.has(s.role) && s.state !== null) {
        if (!s.statistics) out.push(["bad", `${name} ${t.noStats}`]);
        else if (s.coverage !== null && s.coverage < 0.9) out.push(["warn", `${name}: ${t.lowCoverage.replace("{p}", this._pct(s.coverage))}`]);
      }
    }
    if (!e.learning.last) out.push(["warn", t.noLearning]);
    if (e.learning.error) out.push(["bad", t.learnError.replace("{e}", esc(e.learning.error))]);
    for (const [n, err] of Object.entries(e.learning.archive_errors || {})) out.push(["warn", t.archiveError.replace("{n}", n).replace("{e}", esc(err))]);
    for (const a of e.arrays || []) if ((a.hints || []).length) out.push(["warn", t.arrayHints.replace("{n}", esc(a.name))]);
    if (e.weather.updated && Date.now() - Date.parse(e.weather.updated) > 2 * 3600000) out.push(["warn", t.weatherStale.replace("{t}", this._ago(e.weather.updated))]);
    return out;
  }

  _render() {
    const t = this._t;
    let body;
    if (this._error) body = `<section class="card pad">${esc(this._error)}</section>`;
    else if (!this._data) body = `<div class="pad muted">…</div>`;
    else body = this._data.entries.map((e) => this._entry(e)).join("");
    this.shadowRoot.innerHTML = `${this._style()}<div class="stack">
      <div class="bar"><button class="chip" data-refresh="1">${t.refresh}</button></div>${body}</div>`;
  }

  // a sensor state as Home Assistant shows it, without the trailing zeros of a raw "0.0 W"; whole watts
  // and percent are enough to see that a sensor works, kW and kWh keep two decimals
  _state(s) {
    if (s.state === null) return "–";
    const v = Number(s.state), unit = s.unit || "";
    if (s.state === "" || !Number.isFinite(v)) return `${esc(s.state)} ${esc(unit)}`;
    const digits = /^(w|%|wh)$/i.test(unit) ? 0 : 2;
    return `${v.toLocaleString(this._lang, { maximumFractionDigits: digits })} ${esc(unit)}`;
  }

  // whether the rule for closed low cloud helps at this place (lowcloud.judge); nothing before the first learning run
  _lowCloud(v) {
    if (!v) return "";
    const t = this._t, pct = (x) => `${(x * 100).toLocaleString(this._lang, { minimumFractionDigits: 1, maximumFractionDigits: 1 })} %`;
    const why = (v.worse === null ? t.lowWait(v.days, v.needed) + (v.active ? "" : ` ${t.lowKept}`) : t.lowVerdict(pct(v.without), pct(v.with), v.days, this._pct(v.worse))) + (v.satellite ? "" : ` ${t.lowNoSat}`);
    return `<section class="card pad"><h3>${t.lowCloud}: ${v.active ? t.lowOn : t.lowOff}</h3><p>${why}</p><p class="help">${t.lowHelp}</p></section>`;
  }

  _entry(e) {
    const t = this._t, issues = this._issues(e);
    const tiles = [
      [t.weather, e.weather.updated ? this._ago(e.weather.updated) : t.never, `Open-Meteo ${esc((e.weather.models || []).join(" + "))} · ${e.weather.hours} ${t.hours}`],
      [t.learning, e.learning.last ? this._ago(e.learning.last) : t.never, e.learning.last ? this._learningSub(e.learning) : ""],
      [t.archive, `${e.archive.days} ${t.days}`, `${e.archive.complete} ${t.complete}`],
      [t.fine, `${(e.fine || {}).days || 0} ${t.days}`, t.fineSub],
      ...(this._data.version ? [[t.version, esc(this._data.version), t.versionSub]] : []),
    ].map(([k, v, sub]) => `<div class="fig"><span class="muted small">${k}</span><span class="big">${v}</span><span class="muted small">${sub}</span></div>`).join("");
    const list = issues.length
      ? `<ul class="issues">${issues.map(([lvl, text]) => `<li class="${lvl}"><span class="dot"></span><span>${text}</span></li>`).join("")}</ul>`
      : `<p class="okline"><span class="dot ok"></span>${t.ok}</p>`;
    const owners = [...new Set(e.sensors.map((s) => s.owner))];
    const rows = owners.map((o) => `<tr class="group"><td colspan="5">${esc(o)}</td></tr>${e.sensors.filter((s) => s.owner === o).map((s) => `
      <tr><td><span class="mono">${escId(s.entity_id)}</span><div class="muted small">${t.roles[s.role] || s.role}</div></td>
        <td class="num">${this._state(s)}</td>
        <td class="muted small">${esc(s.state_class || "")}</td>
        <td>${STAT_ROLES.has(s.role) ? (s.statistics ? this._meter(s.coverage) : `<span class="bad">✕</span>`) : ""}</td>
        <td class="muted small">${s.first ? `${t.since} ${this._d(s.first)}` : ""}</td></tr>`).join("")}`).join("");
    const arrays = e.arrays.map((a) => `<tr><td>${esc(a.name)}</td><td class="num">${(a.samples || 0).toLocaleString(this._lang)}</td>
      <td class="num">${a.coverage === null ? "–" : this._pct(a.coverage)}</td><td class="num${(a.hints || []).length ? " bad" : ""}"${(a.hints || []).length ? ` title="${esc(t.checkArray)}"` : ""}>${a.efficiency === null ? "–" : this._pct(a.efficiency)}${(a.hints || []).length ? " ⚠" : ""}</td></tr>`).join("");
    const excl = e.exclusions.length
      ? `<ul class="plain">${e.exclusions.map((x) => `<li>${this._d(x.start)} – ${this._d(new Date(Date.parse(x.end) - 1000).toISOString())}${x.note ? ` · <span class="muted">${esc(x.note)}</span>` : ""}
        <button class="incl" data-include="1" data-start="${esc(x.start)}" data-end="${esc(x.end)}">${t.include}</button></li>`).join("")}</ul>`
      : `<p class="muted">${t.none}</p>`;
    const notice = this._notice ? `<p class="muted small">${esc(this._notice)}</p>` : "";
    return `
      <section class="card pad"><div class="figs">${tiles}</div></section>
      <section class="card pad"><h3>${t.problems}</h3>${list}</section>
      ${this._lowCloud(e.low_cloud)}
      <section class="card pad"><h3>${t.sensors}</h3>
        <table><thead><tr><th>${t.entity}</th><th class="num">${t.state}</th><th></th><th>${t.coverage}</th><th></th></tr></thead><tbody>${rows}</tbody></table>
        <p class="help">${t.help.replace("{days}", this._data.days)}</p></section>
      <div class="split">
        <section class="card pad grow"><h3>${t.arrays}</h3><table><thead><tr><th></th><th class="num">${t.samples}</th><th class="num">${t.mapCoverage}</th><th class="num">${t.efficiency}</th></tr></thead><tbody>${arrays}</tbody></table></section>
        <section class="card pad grow"><h3>${t.exclusions}</h3>${excl}${notice}</section>
      </div>`;
  }

  _meter(v) {
    if (v === null || v === undefined) return "";
    const c = v >= 0.9 ? "var(--nx-good)" : v >= 0.5 ? "var(--nx-warn)" : "var(--nx-bad)";
    return `<span class="meterwrap"><span class="meter"><span style="width:${Math.min(100, v * 100).toFixed(0)}%;background:${c}"></span></span>${this._pct(v)}</span>`;
  }

  _pct(v) { return `${Math.round(v * 100)} %`; }
  _d(iso) { return new Date(iso).toLocaleDateString(this._lang, { timeZone: this._data.time_zone }); }
  // when, and how long the last run took on this machine
  _learningSub(l) {
    const t = this._t, parts = [this._dt(l.last)];
    if (l.seconds != null) parts.push(`${t.learnTook} ${this._secs(l.seconds)}`);
    if (l.backtest_seconds != null) parts.push(`${t.backtestTook} ${this._secs(l.backtest_seconds)}`);
    return parts.join(" · ");
  }

  _secs(s) {
    if (s >= 60) return `${Math.floor(s / 60)} min ${Math.round(s % 60)} s`;
    return `${s.toLocaleString(this._lang, { maximumFractionDigits: s < 10 ? 1 : 0 })} s`;
  }

  _dt(iso) { return new Date(iso).toLocaleString(this._lang, { timeZone: this._data.time_zone, dateStyle: "short", timeStyle: "short" }); }
  _ago(iso) {
    const t = this._t, m = Math.max(0, Math.round((Date.now() - Date.parse(iso)) / 60000));
    return m < 120 ? `${t.ago} ${m} ${t.min}`.trim() : `${t.ago} ${Math.round(m / 60)} ${t.h}`.trim();
  }

  _style() {
    const d = this._dark;
    return `<style>
      :host { display: block; --nx-good: ${d ? "#4CC77A" : "#2E9E5B"}; --nx-warn: ${d ? "#E0A43C" : "#C98A12"}; --nx-bad: ${d ? "#E0574A" : "#C83A2E"};
        --nx-empty: ${d ? "rgba(255,255,255,.08)" : "rgba(0,0,0,.06)"}; }
      .stack { display: flex; flex-direction: column; gap: 16px; }
      .bar { display: flex; justify-content: flex-end; }
      .split { display: flex; gap: 16px; flex-wrap: wrap; align-items: flex-start; }
      .grow { flex: 1 1 380px; min-width: 0; }
      .card { background: var(--card-background-color); border-radius: var(--ha-card-border-radius, 12px);
        box-shadow: var(--ha-card-box-shadow, none); border: 1px solid var(--divider-color); overflow-x: auto; }
      .pad { padding: 16px; }
      h3 { margin: 0 0 8px; font-size: 15px; font-weight: 500; }
      .muted { color: var(--secondary-text-color); } .small { font-size: 12px; } .mono { font-family: var(--code-font-family, monospace); font-size: 12px; }
      .help { color: var(--secondary-text-color); font-size: 12px; margin: 12px 0 0; line-height: 1.45; }
      .figs { display: flex; flex-wrap: wrap; gap: 12px 40px; }
      .fig { display: flex; flex-direction: column; gap: 2px; }
      .big { font-size: 20px; font-weight: 500; }
      .chip { border: 1px solid var(--divider-color); background: none; color: var(--primary-text-color); border-radius: 16px;
        padding: 4px 12px; font: inherit; font-size: 13px; cursor: pointer; }
      .issues { list-style: none; margin: 0; padding: 0; display: flex; flex-direction: column; gap: 6px; font-size: 13px; }
      .issues li { display: flex; gap: 8px; align-items: baseline; }
      .dot { width: 8px; height: 8px; border-radius: 50%; display: inline-block; flex: none; background: var(--nx-warn); }
      .issues .bad .dot { background: var(--nx-bad); } .dot.ok { background: var(--nx-good); }
      .okline { margin: 0; display: flex; gap: 8px; align-items: center; font-size: 13px; }
      .bad { color: var(--nx-bad); }
      table { width: 100%; border-collapse: collapse; font-size: 13px; }
      th { text-align: left; font-weight: 500; color: var(--secondary-text-color); font-size: 12px; padding: 4px 6px; }
      td { padding: 6px; border-top: 1px solid var(--divider-color); vertical-align: top; }
      tr.group td { font-weight: 500; padding-top: 12px; border-top: none; }
      .num { text-align: right; font-variant-numeric: tabular-nums; white-space: nowrap; }
      .meterwrap { display: inline-flex; align-items: center; gap: 6px; font-size: 12px; white-space: nowrap; }
      .meter { width: 70px; height: 6px; border-radius: 3px; background: var(--nx-empty); overflow: hidden; display: inline-block; }
      .meter span { display: block; height: 100%; }
      .plain { margin: 0; padding-left: 18px; font-size: 13px; }
      .plain li { margin: 2px 0; }
      .incl { margin-left: 8px; background: none; border: 1px solid var(--divider-color); border-radius: 6px; padding: 2px 8px;
        color: var(--primary-color); font: inherit; font-size: 12px; cursor: pointer; }
    </style>`;
  }
}

if (!customElements.get("noxcast-diagnostics")) customElements.define("noxcast-diagnostics", NoxcastDiagnostics);
