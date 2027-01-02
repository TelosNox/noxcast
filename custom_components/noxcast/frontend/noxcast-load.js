// Noxcast panel section "Load": the learned load profile, the consumers and the forecast by part.
// Plain custom element, no build step. Data comes from the websocket command "noxcast/load".
const { WS_SCHEMA, ask, errorText, esc, escId, hm, kwh, num, smoothPath, tsRows, siteArg } = await import(new URL("./noxcast-common.js" + new URL(import.meta.url).search, import.meta.url).href);

const LOAD_TEXT = {
  de: {
    outdated: "Noxcast wurde aktualisiert – bitte Seite neu laden",
    noLoad: "Die Lastprognose ist nicht eingerichtet. In der Noxcast-Konfiguration den Hausverbrauch-Sensor eintragen und Verbraucher mit eigenem Sensor hinzufügen.",
    notLearned: "Das Lastprofil wird beim nächsten Lernlauf erstellt.",
    restToday: "Last Rest heute", tomorrow: "Last morgen", correction: "Korrektur jetzt", sustained: "Dauerlast", sustainedSince: (h) => `seit ${h}`, days: "Tage im Grundlastprofil",
    backtest: "Rückrechnung", model: "Modell", naive: "7-Tage-Mittel", smaller: (p) => `Fehler ${p} % kleiner als das 7-Tage-Mittel`, larger: (p) => `Fehler ${p} % größer als das 7-Tage-Mittel`, cases: "Fälle",
    forecast: "Prognose nach Anteilen", base: "Grundlast", profile: "Gelerntes Profil (Grundlast: Mittel der letzten 5 Werktage und 2 Wochenendtage; Programme und Sitzungen erwartet)",
    workday: "Werktag", weekend: "Wochenende", consumers: "Verbraucher", timing: "Zeitbindung", sensor: "Sensor",
    perDay: "Ø pro Tag", share: "Anteil", fixed: "fest", flexible: "flexibel", bias: "Bias",
    kinds: { profile: "Profil", program: "Programm", session: "Sitzung", regulated: "geregelt" },
    regulatedInfo: (mode, th, slope, r2, days) => `${mode === "heat" ? "Heizen unter" : "Kühlen über"} ${th} °C: ${slope} kWh je K und Tag · R² ${r2} aus ${days} Tagen`,
    noRelation: "Noch kein Zusammenhang mit der Temperatur erkennbar; zählt mit seinem Profil.",
    events: "Erkannte Geräte (Vorschläge)", evPower: "Leistung", evDuration: "Dauer", evEnergy: "Energie je Lauf",
    evCount: "Läufe", evHours: "Meist um", evNone: "Keine wiederkehrenden Geräteläufe in der Hauslast gefunden.",
    evHelp: (days) => `Aus den 5-Minuten-Werten der letzten ${days} Tage: Stufen von mindestens 500 W über der gleitenden Grundlinie, die mindestens 15 Minuten halten und wiederkehren. Bereits angelegte Verbraucher sind abgezogen. Geräte gleicher Leistung lassen sich nicht unterscheiden; ein Vorschlag lässt sich als Verbraucher mit eigenem Sensor anlegen oder als flexibler Verbraucher mit Leistung und Dauer eintragen. Die Prognose ändert sich dadurch nicht.`,
    programInfo: (perDay, max, kwh, h) => `Ø ${perDay} Läufe/Tag, höchstens ${max} · ${kwh} kWh in ${h} h je Lauf`,
    sessionInfo: (w, span) => `${w} W wenn an${span ? ` · meist an ${span}` : ""}`, noConsumers: "Keine Verbraucher angelegt. Alles zählt als Grundlast.",
    flexNote: "Flexible Verbraucher zählen nur, solange sie laufen; im Profil sind sie deshalb nicht enthalten.",
    help: "Grundlast = Hausverbrauch minus aller Verbraucher, gelernt als Mittel der letzten 5 Werktage und 2 Wochenendtage je Stunde. Ein ungewöhnlicher Werktag wirkt daher etwa eine Woche nach, ein ungewöhnlicher Wochenendtag bis zu zwei Wochenenden. Die Korrektur vergleicht die letzten Stunden mit dem Profil und klingt über die nächsten Stunden auf 1 ab. Liegt dagegen die Untergrenze der Last (das Stundenminimum) seit 3 Stunden, ab 14 Uhr seit 4 Stunden, deutlich über ihrem Profil, gilt der Abstand als Dauerlast (etwa eine Klimaanlage) und wird jeder restlichen Stunde des Tages zugeschlagen; er wird mit jeder Aktualisierung neu gemessen. Die Rückrechnung prognostiziert die letzten 14 Tage um 6, 12 und 18 Uhr mit dem damaligen Wissen und vergleicht den Fehler der Restlast mit einem einfachen 7-Tage-Mittel, beides ohne flexible Verbraucher: Die Prognose lässt sie bewusst weg, sie werden in den Überschuss geplant. Der Bias zeigt, ob die Energie im Mittel stimmt: Ein Gerät, das nur an manchen Tagen läuft, verfehlt der Median der Art „Profil“ ganz; als Programm erfasst, geht es mit seiner Häufigkeit ein.",
    kwh: "kWh", now: "jetzt", today: "heute",
  },
  en: {
    outdated: "Noxcast was updated – please reload the page",
    noLoad: "The load forecast is not set up. Set the house load sensor in the Noxcast configuration and add consumers with their own sensor.",
    notLearned: "The load profile is created by the next learning run.",
    restToday: "Load rest of today", tomorrow: "Load tomorrow", correction: "Correction now", sustained: "Sustained load", sustainedSince: (h) => `since ${h}`, days: "days in the base load profile",
    backtest: "Backtest", model: "Model", naive: "7-day mean", smaller: (p) => `Error ${p} % smaller than the 7-day mean`, larger: (p) => `Error ${p} % larger than the 7-day mean`, cases: "cases",
    forecast: "Forecast by part", base: "Base load", profile: "Learned profile (base load: mean of the last 5 workdays and 2 weekend days; programs and sessions expected)",
    workday: "Workday", weekend: "Weekend", consumers: "Consumers", timing: "Timing", sensor: "Sensor",
    perDay: "Avg per day", share: "Share", fixed: "fixed", flexible: "flexible", bias: "Bias",
    kinds: { profile: "profile", program: "program", session: "session", regulated: "regulated" },
    regulatedInfo: (mode, th, slope, r2, days) => `${mode === "heat" ? "heating below" : "cooling above"} ${th} °C: ${slope} kWh per K and day · R² ${r2} from ${days} days`,
    noRelation: "No relation to the temperature visible yet; counts with its profile.",
    events: "Detected devices (suggestions)", evPower: "Power", evDuration: "Duration", evEnergy: "Energy per run",
    evCount: "Runs", evHours: "Mostly at", evNone: "No recurring device runs found in the house load.",
    evHelp: (days) => `From the 5-minute values of the last ${days} days: steps of at least 500 W above the moving baseline that hold for at least 15 minutes and recur. Configured consumers are subtracted. Devices of equal power cannot be told apart; a suggestion can be added as a consumer with its own sensor or as a flexible consumer with power and duration. The forecast does not change.`,
    programInfo: (perDay, max, kwh, h) => `avg ${perDay} runs/day, at most ${max} · ${kwh} kWh in ${h} h per run`,
    sessionInfo: (w, span) => `${w} W when on${span ? ` · mostly on ${span}` : ""}`, noConsumers: "No consumers added. Everything counts as base load.",
    flexNote: "Flexible consumers only count while they run, so they are not part of the profile.",
    help: "Base load = house load minus all consumers, learned as the mean of the last 5 workdays and 2 weekend days per hour. An unusual workday therefore shows for about a week, an unusual weekend day for up to two weekends. The correction compares the last hours with the profile and decays to 1 over the next hours. If instead the floor of the load (the hourly minimum) has been clearly above its profile for 3 hours, from 2 pm on for 4 hours, the difference counts as a sustained load (air conditioning, say) and is added to every remaining hour; it is measured anew with every update. The backtest forecasts the last 14 days at 6, 12 and 18 o'clock with the knowledge of that moment and compares the error of the remaining load with a simple 7-day mean, both without flexible consumers: the forecast leaves them out on purpose, they are planned into the surplus. The bias shows whether the energy is right on average: the median of the kind \"profile\" misses a device that only runs on some days entirely; set up as a program it counts with its frequency.",
    kwh: "kWh", now: "now", today: "today",
  },
};

const LOAD_COLORS = { light: ["#2F80C8", "#D9772B", "#7B4FC2", "#2E9E5B", "#C2A21C", "#C83A2E"], dark: ["#5AA6E8", "#E08A3C", "#B48CE8", "#4CC77A", "#C9B03A", "#E0574A"] };

class NoxcastLoad extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({ mode: "open" });
  }

  set hass(hass) {
    const first = !this._hass, dark = this._dark;
    this._hass = hass;
    if (first) this._load();
    else if (this._dark !== dark) this._render();
  }

  connectedCallback() { if (this._hass && this._data && Date.now() - this._loaded > 300000) this._load(); }

  get _dark() { return !!(this._hass && this._hass.themes && this._hass.themes.darkMode); }
  get _t() { return LOAD_TEXT[(this._hass.language || "en").slice(0, 2)] || LOAD_TEXT.en; }
  get _lang() { return this._hass.language || "en"; }

  async _load() {
    try {
      // a request lost while the connection is rebuilt never answers: give up after 20 s and try again
      const data = await ask(this._hass, { type: "noxcast/load", ...siteArg(this.site) });
      if (data.v !== WS_SCHEMA) { this._data = null; this._error = this._t.outdated; this._render(); return; }
      this._data = data;
      this._loaded = Date.now();
      this._error = null;
    } catch (err) {
      this._error = errorText(err, this._hass.language);
      clearTimeout(this._retry);                // Noxcast may still be starting after a restart
      this._retry = setTimeout(() => { if (this.isConnected) this._load(); }, 10000);
    }
    this._render();
  }

  _render() {
    const t = this._t, e = this._data && (this._data.entries || [])[0];
    let body;
    if (this._error) body = `<section class="card pad">${esc(this._error)}</section>`;
    else if (!this._data) body = `<div class="pad muted">…</div>`;
    else if (!e) body = `<section class="card pad">${t.noLoad}</section>`;
    else if (!e.profile) body = `<section class="card pad">${t.notLearned}</section>`;
    else body = this._view(e);
    this.shadowRoot.innerHTML = `${this._style()}<div class="stack">${body}</div>`;
  }

  // ------------------------------------------------------------ data helpers

  _dayBounds(offset) {
    const tz = this._data.time_zone, now = new Date(this._data.now * 1000);
    const parts = Object.fromEntries(new Intl.DateTimeFormat("en-US", { timeZone: tz, hourCycle: "h23", year: "numeric", month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit", second: "2-digit" }).formatToParts(now).map((p) => [p.type, p.value]));
    const asUtc = Date.UTC(+parts.year, +parts.month - 1, +parts.day, +parts.hour, +parts.minute, +parts.second);
    const offsetMs = asUtc - Math.floor(now.getTime() / 1000) * 1000;
    const start = (Date.UTC(+parts.year, +parts.month - 1, +parts.day + offset) - offsetMs) / 1000;
    return [start, start + 86400];
  }

  // hourly series of the forecast: [t, base, {consumer: W}, total]
  _hours(e) {
    const fc = e.forecast;
    if (!fc) return [];
    const parts = Object.fromEntries(Object.entries(fc.consumers).map(([sid, s]) => [sid, new Map(tsRows(s, "w"))]));
    return tsRows(fc.base, "w").map(([ts, b]) => {
      const c = Object.fromEntries(Object.entries(parts).map(([sid, m]) => [sid, m.get(ts) || 0]));
      return [ts, b, c, b + Object.values(c).reduce((a, v) => a + v, 0)];
    });
  }

  _sum(hours, a, b, now) {
    let s = 0;
    for (const [ts, , , total] of hours) {
      if (ts + 3600 <= a || ts >= b) continue;
      s += total * (ts < now && now < ts + 3600 ? (ts + 3600 - now) / 3600 : 1);
    }
    return s;
  }

  // ------------------------------------------------------------ views

  _view(e) {
    const t = this._t, now = this._data.now, hours = this._hours(e);
    const [, todayEnd] = this._dayBounds(0), [tomA, tomB] = this._dayBounds(1);
    const bt = e.backtest || {};
    const gain = bt.mae_kwh != null && bt.naive_mae_kwh ? 1 - bt.mae_kwh / bt.naive_mae_kwh : null;
    const figs = [
      [t.restToday, `${this._kwh(this._sum(hours, now, todayEnd, now))} ${t.kwh}`],
      [t.tomorrow, `${this._kwh(this._sum(hours, tomA, tomB, now))} ${t.kwh}`],
      [t.correction, e.forecast ? `× ${this._num(e.forecast.k, 2)}` : "–"],
      ...(e.forecast && e.forecast.sustained > 0 ? [[t.sustained, `+${Math.round(e.forecast.sustained)} W${e.forecast.sustained_since ? ` <span class="muted small">${t.sustainedSince(this._hm(e.forecast.sustained_since))}</span>` : ""}`]] : []),
      [t.days, String(e.profile.days || 0)],
    ].map(([k, v]) => `<div class="fig"><span class="muted small">${k}</span><span class="big">${v}</span></div>`).join("");
    const btFig = bt.mae_kwh == null ? "" : `<div class="fig"><span class="muted small">${t.backtest} (${bt.cases} ${t.cases})</span>
      <span class="big">${this._num(bt.mae_kwh, 2)} <span class="muted small">${t.kwh} ${t.model}</span></span>
      <span class="small muted">${bt.bias_kwh == null ? "" : `${t.bias} ${bt.bias_kwh > 0 ? "+" : ""}${this._num(bt.bias_kwh, 2)} ${t.kwh} · `}${t.naive} ${this._num(bt.naive_mae_kwh, 2)} ${t.kwh}${gain === null ? "" : ` · <b class="${gain >= 0 ? "good" : "bad"}">${(gain >= 0 ? t.smaller : t.larger)(Math.abs(Math.round(gain * 100)))}</b>`}</span></div>`;
    return `
      <section class="card pad"><div class="figs">${figs}${btFig}</div><p class="help">${t.help}</p></section>
      ${hours.length ? `<section class="card pad"><h3>${t.forecast}</h3>${this._stack(e, hours, todayEnd)}</section>` : ""}
      <div class="split">
        <section class="card pad grow"><h3>${t.profile}</h3>${this._profile(e)}</section>
        <section class="card pad grow"><h3>${t.consumers}</h3>${this._consumers(e)}</section>
      </div>
      ${e.events ? `<section class="card pad"><h3>${t.events}</h3>${this._events(e.events)}</section>` : ""}`;
  }

  _color(i) { return (this._dark ? LOAD_COLORS.dark : LOAD_COLORS.light)[i % 6]; }

  _stack(e, hours, todayEnd) {
    const t = this._t, W = 900, H = 220, pad = 34, n = hours.length, bw = (W - pad) / n;
    const max = Math.max(...hours.map((h) => h[3]), 100) * 1.08;
    const y = (v) => H - 18 - (v / max) * (H - 28);
    const step = [100, 200, 250, 500, 1000, 2000, 5000].find((s) => max / s <= 5) || 10000;
    let svg = "";
    for (let v = step; v < max; v += step) svg += `<line x1="${pad}" x2="${W}" y1="${y(v).toFixed(1)}" y2="${y(v).toFixed(1)}" class="rail"></line><text x="${pad - 4}" y="${(y(v) + 3).toFixed(1)}" text-anchor="end" class="ax">${v >= 1000 ? `${v / 1000} k` : v}</text>`;
    const ids = e.consumers.map((c) => c.id);
    hours.forEach(([ts, base, parts, total], i) => {
      const x = pad + i * bw;
      let acc = 0;
      const seg = (v, fill) => { if (v <= 0) return ""; const r = `<rect x="${(x + 1).toFixed(1)}" y="${y(acc + v).toFixed(1)}" width="${(bw - 2).toFixed(1)}" height="${(y(acc) - y(acc + v)).toFixed(1)}" fill="${fill}"></rect>`; acc += v; return r; };
      const title = `${this._hm(ts)}: ${Math.round(total)} W (${t.base} ${Math.round(base)}${ids.filter((id) => parts[id] > 0).map((id) => `, ${esc(e.consumers.find((c) => c.id === id).name)} ${Math.round(parts[id])}`).join("")})`;
      svg += `<g><title>${title}</title>${seg(base, "var(--nx-base)")}${ids.map((id, k) => seg(parts[id] || 0, this._color(k))).join("")}</g>`;
      if (ts === todayEnd) svg += `<line x1="${x.toFixed(1)}" x2="${x.toFixed(1)}" y1="0" y2="${H - 18}" stroke="var(--secondary-text-color)" stroke-dasharray="3 3"></line>`;
      const hour = Number(this._hm(ts).slice(0, 2));
      if (hour % 3 === 0) svg += `<text x="${(x + bw / 2).toFixed(1)}" y="${H - 4}" text-anchor="middle" class="ax">${hour}</text>`;
    });
    const legend = [`<span><i style="background:var(--nx-base)"></i>${t.base}</span>`,
      ...e.consumers.map((c, k) => `<span><i style="background:${this._color(k)}"></i>${esc(c.name)}</span>`)].join("");
    return `<svg viewBox="0 0 ${W} ${H}" role="img" aria-label="${t.forecast}">${svg}</svg><div class="legend">${legend}</div>`;
  }

  _profile(e) {
    const t = this._t, W = 640, H = 200, pad = 34;
    const cells = e.profile.cells || {}, fb = e.profile.fallback || [];
    const val = (arr, h) => (arr && arr[h] != null ? arr[h] : fb[h]);
    // one line per day type: workday and weekend, plus the states of a day-type entity (e.g. home office)
    const dashes = ["", "4 3", "1 3", "8 3 2 3", "2 2"];
    const keys = ["workday", "weekend", ...Object.keys(cells).filter((k) => k !== "workday" && k !== "weekend")];
    const lines = keys.map((k, i) => [t[k] || k, (h) => val(cells[k], h), "var(--nx-base-line)", dashes[i % dashes.length]]);
    e.consumers.forEach((c, k) => {
      // programs and sessions: what their model expects on a workday; a median would miss rare runs
      if (c.timing === "fixed" && c.model && c.model.expected) lines.push([c.name, (h) => c.model.expected[h], this._color(k), ""]);
      else if (c.timing === "fixed" && c.profile) {
        const own = c.profile.cells && c.profile.cells.workday, ownFb = c.profile.fallback || [];
        lines.push([c.name, (h) => (own && own[h] != null ? own[h] : ownFb[h]), this._color(k), ""]);
      }
    });
    const max = Math.max(100, ...lines.flatMap(([, f]) => Array.from({ length: 24 }, (_, h) => f(h) || 0))) * 1.1;
    const x = (h) => pad + (h + 0.5) / 24 * (W - pad), y = (v) => H - 18 - (v / max) * (H - 28);
    const step = [50, 100, 200, 250, 500, 1000, 2000].find((s) => max / s <= 5) || 5000;
    let svg = "";
    for (let v = step; v < max; v += step) svg += `<line x1="${pad}" x2="${W}" y1="${y(v).toFixed(1)}" y2="${y(v).toFixed(1)}" class="rail"></line><text x="${pad - 4}" y="${(y(v) + 3).toFixed(1)}" text-anchor="end" class="ax">${v}</text>`;
    for (let h = 0; h < 24; h += 3) svg += `<text x="${x(h).toFixed(1)}" y="${H - 4}" text-anchor="middle" class="ax">${h}</text>`;
    for (const [name, f, color, dash] of lines) {
      const pts = Array.from({ length: 24 }, (_, h) => f(h)).map((v, h) => (v == null ? null : [x(h), y(v)])).filter(Boolean);
      if (pts.length) svg += `<path d="${smoothPath(pts)}" fill="none" stroke="${color}" stroke-width="2" stroke-linejoin="round"${dash ? ` stroke-dasharray="${dash}"` : ""}><title>${esc(name)}</title></path>`;
    }
    const legend = lines.map(([name, , color, dash]) => `<span><i class="ln" style="border-top:2px ${dash ? "dashed" : "solid"} ${color}"></i>${esc(name)}</span>`).join("");
    const hasFlex = e.consumers.some((c) => c.timing === "flexible");
    return `<svg viewBox="0 0 ${W} ${H}" role="img" aria-label="${t.profile}">${svg}</svg><div class="legend">${legend}</div>${hasFlex ? `<p class="help">${t.flexNote}</p>` : ""}`;
  }

  _consumers(e) {
    const t = this._t;
    if (!e.consumers.length) return `<p class="muted">${t.noConsumers}</p>`;
    const daily = (p) => (p ? (p.fallback || []).reduce((a, v) => a + (v || 0), 0) : 0);
    // programs and sessions: expected energy per day from their model (5 workdays, 2 weekend days)
    const week = (o) => ((o.workday || 0) * 5 + (o.weekend || 0) * 2) / 7;
    const expected = (c) => {
      const m = c.model;
      if (c.timing !== "fixed" || !m) return daily(c.profile);
      if (c.kind === "program") return week(m.per_day) * m.energy_wh;
      if (c.kind === "session") return week(Object.fromEntries(Object.entries(m.p_on).map(([k, v]) => [k, v.reduce((a, x) => a + (x || 0), 0)]))) * m.power;
      return daily(c.profile);
    };
    const base = daily(e.profile);
    const rows = e.consumers.map((c, k) => [c, expected(c), k]);
    const total = base + rows.reduce((a, [, d]) => a + d, 0);
    const pct = (v) => (total > 0 ? `${Math.round((v / total) * 100)} %` : "–");
    return `<table><thead><tr><th></th><th>${t.timing}</th><th class="num">${t.perDay}</th><th class="num">${t.share}</th></tr></thead><tbody>
      <tr><td><i class="dot" style="background:var(--nx-base)"></i>${t.base}</td><td></td><td class="num">${this._kwh(base)} ${t.kwh}</td><td class="num">${pct(base)}</td></tr>
      ${rows.map(([c, d, k]) => `<tr><td><i class="dot" style="background:${this._color(k)}"></i>${esc(c.name)}<div class="muted small mono">${escId(c.sensor || "")}</div></td>
        <td>${t[c.timing] || c.timing}${c.timing === "fixed" ? ` · ${t.kinds[c.kind] || c.kind}` : ""}${this._modelInfo(c)}</td><td class="num">${this._kwh(d)} ${t.kwh}</td><td class="num">${pct(d)}</td></tr>`).join("")}
    </tbody></table>`;
  }

  _modelInfo(c) {
    const t = this._t, m = c.model;
    if (c.timing === "fixed" && c.kind === "regulated") {
      return `<div class="muted small">${m ? t.regulatedInfo(m.mode, this._num(m.threshold, 1), this._num(m.slope_wh / 1000, 2), this._num(m.r2, 2), m.days) : t.noRelation}</div>`;
    }
    if (c.timing !== "fixed" || !m) return "";
    if (c.kind === "program") {
      const perDay = ((m.per_day.workday || 0) * 5 + (m.per_day.weekend || 0) * 2) / 7;
      return `<div class="muted small">${t.programInfo(this._num(perDay, 1), Math.max(m.runs_max.workday || 0, m.runs_max.weekend || 0), this._kwh(m.energy_wh), m.hours)}</div>`;
    }
    const on = (m.p_on.workday || []).map((p, h) => [p || 0, h]).filter(([p]) => p >= 0.5).map(([, h]) => h);
    const span = on.length ? `${on[0]}–${on[on.length - 1] + 1} h` : "";
    return `<div class="muted small">${t.sessionInfo(Math.round(m.power), span)}</div>`;
  }

  _events(evs) {
    const t = this._t;
    if (!evs.groups.length) return `<p class="muted">${t.evNone}</p><p class="help">${t.evHelp(Math.round(evs.days))}</p>`;
    const max = Math.max(...evs.groups.map((g) => g.power_w));
    const rows = evs.groups.map((g) => `<tr>
      <td class="num"><span class="evbar"><i style="width:${(g.power_w / max * 100).toFixed(0)}%"></i></span>${this._num(g.power_w / 1000, 1)} kW</td>
      <td class="num">${g.minutes < 90 ? `${g.minutes} min` : `${this._num(g.minutes / 60, 1)} h`}</td>
      <td class="num">${this._kwh(g.energy_wh)} ${t.kwh}</td><td class="num">${g.count}×</td>
      <td class="num">${g.hours.q1 === g.hours.q3 ? `${g.hours.q1} h` : `${g.hours.q1}–${g.hours.q3 + 1} h`}</td></tr>`).join("");
    return `<table><thead><tr><th class="num">${t.evPower}</th><th class="num">${t.evDuration}</th><th class="num">${t.evEnergy}</th>
      <th class="num">${t.evCount}</th><th class="num">${t.evHours}</th></tr></thead><tbody>${rows}</tbody></table>
      <p class="help">${t.evHelp(Math.round(evs.days))}</p>`;
  }

  // ------------------------------------------------------------ formatting

  _num(v, d) { return num(v, this._lang, d); }
  _kwh(wh) { return kwh(wh, this._lang); }
  _hm(ts) { return hm(ts, this._lang, this._data.time_zone, { hourCycle: "h23" }); }

  _style() {
    const d = this._dark;
    return `<style>
      :host { display: block; --nx-base: ${d ? "rgba(255,255,255,.28)" : "rgba(0,0,0,.22)"}; --nx-base-line: ${d ? "#D6DADF" : "#4F5964"};
        --nx-rail: ${d ? "rgba(255,255,255,.08)" : "rgba(0,0,0,.07)"}; }
      .stack { display: flex; flex-direction: column; gap: 16px; }
      .split { display: flex; gap: 16px; flex-wrap: wrap; align-items: flex-start; }
      .grow { flex: 1 1 380px; min-width: 0; }
      .card { background: var(--card-background-color); border-radius: var(--ha-card-border-radius, 12px);
        box-shadow: var(--ha-card-box-shadow, none); border: 1px solid var(--divider-color); }
      .pad { padding: 16px; }
      h3 { margin: 0 0 8px; font-size: 15px; font-weight: 500; }
      .muted { color: var(--secondary-text-color); } .small { font-size: 12px; } .mono { font-family: var(--code-font-family, monospace); }
      .help { color: var(--secondary-text-color); font-size: 12px; margin: 12px 0 0; line-height: 1.45; }
      .figs { display: flex; flex-wrap: wrap; gap: 12px 32px; }
      .fig { display: flex; flex-direction: column; gap: 2px; }
      .big { font-size: 22px; font-weight: 500; font-variant-numeric: tabular-nums; }
      .good { color: ${d ? "#4CC77A" : "#2E9E5B"}; } .bad { color: ${d ? "#E0574A" : "#C83A2E"}; }
      svg { display: block; width: 100%; height: auto; }
      .ax { font-size: 10px; fill: var(--secondary-text-color); }
      .rail { stroke: var(--nx-rail); }
      .legend { display: flex; flex-wrap: wrap; gap: 4px 14px; font-size: 12px; color: var(--secondary-text-color); margin-top: 6px; }
      .legend span { display: inline-flex; align-items: center; gap: 5px; }
      .legend i { display: inline-block; width: 12px; height: 10px; border-radius: 2px; } .legend i.ln { height: 0; width: 16px; border-radius: 0; }
      table { width: 100%; border-collapse: collapse; font-size: 13px; }
      th { text-align: left; font-weight: 500; color: var(--secondary-text-color); font-size: 12px; padding: 4px 6px; }
      td { padding: 6px; border-top: 1px solid var(--divider-color); vertical-align: top; }
      .num { text-align: right; font-variant-numeric: tabular-nums; white-space: nowrap; }
      .evbar { display: inline-block; width: 60px; height: 6px; border-radius: 3px; margin-right: 8px; vertical-align: middle;
        background: var(--nx-rail); overflow: hidden; }
      .evbar i { display: block; height: 100%; border-radius: 3px; background: linear-gradient(90deg, #F5A524, #FF6A3D, #8B5CF6); }
      .dot { display: inline-block; width: 10px; height: 10px; border-radius: 2px; margin-right: 6px; }
    </style>`;
  }
}

if (!customElements.get("noxcast-load")) customElements.define("noxcast-load", NoxcastLoad);
