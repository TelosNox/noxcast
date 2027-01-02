// Noxcast panel section "Day": one day in detail. The groups stacked, forecast against expectation
// and actual, the weather of each hour, and for a chosen hour how its forecast comes about.
// Plain custom element, no build step. Data comes from the websocket command "noxcast/day".
const { WS_SCHEMA, ask, errorText, esc, hm, hourCurve, hourStops, kwh, num, smooth, smoothPath, tsRows, siteArg } = await import(new URL("./noxcast-common.js" + new URL(import.meta.url).search, import.meta.url).href);

const DAY_TEXT = {
  de: {
    outdated: "Noxcast wurde aktualisiert – bitte Seite neu laden",
    today: "Heute", yesterday: "Gestern", tomorrow: "Morgen", prev: "Tag zurück", next: "Tag vor",
    noValues: "Messwerte fehlen", dayAhead: "Prognose Vortag", first: "Erste Prognose", expected: "Erwartung", actual: "Ist", forecast: "Prognose",
    held: "Prognose laufend", deviation: "Abweichung", peak: "Spitze", band: "Spanne P10–P90", now: "jetzt",
    groups: "Gruppen", share: "Anteil", correction: "Korrektur",
    devHint: (kwh, pct) => `${kwh} kWh daneben, ${pct} % des Ertrags bei klarem Himmel. Die Farbe richtet sich danach, nicht nach der Richtung: ab 10 % gelb, ab 25 % rot.`, noData: "Für diesen Tag liegen keine Daten vor.",
    chart: "Tagesverlauf", weather: "Wetter", clearness: "Klarheit", lowered: (v) => `tiefe Wolken, Wettermodelle: ${v} %`, effects: "Effekte", shade: "Schatten", refl: "Reflexion",
    waterfall: "Wie die Stunde zustande kommt", all: "Alle", hourHint: "Stunde im Diagramm anklicken",
    waterfallDay: "Wie der Tag zustande kommt", wholeDay: "Ganzer Tag", soFar: "Ist bis jetzt",
    measuredUntil: (hm) => `Gemessen bis ${hm}`, restExpected: "Rest erwartet", noDaySteps: "Für diesen Tag gibt es keine Herleitung.",
    steps: { clear: "Klarer Himmel", clouds: "Wolken", shade: "Schatten", reflection: "Reflexion", direction: "Richtung", heat: "Wärme", snow: "Schnee", limit: "Grenze",
      result: "Prognose", first: "Erste Prognose", dayAhead: "Prognose Vortag", latest: "Prognose aktuell", replay: "Modell heute",
      weather: "Neuere Daten", corr: "Korrektur heute", measured: "Gemessene Stunden", expected: "Erwartung", actual: "Ist",
      devWeather: "Wetter gemessen", devShade: "Schatten verfehlt", devLimit: "Begrenzt", devModel: "Modell", devOpen: "Nicht aufgeteilt" },
    devHelp: {
      devWeather: "Wie viel klarer oder trüber der Himmel laut Satellit war als vorhergesagt: das Modell auf der gemessenen Einstrahlung gegen die Prognose.",
      devShade: "Wie weit das Ist in Stunden hinter gelernter Abschattung (sie nimmt mindestens 10 % des Lichts) vom Modell auf der gemessenen Einstrahlung abwich: ein Hinweis auf die Schattenkarte.",
      devLimit: "Was in Stunden mit vollem Akku, Ladegrenze oder fester Leistungsgrenze nicht ankam: dort zeigt das Ist nicht, was die Sonne gebracht hätte.",
      devModel: "Die übrige Abweichung des Ist vom Modell auf der gemessenen Einstrahlung: Wirkungsgrad, Himmelssicht, Temperatur oder Schatten, der noch nicht gelernt ist.",
      devOpen: "Stunden ohne Satellitenwerte oder ohne Messwert: ihre Abweichung ist nicht aufgeteilt.",
    },
    dayHelp: {
      weather: "Was neuere Wetterdaten, der Lernlauf der Nacht oder geänderte Einstellungen an der Prognose des Tages geändert haben.",
      corr: "Die Korrektur aus den gemessenen Stunden von heute, angewandt auf die Stunden, die noch kommen.",
      measured: "Wie weit das Ist der vergangenen Stunden von ihrer aktuellen Prognose abwich.",
    },
    stepHelp: {
      clear: (eff) => `Was die Gruppe bei wolkenlosem Himmel liefern würde, mit dem gelernten Wirkungsgrad von ${eff}.`,
      clouds: "Der Unterschied durch die Einstrahlung der Wetterquelle gegenüber klarem Himmel.",
      lowCloud: "Bei mehr als 60 % tiefen Wolken senkt Noxcast in der dunklen Jahreszeit die Strahlung, weil die Wettermodelle dort zu viel Licht melden: je dichter die Decke, desto mehr, bis auf höchstens 30 % der Klarhimmel-Strahlung bei 100 %.",
      shade: "Direktlicht, das die gelernte Schattenkarte für diese Sonnenposition abhält.",
      reflection: "Zusätzliches Licht von beschienenen Flächen in der Umgebung.",
      direction: "Was die Richtungsfaktoren an Geometrie- und Modellfehlern ausgleichen.",
      heat: "Leistungsverlust oder -gewinn durch die Zelltemperatur bei der vorhergesagten Lufttemperatur.",
      snow: "Was Schnee auf den Modulen abhält: An einem Tag mit mindestens 1 cm Schnee sind die Module ab dem Schnee ganz bedeckt, und der Schnee rutscht nach und nach ab, sobald es warm genug ist (Modell von Marion et al.), so schnell, wie es diese Gruppe nach früherem Schnee gelernt hat, sonst mit dem Standardwert für Glasmodule.",
      limit: "Was über der eingestellten Leistungsgrenze der Gruppe liegt und deshalb nicht ankommt.",
      weather: "Was neuere Wetterdaten, der Lernlauf der Nacht oder geänderte Einstellungen an der Prognose dieser Stunde geändert haben.",
      snowUnlearned: (names) => `Noch nicht gelernt, wie schnell Schnee abrutscht: ${names}. Der Schnee-Schritt nimmt dort den Standardwert für Glasmodule an. Zum Lernen braucht es 2 Schneefälle mit Satellitenwerten, nach denen die Gruppe sichtbar wieder frei lieferte (siehe Gruppenseite).`,
      corr: "Die Korrektur aus den gemessenen Stunden von heute (klarer oder trüber als vorhergesagt).",
      replay: "Dieser Tag wurde ohne Herleitung archiviert: nachgerechnet mit dem archivierten Wetter und dem heutigen Modell, daher kann der Wert von der Prognose im Diagramm abweichen.",
    },
    noSteps: "Für diese Stunde gibt es keine Herleitung (Sonne unter dem Horizont oder kein Wetter).",
    energy: "Der Tag in Energie", lossSide: "Vom klaren Himmel zum Ertrag", useSide: "Wohin die Energie ging",
    pv: "PV", house: "Haus", battery: "Akku", grid: "Netz", gridRest: "Netz (Rest)", houseGrid: "Haus / Netz", selfUse: "Eigenverbrauch", autarky: "Autarkie",
    devActual: "Abweichung Ist", devExpected: "Abweichung Erwartung",
    energyHelp: "Links: die Schritte der Prognose über alle Stunden des Tages summiert, Verluste zweigen nach unten ab, Gewinne kommen von oben dazu; am Ende die Abweichung zum Ist. Rechts: geschätzt aus stündlichen Statistiken von PV, Hauslast und Akku-Ladestand (Änderung × Kapazität). Innerhalb einer Stunde versorgt PV zuerst das Haus, dann den Akku; was fehlt, kommt aus dem Akku und danach aus dem Netz. Ohne Netzsensor ist die Einspeisung nicht gemessen, sondern der Rest der Bilanz: dazu zählt auch, was ein Akku ohne Ladestand oder ein Verbraucher ohne Messung aufnimmt („Netz (Rest)“).",
    history: "Wie sich die Prognose entwickelt hat", snapshots: "Stände", firstLast: "Erster / letzter Stand", jump: "Größte Änderung",
    final: "Ergebnis", at: "um", early: "früh", late: "spät",
    historyHelp: "Zu jeder vollen Stunde zwischen 5 und 21 Uhr hält Noxcast die Erwartung für den ganzen Tag fest (gemessene Stunden plus korrigierter Rest). Die Linien zeigen diese Stände von früh (violett) bis spät (gelb), gestrichelt die Prognose, mit der der Tag verglichen wird. Unten der Tageswert jedes Stands: je schneller er sich dem Ergebnis nähert, desto früher war der Tag absehbar.",
    kwh: "kWh", w: "W",
  },
  en: {
    outdated: "Noxcast was updated – please reload the page",
    today: "Today", yesterday: "Yesterday", tomorrow: "Tomorrow", prev: "Previous day", next: "Next day",
    noValues: "Measurements missing", dayAhead: "Day-ahead forecast", first: "First forecast", expected: "Expected", actual: "Actual", forecast: "Forecast",
    held: "Running forecast", deviation: "Deviation", peak: "Peak", band: "Range P10–P90", now: "now",
    groups: "Groups", share: "Share", correction: "Correction",
    devHint: (kwh, pct) => `${kwh} kWh off, ${pct} % of the clear-sky yield. The colour follows this, not the direction: yellow from 10 %, red from 25 %.`, noData: "No data for this day.",
    chart: "Course of the day", weather: "Weather", clearness: "Clearness", lowered: (v) => `low cloud, weather models: ${v} %`, effects: "Effects", shade: "Shade", refl: "Reflection",
    waterfall: "How the hour comes about", all: "All", hourHint: "Click an hour in the chart",
    waterfallDay: "How the day comes about", wholeDay: "Whole day", soFar: "Actual so far",
    measuredUntil: (hm) => `Measured until ${hm}`, restExpected: "Rest expected", noDaySteps: "No derivation for this day.",
    steps: { clear: "Clear sky", clouds: "Clouds", shade: "Shade", reflection: "Reflection", direction: "Direction", heat: "Heat", snow: "Snow", limit: "Limit",
      result: "Forecast", first: "First forecast", dayAhead: "Day-ahead forecast", latest: "Latest forecast", replay: "Today's model",
      weather: "Newer data", corr: "Correction today", measured: "Measured hours", expected: "Expected", actual: "Actual",
      devWeather: "Weather measured", devShade: "Shade missed", devLimit: "Limited", devModel: "Model", devOpen: "Not split" },
    devHelp: {
      devWeather: "How much clearer or duller the sky was by satellite than forecast: the model on the measured irradiance against the forecast.",
      devShade: "How far the actual value in hours behind learned shade (it takes at least 10 % of the light) differed from the model on the measured irradiance: a hint at the shading map.",
      devLimit: "What did not arrive in hours with a full battery, a charge ceiling or a fixed power limit: there the actual value does not show what the sun would have brought.",
      devModel: "The rest of the difference between the actual value and the model on the measured irradiance: efficiency, sky view, temperature, or shade not learned yet.",
      devOpen: "Hours without satellite values or without a measured value: their deviation is not split.",
    },
    dayHelp: {
      weather: "What newer weather data, the nightly learning run or changed settings did to the forecast of the day.",
      corr: "The correction from today's measured hours, applied to the hours still ahead.",
      measured: "How far the actual value of the past hours differed from their latest forecast.",
    },
    stepHelp: {
      clear: (eff) => `What the array would give under a cloudless sky, with the learned efficiency of ${eff}.`,
      clouds: "The difference the weather source's irradiance makes compared with a clear sky.",
      lowCloud: "With more than 60 % low cloud Noxcast lowers the irradiance in the dark season, since the weather models report too much light there: the denser the deck, the more, down to at most 30 % of the clear-sky irradiance at 100 %.",
      shade: "Direct light the learned shading map holds back at this sun position.",
      reflection: "Additional light from sunlit surfaces nearby.",
      direction: "What the direction factors make up for in geometry and model errors.",
      heat: "Loss or gain from the cell temperature at the forecast air temperature.",
      snow: "What snow on the modules holds back: on a day with at least 1 cm of snow the modules are fully covered from the snow on, and the snow slides off bit by bit once it is warm enough (model of Marion et al.), as fast as this array learned after earlier snow, else at the standard value for glass modules.",
      limit: "What lies above the power limit set for the array and therefore does not arrive.",
      snowUnlearned: (names) => `Not learned yet how fast snow slides off: ${names}. The snow step assumes the standard value for glass modules there. Learning it takes 2 snowfalls with satellite values after which the array visibly delivered as free modules again (see the array page).`,
      weather: "What newer weather data, the nightly learning run or changed settings did to the forecast of this hour.",
      corr: "The correction from today's measured hours (clearer or duller than forecast).",
      replay: "This day was archived without its derivation: recomputed from the archived weather with today's model, so the value can differ from the forecast in the chart.",
    },
    noSteps: "No derivation for this hour (sun below the horizon or no weather).",
    energy: "The day in energy", lossSide: "From clear sky to yield", useSide: "Where the energy went",
    pv: "PV", house: "House", battery: "Battery", grid: "Grid", gridRest: "Grid (rest)", houseGrid: "House / grid", selfUse: "Self-consumption", autarky: "Self-sufficiency",
    devActual: "Deviation actual", devExpected: "Deviation expected",
    energyHelp: "Left: the steps of the forecast summed over all hours of the day; losses branch off downwards, gains join from above; at the end the deviation to the actual value. Right: estimated from hourly statistics of PV, house load and battery state of charge (change × capacity). Within an hour PV supplies the house first, then the battery; what is missing comes from the battery and then from the grid. Without a grid sensor the export is not measured but what is left of the balance: it includes what a battery without state of charge or an unmeasured consumer takes (“Grid (rest)”).",
    history: "How the forecast developed", snapshots: "Snapshots", firstLast: "First / last snapshot", jump: "Largest change",
    final: "Result", at: "at", early: "early", late: "late",
    historyHelp: "At every full hour between 5 am and 9 pm Noxcast records the expectation for the whole day (measured hours plus corrected rest). The lines show these snapshots from early (violet) to late (yellow), dashed the forecast the day is compared with. Below, the day total of each snapshot: the faster it approaches the result, the earlier the day was foreseeable.",
    kwh: "kWh", w: "W",
  },
};

const DAY_COLORS = ["#F5A524", "#FF6A3D", "#8B5CF6", "#22C7E8", "#2EAA6E", "#E8543C"];
const HOUR = 3600;
// arrays whose steps explain a forecast that stays all day: what changed since is a step of its own
const keeps = (a) => a.steps_from === "day_ahead" || a.steps_from === "first";
const NAME_MAX = 0.25, NAME_GAP = 8;    // array names in the chart's lanes: share of the width at most; chart units between name and bar

class NoxcastDay extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({ mode: "open" });
    this._offset = 0;
    this._hour = null;          // selected hour start
    this._focus = "all";        // groups and waterfall: all groups or one
    this.shadowRoot.addEventListener("click", (ev) => this._onClick(ev));
  }

  set hass(hass) {
    const first = !this._hass, dark = this._dark;
    this._hass = hass;
    if (first) this._load();
    else if (this._dark !== dark) this._render();
  }

  connectedCallback() { if (this._hass && this._data && Date.now() - this._loaded > 300000) this._load(); }

  get _dark() { return !!(this._hass && this._hass.themes && this._hass.themes.darkMode); }
  get _t() { return DAY_TEXT[(this._hass.language || "en").slice(0, 2)] || DAY_TEXT.en; }
  get _lang() { return this._hass.language || "en"; }

  async _load() {
    const turn = this._turn = (this._turn || 0) + 1;      // only the newest request counts: paging on makes the others late
    try {
      // a request lost while the connection is rebuilt never answers: give up after 20 s and try again
      const data = await ask(this._hass, { type: "noxcast/day", ...siteArg(this.site), offset: this._offset });
      if (turn !== this._turn) return;
      if (data.v !== WS_SCHEMA) { this._data = null; this._error = this._t.outdated; this._render(); return; }
      this._data = data;
      this._loaded = Date.now();
      this._error = null;
      // without a chosen hour the waterfall tells the whole day
      if (this._hour !== null && (this._hour < this._data.start || this._hour >= this._data.end)) this._hour = null;
      // a group removed while the panel is open: groups and waterfall go back to all together
      const ids = ((data.entries || [])[0] || { arrays: [] }).arrays.map((a) => a.id);
      if (this._focus !== "all" && !ids.includes(this._focus)) this._focus = "all";
    } catch (err) {
      if (turn !== this._turn) return;
      this._error = errorText(err, this._hass.language);
      clearTimeout(this._retry);                // Noxcast may still be starting after a restart
      this._retry = setTimeout(() => { if (this.isConnected) this._load(); }, 10000);
    }
    this._render();
  }

  _onClick(ev) {
    const el = ev.target.closest("[data-act]");
    if (!el) return;
    const act = el.dataset.act;
    if (act === "prev" || act === "next" || act === "today") {
      this._offset = act === "today" ? 0 : this._offset + (act === "prev" ? -1 : 1);
      this._hour = null;
      this._load();
    } else if (act === "hour" || act === "day") {
      // the chosen hour clicked again goes back to the day
      const h = act === "hour" ? Number(el.dataset.t) : null;
      this._hour = h === this._hour ? null : h;
      this._refresh();
    } else if (act === "focus") {
      this._focus = el.dataset.id;
      this._refresh();
    }
  }

  // ------------------------------------------------------------ data helpers

  get _phase() {
    const d = this._data;
    return d.end <= d.now ? "past" : d.start > d.now ? "future" : "today";
  }

  // the main series of an array: actual where measured, expectation (today: past hours without a measurement count as
  // zero) or forecast for the rest
  _main(arr) {
    const now = this._data.now, out = new Map();
    const actual = new Map(tsRows(arr.actual, "wh"));
    if (this._phase === "past") return actual;
    const rest = new Map(tsRows(this._phase === "today" ? arr.expected : arr.forecast, "wh"));
    for (const [t, v] of rest) out.set(t, t + HOUR <= now && actual.has(t) ? actual.get(t) : v);
    return out;
  }

  // the reference the day is measured against: the day-ahead forecast (today without one: the first of the day)
  _reference(arr) {
    if (arr.day_ahead && arr.day_ahead.t.length) return new Map(tsRows(arr.day_ahead, "wh"));
    return this._phase === "future" ? new Map(tsRows(arr.forecast, "wh")) : new Map();
  }

  // its name; a sum of both kinds is just "Forecast", as in the waterfall
  _refLabel(arrays) {
    const t = this._t, first = arrays.filter((a) => a.steps_from === "first").length;
    return this._phase === "future" || (first && first < arrays.length) ? t.forecast : first ? t.first : t.dayAhead;
  }

  _sum(m) { let s = 0; for (const v of m.values()) s += v; return s; }

  // measured so far: the hours that are over, from the sensors that have a value; null without any
  _done(arr) {
    const now = this._data.now, rows = tsRows(arr.counted, "wh").filter(([t]) => t + HOUR <= now);
    return rows.length ? rows.reduce((s, [, v]) => s + v, 0) : null;
  }

  // clip rectangles [from, to, measured] over the chart: today only the ended hours with a measurement of the array
  // are drawn as measured, every other hour of the main series is an expectation (an ended one without is at zero)
  _parts(arr, h0, h1) {
    const phase = this._phase, now = this._data.now;
    if (phase !== "today") return [[h0, h1, phase === "past"]];
    const actual = new Set(tsRows(arr.counted, "wh").map(([t]) => t)), out = [];
    for (let h = h0; h < h1; h += HOUR) {
      const m = h + HOUR <= now && actual.has(h), prev = out[out.length - 1];
      if (prev && prev[2] === m) prev[1] = h + HOUR; else out.push([h, h + HOUR, m]);
    }
    return out;
  }
  _clips(id, arr, h0, h1, x, height) {
    const rects = (on) => this._parts(arr, h0, h1).filter(([, , m]) => m === on)
      .map(([a, b]) => `<rect x="${x(a).toFixed(1)}" y="0" width="${(x(b) - x(a)).toFixed(1)}" height="${height}"></rect>`).join("");
    return `<clipPath id="${id}p">${rects(true)}</clipPath><clipPath id="${id}f">${rects(false)}</clipPath>`;
  }

  _hours() {
    const d = this._data, out = [];
    for (let t = d.start; t < d.end; t += HOUR) out.push(t);
    return out;
  }

  // the hours worth drawing: an hour before the first yield (or clear-sky light) to two after the last
  _daylight(e) {
    const d = this._data, hours = this._hours();
    const sky = new Map(tsRows(e.weather, "ghi", "clear").map(([ts, , c]) => [ts, c]));
    const lit = hours.filter((h) => e.arrays.some((a) => (this._main(a).get(h) || 0) > 1 || (this._reference(a).get(h) || 0) > 1) || (sky.get(h) || 0) > 20);
    const h0 = lit.length ? Math.max(d.start, lit[0] - HOUR) : d.start + 5 * HOUR, h1 = lit.length ? Math.min(d.end, lit[lit.length - 1] + 2 * HOUR) : d.end - 3 * HOUR;
    return { h0, h1, span: hours.filter((h) => h >= h0 && h < h1) };
  }

  // ------------------------------------------------------------ rendering

  _render() {
    const t = this._t, e = this._data && (this._data.entries || [])[0];
    let body;
    if (this._error) body = `<section class="card pad">${esc(this._error)}</section>`;
    else if (!this._data) body = `<div class="pad muted">…</div>`;
    else if (!e || !e.arrays.some((a) => this._main(a).size)) body = `${this._nav()}<section class="card pad">${t.noData}</section>`;
    else body = `${this._nav()}${this._figures(e)}${this._chartCard(e)}${this._groups(e)}${this._waterfall(e)}${this._energy(e)}${this._history(e)}`;
    this.shadowRoot.innerHTML = `${this._style()}<div class="stack">${body}</div>`;
  }

  // a new hour or group only redraws the charts and the waterfall, so the cards do not appear again
  _refresh() {
    const e = this._data && (this._data.entries || [])[0], root = this.shadowRoot;
    const chart = root.getElementById("chartbox"), wf = root.getElementById("wfbody"), gr = root.getElementById("grbody");
    if (!e || !chart || !wf || !gr) { this._render(); return; }
    chart.innerHTML = this._chart(e);
    gr.innerHTML = this._groupsBody(e);
    wf.innerHTML = this._waterfallBody(e);
  }

  _nav() {
    const t = this._t, o = this._offset, d = this._data;
    const label = o === 0 ? t.today : o === -1 ? t.yesterday : o === 1 ? t.tomorrow : "";
    const date = new Date(`${d.date}T12:00:00Z`).toLocaleDateString(this._lang, { weekday: "long", day: "numeric", month: "long", timeZone: "UTC" });
    return `<div class="nav">
      <button class="round" data-act="prev" aria-label="${t.prev}" ${o <= -400 ? "disabled" : ""}>‹</button>
      <div class="when"><b>${label || date}</b>${label ? `<span class="muted small">${date}</span>` : ""}</div>
      <button class="round" data-act="next" aria-label="${t.next}" ${o >= 2 ? "disabled" : ""}>›</button>
      ${o !== 0 ? `<button class="chip" data-act="today">${t.today}</button>` : ""}
    </div>`;
  }

  _figures(e) {
    const t = this._t, phase = this._phase;
    const main = e.arrays.reduce((a, arr) => a + this._sum(this._main(arr)), 0);
    const ref = e.arrays.reduce((a, arr) => a + this._sum(this._reference(arr)), 0);
    const refLabel = this._refLabel(e.arrays);
    const mainLabel = phase === "past" ? t.actual : phase === "today" ? t.expected : t.forecast;
    const totals = new Map();
    for (const arr of e.arrays) for (const [h, v] of this._main(arr)) totals.set(h, (totals.get(h) || 0) + v);
    let peakT = null, peak = 0;
    for (const [h, v] of totals) if (v > peak) { peak = v; peakT = h; }
    const band = tsRows(e.band, "p10", "p90");
    const gaps = e.arrays.filter((a) => a.unmeasured).map((a) => a.name);
    const figs = [[mainLabel, `${this._kwh(main, 2)} ${t.kwh}`]];
    if (ref > 0 && phase !== "future") {
      // only arrays with a reference count: a new array without a day-ahead forecast is no miss
      const withRef = e.arrays.filter((arr) => this._sum(this._reference(arr)) > 0);
      const mainRef = withRef.reduce((a, arr) => a + this._sum(this._main(arr)), 0);
      const clear = withRef.reduce((a, arr) => a + this._clear(arr), 0);
      figs.push([refLabel, `${this._kwh(ref)} ${t.kwh}`], [t.deviation, this._dev(mainRef, ref, clear)]);
    }
    if (band.length) {
      const lo = band.reduce((a, [, l]) => a + l, 0), hi = band.reduce((a, [, , h]) => a + h, 0);
      const done = phase === "today" ? [...totals].filter(([h]) => !band.some(([b]) => b === h)).reduce((a, [, v]) => a + v, 0) : 0;
      figs.push([t.band, `${this._kwh(done + lo)}–${this._kwh(done + hi)} ${t.kwh}`]);
    }
    if (peakT !== null) figs.push([t.peak, `${this._num(peak / 1000, 2)} kW <span class="muted small">${this._hm(peakT)}</span>`]);
    return `<section class="card pad"><div class="figs">${figs.map(([k, v]) => `<div class="fig"><span class="muted small">${k}</span><span class="big">${v}</span></div>`).join("")}</div>${gaps.length ? `<p class="help">${t.noValues}: ${esc(gaps.join(", "))}</p>` : ""}</section>`;
  }

  _chartCard(e) {
    const t = this._t;
    return `<section class="card pad"><h3>${t.chart}</h3><div id="chartbox">${this._chart(e)}</div><p class="help">${t.hourHint}</p></section>`;
  }

  // width of a text in the chart's axis font, in chart units
  _textW(text) {
    const ctx = this._canvas || (this._canvas = document.createElement("canvas").getContext("2d"));
    ctx.font = `10px ${getComputedStyle(this).fontFamily}`;
    return ctx.measureText(text).width;
  }

  _fit(text, max) {
    if (this._textW(text) <= max) return text;
    let n = text.length;
    while (n > 1 && this._textW(`${text.slice(0, n - 1).trimEnd()}…`) > max) n--;
    return `${text.slice(0, n - 1).trimEnd()}…`;
  }

  _chart(e) {
    const t = this._t, d = this._data, now = d.now, phase = this._phase;
    const W = 960, X0 = 40, X1 = W - 10, Hp = 240, top = 12;
    const sky = new Map(tsRows(e.weather, "ghi", "clear", "temp", "reported").map(([ts, ...row]) => [ts, row]));
    const { h0, h1, span } = this._daylight(e);
    const x = (ts) => X0 + (ts - h0) / (h1 - h0) * (X1 - X0);
    const mains = e.arrays.map((a) => this._main(a)), refs = e.arrays.map((a) => this._reference(a));
    const held = e.arrays.map((a) => new Map(tsRows(a.held, "wh")));
    const total = (maps, h) => maps.reduce((s, m) => s + (m.get(h) || 0), 0);
    const band = new Map(tsRows(e.band, "p10", "p90").map(([ts, lo, hi]) => [ts, [lo, hi]]));
    const peakW = e.arrays.reduce((a, arr) => a + (arr.peak_w || 0), 0);
    const max = Math.max(200, ...span.map((h) => Math.max(total(mains, h), total(refs, h), band.has(h) ? band.get(h)[1] : 0))) * 1.08;
    const ymax = Math.min(max, peakW > 0 ? Math.max(peakW, 200) : max);
    const y = (v) => top + (Hp - top) * (1 - Math.min(v, ymax) / ymax);
    const step = [100, 200, 250, 500, 1000, 2000, 5000].find((s) => ymax / s <= 5) || 10000;
    let svg = `<defs>${e.arrays.map((_, i) => `<linearGradient id="nx-g${i}" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="${DAY_COLORS[i % 6]}" stop-opacity=".95"></stop><stop offset="1" stop-color="${DAY_COLORS[i % 6]}" stop-opacity=".55"></stop></linearGradient>`).join("")}
      ${e.arrays.map((a, i) => this._clips(`nx-c${i}`, a, h0, h1, x, Hp + 1)).join("")}</defs>`;
    for (let v = step; v <= ymax; v += step) svg += `<line x1="${X0}" x2="${X1}" y1="${y(v).toFixed(1)}" y2="${y(v).toFixed(1)}" class="rail"></line><text x="${X0 - 6}" y="${(y(v) + 3).toFixed(1)}" text-anchor="end" class="ax">${this._axis(v, step, v + step > ymax)}</text>`;
    // stacked groups: one band per array, smooth over the hour middles, from zero where production begins (as the card)
    const stops = hourStops(span, (h) => total(mains, h) > 1 || total(refs, h) > 1);
    const pts = (f) => hourCurve(stops, f).map(([ts, v]) => [x(ts), v]);
    let below = stops.map(() => 0);
    const layers = mains.map((m, i) => {
      const lo = below, hi = hourCurve(stops, (h) => m.get(h)).map(([, v], k) => lo[k] + v);
      below = hi;
      const up = hi.map((v, k) => [x(stops[k][0]), y(v)]), down = lo.map((v, k) => [x(stops[k][0]), y(v)]).reverse();
      const d = `M${up[0][0].toFixed(1)},${up[0][1].toFixed(1)}${smooth(up)} L${down[0][0].toFixed(1)},${down[0][1].toFixed(1)}${smooth(down)} Z`;
      return `<path d="${d}" fill="url(#nx-g${i})" clip-path="url(#nx-c${i}p)"></path><path d="${d}" fill="${DAY_COLORS[i % 6]}" fill-opacity=".28" clip-path="url(#nx-c${i}f)"></path>`;
    }).join("");
    if (band.size) {
      const bh = span.filter((h) => band.has(h));
      if (bh.length > 1) {
        const hi = bh.map((h) => [x(h + HOUR / 2), y(band.get(h)[1])]), lo = bh.map((h) => [x(h + HOUR / 2), y(band.get(h)[0])]).reverse();
        svg += `<path d="M${hi[0][0].toFixed(1)},${hi[0][1].toFixed(1)}${smooth(hi)} L${lo[0][0].toFixed(1)},${lo[0][1].toFixed(1)}${smooth(lo)} Z" class="bandarea"></path>`;
      }
    }
    svg += layers;
    const line = (f, cls) => {
      const p = pts(f);
      if (!p.some(([, v]) => v > 0)) return "";
      const q = p.map(([a, v]) => [a, y(v)]);
      return `<path d="M${q[0][0].toFixed(1)},${q[0][1].toFixed(1)}${smooth(q)}" class="${cls}"></path>`;
    };
    svg += line((h) => total(refs, h), "ref");
    if (phase === "today") svg += line((h) => total(held, h), "held");
    // weather strip and effect lanes below the chart
    const Sy = Hp + 18, Sh = 14;
    for (const h of span) {
      const s = sky.get(h);
      if (!s || !(s[1] > 0)) continue;          // at the edge of the day the clear sky rounds to zero
      const k = Math.max(0, Math.min(1, s[0] / s[1]));
      svg += `<rect x="${(x(h) + 0.5).toFixed(1)}" y="${Sy}" width="${(x(h + HOUR) - x(h) - 1).toFixed(1)}" height="${Sh}" rx="3" fill="${this._sky(k)}"><title>${this._hm(h)} · ${t.clearness} ${Math.round(k * 100)} %${s[3] != null ? ` (${t.lowered(Math.round(Math.min(1, s[3] / s[1]) * 100))})` : ""}${s[2] != null ? ` · ${this._num(s[2], 0)} °C` : ""}</title></rect>`;
      if (s[2] != null && Number(this._hm(h).slice(0, 2)) % 3 === 0) svg += `<text x="${x(h + HOUR / 2).toFixed(1)}" y="${Sy + Sh + 11}" text-anchor="middle" class="ax">${this._num(s[2], 0)}°</text>`;
    }
    let Ly = Sy + Sh + 18;
    e.arrays.forEach((arr, i) => {
      const per = (arr.periods || []).filter((p) => p.end > h0 && p.start < h1);
      if (!per.length) return;
      // the full name may reach into the chart, where the morning is mostly empty; a bar behind it stays faint up to a gap after the text
      const name = this._fit(arr.name, W * NAME_MAX), free = this._textW(name) + NAME_GAP;
      for (const p of per) {
        const a = x(Math.max(p.start, h0)), b = x(Math.min(p.end, h1));
        const bar = (l, r, cls) => `<rect x="${l.toFixed(1)}" y="${Ly}" width="${Math.max(2, r - l).toFixed(1)}" height="9" rx="3" class="${p.type === "shade" ? "lshade" : "lrefl"}${cls}"><title>${esc(arr.name)}: ${p.type === "shade" ? t.shade : t.refl} ${this._hm(p.start)}–${this._hm(p.end)} · ${this._kwh(p.wh)} ${t.kwh}</title></rect>`;
        if (a < free) svg += bar(a, Math.min(b, free), " behind");
        if (b > free) svg += bar(Math.max(a, free), b, "");
      }
      svg += `<text x="0" y="${Ly + 8}" class="ax lname">${esc(name)}</text>`;
      Ly += 13;
    });
    const H = Ly + 16;
    for (const h of span) {
      const hr = Number(this._hm(h).slice(0, 2));
      if (hr % 2 === 0) svg += `<text x="${x(h).toFixed(1)}" y="${H - 2}" text-anchor="middle" class="ax">${hr}</text>`;
    }
    if (phase === "today" && now > h0 && now < h1) svg += `<line x1="${x(now).toFixed(1)}" x2="${x(now).toFixed(1)}" y1="${top - 6}" y2="${Sy + Sh}" class="nowline"></line><text x="${(x(now) + 4).toFixed(1)}" y="${top}" class="ax">${t.now}</text>`;
    if (this._hour !== null && this._hour >= h0 && this._hour < h1) svg += `<rect x="${x(this._hour).toFixed(1)}" y="${top - 4}" width="${(x(this._hour + HOUR) - x(this._hour)).toFixed(1)}" height="${Hp - top + 4}" class="sel"></rect>`;
    // hit areas: one per hour
    for (const h of span) {
      const parts = e.arrays.map((a, i) => `${esc(a.name)} ${Math.round(mains[i].get(h) || 0)} W`).join(", ");
      svg += `<rect x="${x(h).toFixed(1)}" y="0" width="${(x(h + HOUR) - x(h)).toFixed(1)}" height="${Sy + Sh}" class="hit" data-act="hour" data-t="${h}"><title>${this._hm(h)}: ${Math.round(total(mains, h))} W (${parts})</title></rect>`;
    }
    const mainLabel = phase === "past" ? t.actual : phase === "today" ? `${t.actual} / ${t.expected}` : t.forecast;
    const refLabel = this._refLabel(e.arrays);
    const legend = [...e.arrays.map((a, i) => `<span><i class="sw" style="background:${DAY_COLORS[i % 6]}"></i>${esc(a.name)}</span>`),
      `<span class="muted">${mainLabel}</span>`,
      phase !== "future" ? `<span><i class="ln dashed"></i>${refLabel}</span>` : "",
      phase === "today" ? `<span><i class="ln dotted"></i>${t.held}</span>` : "",
      band.size ? `<span><i class="sw bandsw"></i>${t.band}</span>` : "",
      `<span><i class="sw skysw"></i>${t.weather}</span>`].join("");
    return `<svg viewBox="0 0 ${W} ${H}" role="img" aria-label="${t.chart}">${svg}</svg><div class="legend">${legend}</div>`;
  }

  // the day as energy: the forecast steps from clear sky to the yield, and where the energy went
  _energy(e) {
    const t = this._t, loss = this._lossSankey(e), use = this._useSankey(e.flows);
    if (!loss && !use) return "";
    return `<section class="card pad"><h3>${t.energy}</h3><div class="sankeys">
      ${loss ? `<div class="sk"><div class="muted small sub">${t.lossSide}</div>${loss}</div>` : ""}
      ${use ? `<div class="sk"><div class="muted small sub">${t.useSide}</div>${use}</div>` : ""}</div>
      <p class="help">${t.energyHelp}</p></section>`;
  }

  _lossSankey(e) {
    const t = this._t, phase = this._phase, sum = { clear: 0, clouds: 0, shade: 0, reflection: 0, direction: 0, heat: 0, snow: 0, limit: 0, result: 0 };
    for (const arr of e.arrays) for (const st of Object.values(arr.steps || {})) for (const k in sum) sum[k] += st[k] || 0;
    if (sum.clear < 100) return "";
    const end = phase === "future" ? null : e.arrays.reduce((a, arr) => a + this._sum(this._main(arr)), 0);
    const colors = { clouds: "#94A3B8", shade: "#E8543C", reflection: "#22C7E8", direction: "#8B5CF6", heat: "#FF6A3D", snow: "#7DD3FC", limit: "#64748B", dev: "#2EAA6E" };
    const steps = ["clouds", "shade", "reflection", "direction", "heat", "snow", "limit"].filter((k) => Math.abs(sum[k]) >= sum.clear * 0.005)
      .map((k) => [k, sum[k], t.steps[k], colors[k]]);
    if (end !== null && Math.abs(end - sum.result) >= sum.clear * 0.005) {
      steps.push(["dev", end - sum.result, phase === "past" ? t.devActual : t.devExpected, end >= sum.result ? colors.dev : colors.shade]);
    }
    const W = 560, X0 = 8, X1 = W - 8, band = 92;
    let cum = sum.clear, peak = cum, gains = 0;
    for (const [, v] of steps) { cum += v; peak = Math.max(peak, cum); if (v > 0) gains += v; }
    const k = band / peak, top0 = 34 + gains * k;
    const xs = steps.map((_, i) => X0 + 70 + i * ((X1 - X0 - 150) / Math.max(1, steps.length - 1)));
    let top = top0, bot = top0 + sum.clear * k, x = X0, svg = "", labels = "";
    const sinkY = top0 + band + 46;
    const seg = (x1) => `<rect x="${x.toFixed(1)}" y="${top.toFixed(1)}" width="${(x1 - x + 0.5).toFixed(1)}" height="${Math.max(0.5, bot - top).toFixed(1)}" fill="url(#sk-main)"></rect>`;
    labels += `<text x="${X0}" y="${(top - 6).toFixed(1)}" class="skl">${t.steps.clear}</text><text x="${X0}" y="${(top - 6 - 13).toFixed(1)}" class="skv">${this._kwh(sum.clear)} ${t.kwh}</text>`;
    steps.forEach(([key, v, name, color], i) => {
      const xi = xs[i], d = Math.abs(v) * k;
      svg += seg(xi);
      x = xi;
      const val = `${v > 0 ? "+" : "−"}${this._kwh(Math.abs(v))}`;
      if (v < 0) {
        const y0 = bot - d / 2, xe = xi + 34;
        svg += `<path d="M${xi.toFixed(1)},${y0.toFixed(1)} C${(xi + 26).toFixed(1)},${y0.toFixed(1)} ${xe.toFixed(1)},${(y0 + 14).toFixed(1)} ${xe.toFixed(1)},${(sinkY - 6).toFixed(1)}" stroke="${color}" stroke-width="${Math.max(1, d).toFixed(1)}" fill="none" class="skr"><title>${name} ${val} ${t.kwh}</title></path>`;
        const [lx, anchor] = xe > W - 70 ? [X1, "end"] : [xe, "middle"];      // near the edge: right-aligned
        labels += `<text x="${lx.toFixed(1)}" y="${(sinkY + 8).toFixed(1)}" text-anchor="${anchor}" class="skl">${name}</text><text x="${lx.toFixed(1)}" y="${(sinkY + 21).toFixed(1)}" text-anchor="${anchor}" class="skv">${val}</text>`;
        bot -= d;
      } else {
        const y0 = top - d / 2, xs0 = xi - 34;
        svg += `<path d="M${xs0.toFixed(1)},${(top0 - gains * k - 10).toFixed(1)} C${xs0.toFixed(1)},${(y0 - 14).toFixed(1)} ${(xi - 26).toFixed(1)},${y0.toFixed(1)} ${xi.toFixed(1)},${y0.toFixed(1)}" stroke="${color}" stroke-width="${Math.max(1, d).toFixed(1)}" fill="none" class="skr"><title>${name} ${val} ${t.kwh}</title></path>`;
        labels += `<text x="${xs0.toFixed(1)}" y="${(top0 - gains * k - 26).toFixed(1)}" text-anchor="middle" class="skl">${name}</text><text x="${xs0.toFixed(1)}" y="${(top0 - gains * k - 13).toFixed(1)}" text-anchor="middle" class="skv">${val}</text>`;
        top -= d;
      }
      // the forecast is reached after the last step of the model (snow and limit come after heat), once
      if (i === steps.map(([k]) => k !== "dev").lastIndexOf(true)) {
        labels += `<line x1="${(xi + 4).toFixed(1)}" x2="${(xi + 4).toFixed(1)}" y1="${(top - 4).toFixed(1)}" y2="${(bot + 4).toFixed(1)}" class="skm"></line>`;
        if (end !== null) labels += `<text x="${(xi + 8).toFixed(1)}" y="${(top - 6).toFixed(1)}" class="skv">${t.steps[this._resultKey(this._stepsFrom(e.arrays))]} ${this._kwh(sum.result)}</text>`;
      }
    });
    svg += seg(X1);
    const endName = end === null ? t.forecast : phase === "past" ? t.actual : t.expected;
    labels += `<text x="${X1}" y="${(top - 6).toFixed(1)}" text-anchor="end" class="skl">${endName}</text><text x="${X1}" y="${(top - 19).toFixed(1)}" text-anchor="end" class="skv strong">${this._kwh(end === null ? sum.result : end)} ${t.kwh}</text>`;
    const H = sinkY + 26;
    return `<svg viewBox="0 0 ${W} ${H.toFixed(0)}" role="img" aria-label="${t.lossSide}"><defs><linearGradient id="sk-main" x1="0" y1="0" x2="1" y2="0"><stop offset="0" stop-color="#F5A524"></stop><stop offset="1" stop-color="#FF6A3D"></stop></linearGradient></defs>${svg}${labels}</svg>`;
  }

  _useSankey(f) {
    if (!f) return "";
    const t = this._t, C = { pv: "#F5A524", battery: "#2EAA6E", grid: "#22C7E8", house: "#FF6A3D", rest: "#8B5CF6" };
    const links = f.load
      ? [["pv", "house", f.pv_home], ["pv", "battery", f.pv_battery], ["pv", "grid", f.pv_grid], ["battery", "house", f.battery_home],
        ["battery", "grid", f.battery_grid], ["grid", "house", f.grid_home], ["grid", "battery", f.grid_battery]]
      : [["pv", "battery", f.pv_battery], ["pv", "rest", f.pv_rest]];
    const live = links.filter(([, , v]) => v >= 10);
    const total = live.reduce((a, [, , v]) => a + v, 0);
    if (total < 50) return "";
    const order = ["pv", "battery", "grid"], sinks = ["house", "battery", "grid", "rest"];
    const names = { pv: t.pv, battery: t.battery, grid: t.grid, house: t.house, rest: t.houseGrid };
    // without a grid sensor the export is the remainder of the balance, not a measurement
    const sinkNames = { ...names, grid: f.grid ? t.grid : t.gridRest };
    const W = 400, X0 = 92, X1 = W - 92, nw = 12, gap = 12, Hn = 150, top = 8;
    const left = order.map((n) => [n, live.filter(([a]) => a === n).reduce((s, [, , v]) => s + v, 0)]).filter(([, v]) => v > 0);
    const right = sinks.map((n) => [n, live.filter(([, b]) => b === n).reduce((s, [, , v]) => s + v, 0)]).filter(([, v]) => v > 0);
    const k = (Hn - gap * (Math.max(left.length, right.length) - 1)) / total;
    const place = (nodes) => { let y = top; return new Map(nodes.map(([n, v]) => { const p = [y, v]; y += v * k + gap; return [n, p]; })); };
    const L = place(left), R = place(right), lOff = new Map(), rOff = new Map();
    let svg = "", defs = "";
    live.sort((a, b) => sinks.indexOf(a[1]) - sinks.indexOf(b[1]) || order.indexOf(a[0]) - order.indexOf(b[0]));
    live.forEach(([a, b, v], i) => {
      const h = v * k, ya = L.get(a)[0] + (lOff.get(a) || 0), yb = R.get(b)[0] + (rOff.get(b) || 0);
      lOff.set(a, (lOff.get(a) || 0) + h); rOff.set(b, (rOff.get(b) || 0) + h);
      const xa = X0 + nw, xb = X1, mx = (xa + xb) / 2;
      defs += `<linearGradient id="sk-l${i}" x1="0" y1="0" x2="1" y2="0"><stop offset="0" stop-color="${C[a]}"></stop><stop offset="1" stop-color="${C[b]}"></stop></linearGradient>`;
      svg += `<path d="M${xa},${ya.toFixed(1)} C${mx},${ya.toFixed(1)} ${mx},${yb.toFixed(1)} ${xb},${yb.toFixed(1)} L${xb},${(yb + h).toFixed(1)} C${mx},${(yb + h).toFixed(1)} ${mx},${(ya + h).toFixed(1)} ${xa},${(ya + h).toFixed(1)} Z" fill="url(#sk-l${i})" class="skl-link"><title>${names[a]} → ${sinkNames[b]}: ${this._kwh(v)} ${t.kwh}</title></path>`;
    });
    const node = (map, x, anchor, tx, nm) => [...map].map(([n, [y, v]]) => `<rect x="${x}" y="${y.toFixed(1)}" width="${nw}" height="${Math.max(1, v * k).toFixed(1)}" rx="3" fill="${C[n]}"></rect>
      <text x="${tx}" y="${(y + v * k / 2 - 1).toFixed(1)}" text-anchor="${anchor}" class="skl">${nm[n]}</text><text x="${tx}" y="${(y + v * k / 2 + 12).toFixed(1)}" text-anchor="${anchor}" class="skv">${this._kwh(v)} ${t.kwh}</text>`).join("");
    svg += node(L, X0, "end", X0 - 8, names) + node(R, X1, "start", X1 + nw + 8, sinkNames);
    const pv = left.find(([n]) => n === "pv"), house = right.find(([n]) => n === "house");
    const figs = [];
    if (pv && pv[1] > 0 && f.load) figs.push([t.selfUse, Math.round((f.pv_home + f.pv_battery) / pv[1] * 100)]);
    if (house && house[1] > 0) figs.push([t.autarky, Math.round((f.pv_home + f.battery_home) / house[1] * 100)]);
    const H = Math.max(...[...L.values(), ...R.values()].map(([y, v]) => y + v * k)) + 18;
    return `<svg viewBox="0 0 ${W} ${H.toFixed(0)}" role="img" aria-label="${t.useSide}"><defs>${defs}</defs>${svg}</svg>
      ${figs.length ? `<div class="skfigs">${figs.map(([n, v]) => `<div class="fig"><span class="muted small">${n}</span><span class="big">${v} %</span></div>`).join("")}</div>` : ""}`;
  }

  // the expectation for the day at each recorded hour: a fan of hourly curves and the day totals converging
  _history(e) {
    const t = this._t, d = this._data, snaps = (e.history || []).map((s) => [s.at, new Map(tsRows(s, "wh"))]);
    if (!snaps.length) return "";
    const dayAhead = new Map(), refLabel = this._refLabel(e.arrays);
    for (const arr of e.arrays) for (const [h, v] of tsRows(arr.day_ahead, "wh")) dayAhead.set(h, (dayAhead.get(h) || 0) + v);
    const result = new Map();
    for (const arr of e.arrays) for (const [h, v] of this._main(arr)) result.set(h, (result.get(h) || 0) + v);
    const resultSum = this._sum(result), final = this._phase === "past";
    const totals = snaps.map(([ts, m]) => [ts, this._sum(m)]);
    const all = [...(dayAhead.size ? [[null, this._sum(dayAhead)]] : []), ...totals];
    let jump = null;
    for (let i = 1; i < all.length; i++) {
      const dv = all[i][1] - all[i - 1][1];
      if (!jump || Math.abs(dv) > Math.abs(jump[1])) jump = [all[i][0], dv];
    }
    const figs = [[t.snapshots, String(snaps.length)],
      [t.firstLast, `${this._kwh(totals[0][1])} / ${this._kwh(totals[totals.length - 1][1])} ${t.kwh}`],
      ...(jump ? [[t.jump, `${jump[1] > 0 ? "+" : jump[1] < 0 ? "−" : ""}${this._kwh(Math.abs(jump[1]))} ${t.kwh} <span class="muted small">${jump[0] ? `${t.at} ${this._hm(jump[0])}` : ""}</span>`]] : []),
      ...(final ? [[t.final, `${this._kwh(resultSum)} ${t.kwh}`]] : [])]
      .map(([k, v]) => `<div class="fig"><span class="muted small">${k}</span><span class="big">${v}</span></div>`).join("");

    // fan: one smooth curve per snapshot, coloured from early (violet) to late (sun)
    const hours = this._hours();
    const lit = hours.filter((h) => snaps.some(([, m]) => (m.get(h) || 0) > 1) || (dayAhead.get(h) || 0) > 1 || (result.get(h) || 0) > 1);
    if (!lit.length) return "";
    const h0 = lit[0] - HOUR, h1 = lit[lit.length - 1] + 2 * HOUR;
    const W = 960, X0 = 40, X1 = W - 10, H = 200, top = 10, bottom = H - 16;
    const x = (ts) => X0 + (ts - h0) / (h1 - h0) * (X1 - X0);
    const max = Math.max(200, ...lit.flatMap((h) => [dayAhead.get(h) || 0, result.get(h) || 0, ...snaps.map(([, m]) => m.get(h) || 0)])) * 1.08;
    const y = (v) => top + (bottom - top) * (1 - v / max);
    const step = [100, 200, 250, 500, 1000, 2000, 5000].find((s) => max / s <= 4) || 10000;
    let svg = `<defs><linearGradient id="nx-hist" x1="0" y1="0" x2="1" y2="0"><stop offset="0" stop-color="#8B5CF6"></stop><stop offset="1" stop-color="#F5A524"></stop></linearGradient></defs>`;
    for (let v = step; v < max; v += step) svg += `<line x1="${X0}" x2="${X1}" y1="${y(v).toFixed(1)}" y2="${y(v).toFixed(1)}" class="rail"></line><text x="${X0 - 6}" y="${(y(v) + 3).toFixed(1)}" text-anchor="end" class="ax">${this._axis(v, step, v + step >= max)}</text>`;
    const span = hours.filter((h) => h >= h0 && h < h1);
    if (final) for (const h of span) {
      const v = result.get(h) || 0;
      if (v > 0) svg += `<rect x="${(x(h) + 2).toFixed(1)}" y="${y(v).toFixed(1)}" width="${(x(h + HOUR) - x(h) - 4).toFixed(1)}" height="${(bottom - y(v)).toFixed(1)}" rx="3" class="hbar"><title>${this._hm(h)} ${t.actual} ${Math.round(v)} Wh</title></rect>`;
    }
    const litSet = new Set(lit), stops = hourStops(span, (h) => litSet.has(h));
    const curve = (m) => smoothPath(hourCurve(stops, (h) => m.get(h)).map(([ts, v]) => [x(ts), y(v)]));
    if (dayAhead.size) svg += `<path d="${curve(dayAhead)}" class="ref"><title>${refLabel} ${this._kwh(this._sum(dayAhead))} ${t.kwh}</title></path>`;
    snaps.forEach(([ts, m], i) => {
      const k = snaps.length > 1 ? i / (snaps.length - 1) : 1;
      svg += `<path d="${curve(m)}" fill="none" stroke="${this._mix(k)}" stroke-width="${(1.2 + k * 1.2).toFixed(1)}" stroke-opacity="${(0.35 + 0.65 * k).toFixed(2)}" class="hline"><title>${this._hm(ts)}: ${this._kwh(this._sum(m))} ${t.kwh}</title></path>`;
    });
    for (const h of span) {
      const hr = Number(this._hm(h).slice(0, 2));
      if (hr % 2 === 0) svg += `<text x="${x(h).toFixed(1)}" y="${H - 2}" text-anchor="middle" class="ax">${hr}</text>`;
    }

    // convergence: the day total of each snapshot over the time it was taken
    const C = 120, cx0 = X0, cx1 = X1, cTop = 14, cBottom = C - 18;
    const tFirst = d.start + 4 * HOUR, tLast = d.start + 22 * HOUR;
    const cx = (ts) => cx0 + (ts - tFirst) / (tLast - tFirst) * (cx1 - cx0);
    const vals = all.map(([, v]) => v).concat(final ? [resultSum] : []);
    const lo = Math.min(...vals), hi = Math.max(...vals), padv = Math.max((hi - lo) * 0.15, 200);
    const cy = (v) => cTop + (cBottom - cTop) * (1 - (v - (lo - padv)) / (hi - lo + 2 * padv));
    let conv = "";
    for (let hr = 6; hr <= 21; hr += 3) conv += `<text x="${cx(d.start + hr * HOUR).toFixed(1)}" y="${C - 2}" text-anchor="middle" class="ax">${hr}</text>`;
    if (final) conv += `<line x1="${cx0}" x2="${cx1}" y1="${cy(resultSum).toFixed(1)}" y2="${cy(resultSum).toFixed(1)}" class="resline"></line><text x="${cx0 + 14}" y="${(cy(resultSum) + 12).toFixed(1)}" class="ax">${t.final} ${this._kwh(resultSum)} ${t.kwh}</text>`;
    const pts = all.map(([ts, v]) => [ts === null ? tFirst : ts, v]);
    conv += `<path d="M${pts.map(([ts, v]) => `${cx(ts).toFixed(1)},${cy(v).toFixed(1)}`).join(" L")}" class="convline"></path>`;
    conv += pts.map(([ts, v], i) => {
      const k = all[i][0] === null ? 0 : snaps.length > 1 ? (i - (all.length - snaps.length)) / (snaps.length - 1) : 1;
      const label = all[i][0] === null ? refLabel : this._hm(ts);
      return `<circle cx="${cx(ts).toFixed(1)}" cy="${cy(v).toFixed(1)}" r="${all[i][0] === null ? 3.5 : 4}" fill="${all[i][0] === null ? "var(--card-background-color)" : this._mix(k)}" stroke="${all[i][0] === null ? "var(--primary-text-color)" : "none"}" stroke-width="1.4"><title>${label}: ${this._kwh(v)} ${t.kwh}</title></circle>`;
    }).join("");

    return `<section class="card pad"><h3>${t.history}</h3><div class="figs">${figs}</div>
      <svg viewBox="0 0 ${W} ${H}" role="img" aria-label="${t.history}" class="hfan">${svg}</svg>
      <svg viewBox="0 0 ${W} ${C}" role="img" aria-label="${t.snapshots}">${conv}</svg>
      <div class="legend"><span><i class="ln dashed"></i>${refLabel}</span><span><i class="sw histsw"></i>${t.snapshots} ${t.early} → ${t.late}</span>${final ? `<span><i class="sw hbarsw"></i>${t.actual}</span>` : ""}</div>
      <p class="help">${t.historyHelp}</p></section>`;
  }

  _mix(k) {
    const a = [139, 92, 246], b = [245, 165, 36];
    return `rgb(${a.map((v, i) => Math.round(v + (b[i] - v) * k)).join(",")})`;
  }

  _sky(k) {
    // overcast grey to clear sun, in both themes
    const a = this._dark ? [70, 76, 86] : [196, 202, 210], b = [245, 165, 36];
    const c = a.map((v, i) => Math.round(v + (b[i] - v) * k));
    return `rgb(${c.join(",")})`;
  }

  // the groups, chosen with the same chips as the waterfall: all of them as small charts on one scale, so their
  // heights compare, or one large with its own scale and its shade and reflection times. No inner scroll area: it
  // would hide groups on a phone, and the choice keeps the card bounded instead.
  _groups(e) {
    return `<section class="card pad"><div id="grbody">${this._groupsBody(e)}</div></section>`;
  }

  _groupsBody(e) {
    const t = this._t, phase = this._phase;
    const rows = e.arrays.map((arr, i) => {
      const m = this._main(arr), r = this._reference(arr), main = this._sum(m), ref = this._sum(r);
      return { arr, i, m, r, main, ref, clear: this._clear(arr), done: this._done(arr) };
    });
    const total = rows.reduce((a, r) => a + r.main, 0);
    const one = rows.length === 1 ? rows[0] : rows.find((r) => r.arr.id === this._focus);
    const { span } = this._daylight(e);
    const top = (list) => Math.max(50, ...list.flatMap((r) => span.flatMap((h) => [r.m.get(h) || 0, phase !== "future" ? r.r.get(h) || 0 : 0]))) * 1.08;
    const mainLabel = phase === "past" ? t.actual : phase === "today" ? t.expected : t.forecast;
    const fig = (k, v) => `<span class="gfig"><span class="muted">${k}</span> ${v}</span>`;
    const head = (r) => `<div class="ghead"><div class="gname"><i class="dot" style="background:${DAY_COLORS[r.i % 6]}"></i>${esc(r.arr.name)}</div>
        <div class="gmain"><span class="muted small">${mainLabel}</span> <b>${this._kwh(r.main, 2)} ${t.kwh}</b></div></div>
      <div class="gfigs">
        ${phase === "today" ? fig(t.soFar, r.done === null ? "–" : `${this._kwh(r.done)} ${t.kwh}`) : ""}
        ${phase !== "future" ? fig(this._refLabel([r.arr]), r.ref > 0 ? `${this._kwh(r.ref)} ${t.kwh}` : "–") + fig(t.deviation, r.ref > 0 ? this._dev(r.main, r.ref, r.clear) : "–") : ""}
        ${phase === "today" ? fig(t.correction, r.arr.correction == null ? "–" : `${r.arr.correction > 0 ? "+" : ""}${this._num(r.arr.correction, 2)}`) : ""}
        ${rows.length > 1 ? fig(t.share, `${total > 0 ? Math.round(r.main / total * 100) : 0} %`) : ""}
      </div>`;
    const chips = rows.length > 1 ? `<div class="chips">${[["all", t.all], ...e.arrays.map((a) => [a.id, a.name])].map(([id, name]) =>
      `<button class="chip ${(one ? one.arr.id : "all") === id ? "on" : ""}" data-act="focus" data-id="${esc(id)}">${esc(name)}</button>`).join("")}</div>` : "";
    const { h0, h1 } = this._daylight(e);
    const lanes = one && (one.arr.periods || []).some((p) => p.end > h0 && p.start < h1);
    const refShown = phase !== "future" && (one ? one.ref > 0 : rows.some((r) => r.ref > 0));
    const legend = `<div class="legend"><span class="muted">${phase === "today" ? `${t.actual} / ${t.expected}` : mainLabel}</span>
      ${refShown ? `<span><i class="ln dashed"></i>${this._refLabel(one ? [one.arr] : e.arrays)}</span>` : ""}
      ${lanes ? `<span><i class="sw lshadesw"></i>${t.shade}</span><span><i class="sw lreflsw"></i>${t.refl}</span>` : ""}</div>`;
    const body = one
      ? `<div class="gitem one">${head(one)}${this._groupChart(e, one, true, top([one]))}</div>`
      : `<div class="ggrid">${rows.map((r) => `<div class="gitem">${head(r)}${this._groupChart(e, r, false, top(rows))}</div>`).join("")}</div>`;
    return `<h3>${t.groups}</h3>${chips}${body}${legend}`;
  }

  // one group over the day, on the hours of the main chart: measured part strong, the rest faint, the reference dashed
  _groupChart(e, r, big, ymax) {
    const t = this._t, now = this._data.now, phase = this._phase;
    const { h0, h1, span } = this._daylight(e);
    // narrow card: the large chart keeps the small geometry, or its labels would shrink to a few pixels on a phone
    const W = big && this.clientWidth >= 640 ? 960 : 480, X0 = W > 480 ? 40 : 34, X1 = W - 8, top = 10, Hp = big ? 200 : 120;
    const x = (ts) => X0 + (ts - h0) / (h1 - h0) * (X1 - X0);
    const y = (v) => top + (Hp - top) * (1 - Math.min(v, ymax) / ymax);
    const step = [50, 100, 200, 250, 500, 1000, 2000, 5000].find((s) => ymax / s <= 4) || 10000;
    const withRef = phase !== "future" && r.ref > 0, c = DAY_COLORS[r.i % 6], id = `nx-gc${r.i}${big ? "b" : ""}`;
    let svg = "";
    for (let v = step; v <= ymax; v += step) svg += `<line x1="${X0}" x2="${X1}" y1="${y(v).toFixed(1)}" y2="${y(v).toFixed(1)}" class="rail"></line><text x="${X0 - 5}" y="${(y(v) + 3).toFixed(1)}" text-anchor="end" class="ax">${this._axis(v, step, v + step > ymax)}</text>`;
    svg += `<line x1="${X0}" x2="${X1}" y1="${y(0)}" y2="${y(0)}" class="rail"></line>`;
    const stops = hourStops(span, (h) => (r.m.get(h) || 0) > 1 || (withRef && (r.r.get(h) || 0) > 1));
    if (stops.length) {
      const up = hourCurve(stops, (h) => r.m.get(h)).map(([ts, v]) => [x(ts), y(v)]), line = smoothPath(up);
      const area = `${line} L${up[up.length - 1][0].toFixed(1)},${y(0)} L${up[0][0].toFixed(1)},${y(0)} Z`;
      svg += `<defs>${this._clips(id, r.arr, h0, h1, x, Hp + 1)}</defs>
        <path d="${area}" fill="${c}" fill-opacity=".75" clip-path="url(#${id}p)"></path><path d="${area}" fill="${c}" fill-opacity=".22" clip-path="url(#${id}f)"></path>
        <path d="${line}" fill="none" stroke="${c}" stroke-width="1.6"></path>`;
      if (withRef) svg += `<path d="${smoothPath(hourCurve(stops, (h) => r.r.get(h)).map(([ts, v]) => [x(ts), y(v)]))}" class="ref"></path>`;
    }
    if (phase === "today" && now > h0 && now < h1) svg += `<line x1="${x(now).toFixed(1)}" x2="${x(now).toFixed(1)}" y1="${top - 6}" y2="${Hp}" class="nowline"></line>`;
    if (this._hour !== null && this._hour >= h0 && this._hour < h1) svg += `<rect x="${x(this._hour).toFixed(1)}" y="${top - 4}" width="${(x(this._hour + HOUR) - x(this._hour)).toFixed(1)}" height="${Hp - top + 4}" class="sel"></rect>`;
    // shade and reflection times of the group in one lane below, as in the main chart
    let H = Hp + 16;
    const per = big ? (r.arr.periods || []).filter((p) => p.end > h0 && p.start < h1) : [];
    if (per.length) {
      for (const p of per) {
        const a = x(Math.max(p.start, h0)), b = x(Math.min(p.end, h1));
        svg += `<rect x="${a.toFixed(1)}" y="${Hp + 8}" width="${Math.max(2, b - a).toFixed(1)}" height="9" rx="3" class="${p.type === "shade" ? "lshade" : "lrefl"}"><title>${p.type === "shade" ? t.shade : t.refl} ${this._hm(p.start)}–${this._hm(p.end)} · ${this._kwh(p.wh)} ${t.kwh}</title></rect>`;
      }
      H += 18;
    }
    for (const h of span) {
      const hr = Number(this._hm(h).slice(0, 2));
      if (hr % 2 === 0) svg += `<text x="${x(h).toFixed(1)}" y="${H - 2}" text-anchor="middle" class="ax">${hr}</text>`;
    }
    for (const h of span) {
      const ref = withRef ? ` · ${this._refLabel([r.arr])} ${Math.round(r.r.get(h) || 0)} W` : "";
      svg += `<rect x="${x(h).toFixed(1)}" y="0" width="${(x(h + HOUR) - x(h)).toFixed(1)}" height="${Hp}" class="hit" data-act="hour" data-t="${h}"><title>${this._hm(h)}: ${Math.round(r.m.get(h) || 0)} W${ref}</title></rect>`;
    }
    return `<svg viewBox="0 0 ${W} ${H}" class="gchart${W > 480 ? "" : " small"}" role="img" aria-label="${esc(r.arr.name)}">${svg}</svg>`;
  }

  // where the steps of the arrays come from (views.day_view "steps_from"); "mixed" if they differ
  _stepsFrom(arrays) {
    const from = new Set(arrays.map((a) => a.steps_from || "current"));
    return from.size === 1 ? [...from][0] : "mixed";
  }

  // the name of the forecast the steps add up to; steps of different origin are just "Forecast"
  _resultKey(from) {
    return { first: "first", day_ahead: "dayAhead", replay: "replay" }[from] || (this._phase === "today" && from === "current" ? "latest" : "result");
  }

  _waterfall(e) {
    return `<section class="card pad"><div id="wfbody">${this._waterfallBody(e)}</div></section>`;
  }

  _waterfallBody(e) {
    const t = this._t, h = this._hour, day = h === null;
    const chips = [["all", t.all], ...e.arrays.map((a) => [a.id, a.name])].map(([id, name]) =>
      `<button class="chip ${this._focus === id ? "on" : ""}" data-act="focus" data-id="${esc(id)}">${esc(name)}</button>`).join("");
    const arrays = this._focus === "all" ? e.arrays : e.arrays.filter((a) => a.id === this._focus);
    const title = day ? t.waterfallDay : `${t.waterfall} · ${this._hm(h)}–${this._hm(h + HOUR)}`;
    const toggle = day ? `<span class="muted small">${t.hourHint}</span>` : `<button class="chip" data-act="day">${t.wholeDay}</button>`;
    const head = `<div class="wfhead"><h3>${title}</h3>${toggle}</div><div class="chips">${chips}</div>`;
    const built = day ? this._dayItems(arrays) : this._hourItems(arrays, h);
    if (!built) return `${head}<p class="muted">${day ? t.noDaySteps : t.noSteps}</p>`;
    const { items, split } = built;
    // a day is told in kWh, an hour in Wh
    const val = (v) => day ? `${this._kwh(v)} ${t.kwh}` : `${Math.round(v)} Wh`;
    const shown = (v) => Math.round(Math.abs(v) / (day ? 100 : 1)) > 0;    // no sign on a step that rounds to zero
    const W = 520, rowH = 30, L = 136, R = W - 78, n = items.length;
    let run = 0;
    const max = Math.max(1, ...items.map(([, v, kind]) => { if (kind === "start" || kind === "total" || kind === "actual") { run = v; return v; } run += v; return Math.max(run, run - v); }));
    const x = (v) => L + Math.max(0, v) / max * (R - L);
    let svg = "", level = 0;
    items.forEach(([key, v, kind], i) => {
      const yy = i * rowH + 4;
      let a, b, cls;
      if (kind === "step") { a = level; b = level + v; level = b; cls = v < 0 ? "neg" : "pos"; } else { a = 0; b = v; level = v; cls = kind; }
      const x0 = x(Math.min(a, b)), x1 = x(Math.max(a, b));
      svg += `<text x="${L - 8}" y="${yy + 15}" text-anchor="end" class="wl">${t.steps[key]}</text>
        <rect x="${x0.toFixed(1)}" y="${yy + 3}" width="${Math.max(1.5, x1 - x0).toFixed(1)}" height="${rowH - 10}" rx="5" class="wf ${cls}"></rect>
        <text x="${(x1 + 6).toFixed(1)}" y="${yy + 15}" class="wv ${cls}">${kind === "step" && shown(v) ? (v > 0 ? "+" : "−") : ""}${val(Math.abs(v))}</text>`;
      if (i < n - 1 && kind !== "actual") svg += `<line x1="${x(level).toFixed(1)}" x2="${x(level).toFixed(1)}" y1="${yy + rowH - 7}" y2="${yy + rowH + 3}" class="wc"></line>`;
    });
    const eff = arrays.length === 1 ? `${this._num(arrays[0].efficiency * 100, 1)} %` : `${this._num(arrays.reduce((a, arr) => a + arr.efficiency, 0) / arrays.length * 100, 1)} %`;
    const minor = day ? 50 : 5;
    const help = (k) => (day && t.dayHelp[k]) || t.stepHelp[k] || t.devHelp[k];
    // hours lowered under low cloud (lowcloud.py)
    const lowered = arrays.some((a) => a.low_cloud.some((ts) => day || ts === h));
    const notes = items.filter(([k, v, kind]) => (kind === "start" || (kind === "step" && Math.abs(v) >= minor) || k === "replay") && help(k))
      .map(([k]) => `<li><b>${t.steps[k]}</b> ${k === "clear" ? t.stepHelp.clear(eff) : help(k)}${k === "clouds" && lowered ? ` ${t.stepHelp.lowCloud}` : ""}</li>`).join("")
      // a note for the whole day: its snow need not touch the hour shown
      + ((unlearned) => day && unlearned.length ? `<li><b>${t.steps.snow}</b> ${t.stepHelp.snowUnlearned(unlearned.map((a) => esc(a.name)).join(", "))}</li>` : "")(arrays.filter((a) => a.snow_unlearned));
    const parts = split ? `<div class="gfigs wsplit"><span class="gfig"><span class="muted">${t.measuredUntil(this._hm(split.until))}</span> ${this._kwh(split.done)} ${t.kwh}</span>
      <span class="gfig"><span class="muted">${t.restExpected}</span> ${this._kwh(split.rest)} ${t.kwh}</span></div>` : "";
    // full width: the explanations go beside the bars where there is room
    return `${head}<div class="wfgrid"><div class="wfmain"><svg viewBox="0 0 ${W} ${n * rowH + 8}" class="wfall" role="img" aria-label="${title}">${svg}</svg>${parts}</div><ul class="notes">${notes}</ul></div>`;
  }

  _hourItems(arrays, h) {
    const phase = this._phase, now = this._data.now;
    const steps = arrays.map((a) => (a.steps || {})[String(h)]).filter(Boolean);
    if (!steps.length) return null;
    const sum = (k) => steps.reduce((a, s) => a + (s[k] || 0), 0);
    const from = this._stepsFrom(arrays);
    const items = [["clear", sum("clear"), "start"], ...["clouds", "shade", "reflection", "direction", "heat", "snow", "limit"].filter((k) => (k !== "limit" && k !== "snow") || sum(k)).map((k) => [k, sum(k), "step"]), [this._resultKey(from), sum("result"), "total"]];
    const at = (key, a) => new Map(tsRows(a[key], "wh")).get(h);
    if (phase === "today") {
      // the steps explain the day-ahead forecast; what changed since and today's correction lead on to the expectation
      let level = sum("result");
      const fc = arrays.map((a) => at("forecast", a));
      if (arrays.every(keeps) && fc.every((v) => v !== undefined)) {
        const latest = fc.reduce((a, v) => a + v, 0);
        if (Math.abs(latest - level) >= 1) items.push(["weather", latest - level, "step"]);
        level = latest;
      }
      if (h + HOUR > now) {
        const exp = arrays.reduce((a, arr) => a + (at("expected", arr) || 0), 0);
        if (Math.abs(exp - level) >= 1) items.push(["corr", exp - level, "step"], ["expected", exp, "total"]);
      }
    }
    // today what the chart draws as measured, also from only some of the sensors
    const act = arrays.map((a) => at(phase === "past" ? "actual" : "counted", a)).filter((v) => v !== undefined);
    if (phase === "past" ? act.length === arrays.length : act.length && h + HOUR <= now) {
      if (phase === "past") items.push(...this._devItems(arrays, [String(h)], 1));
      items.push(["actual", act.reduce((a, v) => a + v, 0), "actual"]);
    }
    return { items };
  }

  // the whole day: the steps of all hours summed, like the energy card, but for the chosen arrays. Today the chain
  // goes on from the day-ahead forecast over what changed since, the correction of the hours ahead and what the measured hours
  // brought, so it ends at the expectation the chart and the groups show.
  _dayItems(arrays) {
    const phase = this._phase, now = this._data.now;
    const all = arrays.flatMap((a) => Object.values(a.steps || {}));
    if (!all.length) return null;
    const sum = (k) => all.reduce((a, s) => a + (s[k] || 0), 0);
    const from = this._stepsFrom(arrays);
    const items = [["clear", sum("clear"), "start"], ...["clouds", "shade", "reflection", "direction", "heat", "snow", "limit"].filter((k) => (k !== "limit" && k !== "snow") || sum(k)).map((k) => [k, sum(k), "step"]), [this._resultKey(from), sum("result"), "total"]];
    const series = (a, key) => new Map(tsRows(a[key], "wh"));
    if (phase === "past") {
      if (arrays.every((a) => a.actual && a.actual.t.length)) {
        items.push(...this._devItems(arrays, null, 50));
        items.push(["actual", arrays.reduce((s, a) => s + this._sum(series(a, "actual")), 0), "actual"]);
      }
      return { items };
    }
    if (phase !== "today") return { items };
    // what changed since only for arrays whose steps explain a forecast that is kept
    let level = sum("result"), weather = 0;
    for (const a of arrays) {
      if (!keeps(a)) continue;
      weather += this._sum(series(a, "forecast")) - Object.values(a.steps || {}).reduce((s, st) => s + (st.result || 0), 0);
    }
    // no subtotal after it: a whole day by the model alone is a number nobody meets or acts on
    if (Math.abs(weather) >= 50) items.push(["weather", weather, "step"]);
    level += weather;
    let corr = 0;
    for (const a of arrays) {
      const fc = series(a, "forecast");
      for (const [h, v] of series(a, "expected")) if (h + HOUR > now) corr += v - (fc.get(h) || 0);
    }
    const done = arrays.reduce((s, a) => s + this._done(a), 0);
    const end = arrays.reduce((s, a) => s + this._sum(this._main(a)), 0);
    // what is left after weather and correction is how far the measured hours fell from the forecast they had
    const measured = end - level - corr;
    // steps below 50 Wh would show as 0.0 kWh
    if (Math.abs(corr) >= 50) items.push(["corr", corr, "step"]);
    if (Math.abs(measured) >= 50) items.push(["measured", measured, "step"]);
    items.push(["expected", end, "total"]);
    return { items, split: { done, rest: end - done, until: now - (now % HOUR) } };
  }

  // a past day or hour: why the actual value differs from the forecast (views.day_view "deviation", explain.deviation),
  // in parts that add up to it; hours null = the whole day. Parts below `min` Wh would show as zero and are left out;
  // the actual value is drawn as its own bar, so the chain still ends there.
  _devItems(arrays, hours, min) {
    const keys = ["weather", "shade", "limit", "model", "open"], sum = Object.fromEntries(keys.map((k) => [k, 0]));
    let any = false;
    for (const a of arrays) {
      const dev = a.deviation || {};
      for (const h of hours || Object.keys(dev)) for (const k of keys) if (dev[h] && dev[h][k] !== undefined) { sum[k] += dev[h][k]; any = true; }
    }
    if (!any) return [];
    const name = (k) => `dev${k[0].toUpperCase()}${k.slice(1)}`;
    return keys.filter((k) => Math.abs(sum[k]) >= min).map((k) => [name(k), sum[k], "step"]);
  }

  // ------------------------------------------------------------ formatting

  // energy of the day under a clear sky, from the forecast steps
  _clear(arr) { let s = 0; for (const st of Object.values(arr.steps || {})) s += st.clear || 0; return s; }

  // the deviation in percent, coloured by its size in energy, not by its sign: both directions are a miss, and a
  // large share of a dark day's few hundred Wh says little. Measured against the clear-sky yield, so summer and
  // winter use the same scale.
  _dev(main, ref, clear) {
    const miss = Math.abs(main - ref), r = clear > 0 ? miss / clear : 0;
    const cls = r >= 0.25 ? "bad" : r >= 0.1 ? "warn" : "";
    const tip = clear > 0 ? ` title="${this._t.devHint(this._kwh(miss), Math.round(r * 100))}"` : "";
    return `<span class="${cls}"${tip}>${this._pct((main - ref) / ref)}</span>`;
  }

  _pct(v) { const r = Math.round(v * 100); return `${r > 0 ? "+" : r < 0 ? "−" : ""}${Math.abs(r)} %`; }
  _num(v, d) { return num(v, this._lang, d); }
  // headline values of the day get two decimals; forecasts, ranges and steps stay at one, so they claim no precision they lack
  _kwh(wh, digits = 1) { return kwh(wh, this._lang, digits); }
  // power scale in kW with as many decimals as the step needs, the unit on the top line
  _axis(w, step, last) { return `${this._num(w / 1000, step % 1000 === 0 ? 0 : step % 100 === 0 ? 1 : 2)}${last ? " kW" : ""}`; }
  _hm(ts) { return hm(ts, this._lang, this._data.time_zone, { hourCycle: "h23" }); }

  _style() {
    const d = this._dark;
    return `<style>
      :host { display: block; --nx-rail: ${d ? "rgba(255,255,255,.08)" : "rgba(0,0,0,.07)"}; --nx-good: ${d ? "#4CC77A" : "#2E9E5B"}; --nx-bad: ${d ? "#E0574A" : "#C83A2E"}; --nx-warn: ${d ? "#E8B03A" : "#B7791F"}; }
      .stack { display: flex; flex-direction: column; gap: 16px; }
      .card { background: var(--card-background-color); border-radius: var(--ha-card-border-radius, 12px); border: 1px solid var(--divider-color); }
      .pad { padding: 16px; }
      h3 { margin: 0 0 8px; font-size: 15px; font-weight: 500; }
      .muted { color: var(--secondary-text-color); } .small { font-size: 12px; }
      .help { color: var(--secondary-text-color); font-size: 12px; margin: 8px 0 0; line-height: 1.45; }
      .figs { display: flex; flex-wrap: wrap; gap: 12px 32px; }
      .fig { display: flex; flex-direction: column; gap: 2px; }
      .big { font-size: 22px; font-weight: 500; font-variant-numeric: tabular-nums; }
      .nav { display: flex; align-items: center; gap: 12px; flex-wrap: wrap; }
      .when { display: flex; flex-direction: column; min-width: 180px; text-align: center; }
      .when b { font-size: 18px; font-weight: 600; }
      .round { width: 40px; height: 40px; border-radius: 20px; border: 1px solid var(--divider-color); background: var(--card-background-color);
        color: var(--primary-text-color); font-size: 22px; line-height: 1; cursor: pointer; }
      .round:disabled { opacity: .35; cursor: default; }
      .chips { display: flex; flex-wrap: wrap; gap: 6px; margin-bottom: 8px; }
      .chip { min-height: 32px; padding: 0 14px; border-radius: 16px; border: 1px solid var(--divider-color); background: none; color: inherit; font: inherit; font-size: 13px; cursor: pointer; }
      .chip.on { background: var(--primary-color); border-color: var(--primary-color); color: var(--text-primary-color, #fff); }
      .wfhead { display: flex; justify-content: space-between; align-items: baseline; gap: 4px 12px; flex-wrap: wrap; margin-bottom: 4px; }
      .wfhead h3 { margin: 0; } .wsplit { margin-top: 6px; font-size: 13px; }
      svg { display: block; width: 100%; height: auto; }
      .ax { font-size: 10px; fill: var(--secondary-text-color); }
      .rail { stroke: var(--nx-rail); }
      .ref { fill: none; stroke: var(--primary-text-color); stroke-width: 1.6; stroke-dasharray: 5 4; opacity: .75; }
      .held { fill: none; stroke: var(--primary-text-color); stroke-width: 1.4; stroke-dasharray: 1.5 3; opacity: .6; }
      .bandarea { fill: #FF6A3D; fill-opacity: .12; stroke: #FF6A3D; stroke-opacity: .5; stroke-width: .8; stroke-dasharray: 2 2; }
      .nowline { stroke: var(--secondary-text-color); stroke-dasharray: 3 3; }
      .sel { fill: var(--primary-text-color); fill-opacity: .07; stroke: #FF6A3D; stroke-opacity: .6; rx: 4; }
      .hit { fill: transparent; cursor: pointer; } .hit:hover { fill: var(--primary-text-color); fill-opacity: .04; }
      .lshade { fill: var(--nx-bad); opacity: .8; } .lrefl { fill: #8B5CF6; opacity: .8; }
      .lshade.behind, .lrefl.behind { opacity: .22; } .lname { pointer-events: none; }
      .legend { display: flex; flex-wrap: wrap; gap: 4px 14px; font-size: 12px; color: var(--secondary-text-color); margin-top: 8px; }
      .legend span { display: inline-flex; align-items: center; gap: 5px; }
      .legend i { display: inline-block; } .legend .sw { width: 12px; height: 10px; border-radius: 3px; }
      .legend .ln { width: 18px; height: 0; border-top: 2px solid var(--primary-text-color); opacity: .75; }
      .legend .ln.dashed { border-top-style: dashed; } .legend .ln.dotted { border-top-style: dotted; }
      .bandsw { background: rgba(255,106,61,.15); border: 1px dashed rgba(255,106,61,.6); }
      .skysw { background: linear-gradient(90deg, ${d ? "rgb(70,76,86)" : "rgb(196,202,210)"}, #F5A524); }
      table { width: 100%; border-collapse: collapse; font-size: 13px; }
      th { text-align: left; font-weight: 500; color: var(--secondary-text-color); font-size: 12px; padding: 4px 6px; }
      td { padding: 6px; border-top: 1px solid var(--divider-color); vertical-align: middle; }
      .num { text-align: right; font-variant-numeric: tabular-nums; white-space: nowrap; }
      .gname { display: flex; align-items: center; gap: 6px; font-weight: 500; }
      .dot { display: inline-block; width: 10px; height: 10px; border-radius: 3px; }
      .ggrid { display: grid; grid-template-columns: repeat(auto-fill, minmax(min(100%, 360px), 1fr)); gap: 16px 28px; }
      .gitem { min-width: 0; } .gchart { margin-top: 6px; } .gchart.small .ax { font-size: 12px; }
      .ghead { display: flex; justify-content: space-between; align-items: baseline; gap: 8px; flex-wrap: wrap; }
      .gmain b { font-size: 16px; font-weight: 600; font-variant-numeric: tabular-nums; }
      .gfigs { display: flex; flex-wrap: wrap; gap: 2px 16px; font-size: 12px; font-variant-numeric: tabular-nums; }
      .gfig { white-space: nowrap; }
      .bad { color: var(--nx-bad); font-weight: 500; } .warn { color: var(--nx-warn); font-weight: 500; }
      .wfgrid { display: flex; flex-wrap: wrap; gap: 4px 32px; align-items: flex-start; }
      .wfmain { flex: 1 1 420px; min-width: 0; max-width: 640px; } .wfgrid .notes { flex: 1 1 260px; }
      .lshadesw { background: var(--nx-bad); opacity: .8; } .lreflsw { background: #8B5CF6; opacity: .8; }
      .wl { font-size: 12px; fill: var(--primary-text-color); } .wv { font-size: 12px; fill: var(--secondary-text-color); font-variant-numeric: tabular-nums; }
      .wf.start { fill: #F5A524; } .wf.total { fill: #FF6A3D; } .wf.actual { fill: #8B5CF6; }
      .wf.pos { fill: var(--nx-good); } .wf.neg { fill: var(--nx-bad); opacity: .85; }
      .wv.total, .wv.actual, .wv.start { fill: var(--primary-text-color); font-weight: 600; }
      .wc { stroke: var(--secondary-text-color); stroke-dasharray: 2 2; opacity: .6; }
      .notes { margin: 10px 0 0; padding-left: 18px; color: var(--secondary-text-color); font-size: 12px; line-height: 1.5; }
      .notes b { color: var(--primary-text-color); font-weight: 500; }
      .hbar { fill: var(--primary-text-color); fill-opacity: .09; }
      .sankeys { display: flex; flex-wrap: wrap; gap: 16px 32px; align-items: flex-start; }
      .sk { flex: 1 1 340px; min-width: 0; } .sk:first-child { flex-basis: 480px; } .sk svg { max-width: 640px; }
      .sub { margin: 4px 0 6px; text-transform: uppercase; letter-spacing: .06em; }
      .skl { font-size: 11px; fill: var(--primary-text-color); } .skv { font-size: 11px; fill: var(--secondary-text-color); font-variant-numeric: tabular-nums; }
      .skv.strong { fill: var(--primary-text-color); font-weight: 600; }
      .skr { stroke-opacity: .7; transition: stroke-opacity .15s; } .skr:hover { stroke-opacity: 1; }
      .skm { stroke: var(--primary-text-color); stroke-opacity: .5; stroke-dasharray: 2 2; }
      .skl-link { opacity: .55; transition: opacity .15s; } .skl-link:hover { opacity: .9; }
      .skfigs { display: flex; gap: 12px 32px; margin-top: 6px; }
      .hline { transition: stroke-opacity .15s; } .hline:hover { stroke-opacity: 1; stroke-width: 3; }
      .hfan { margin-top: 12px; }
      .convline { fill: none; stroke: var(--secondary-text-color); stroke-opacity: .5; stroke-width: 1.2; }
      .resline { stroke: var(--nx-good); stroke-dasharray: 4 3; stroke-width: 1.4; }
      .histsw { background: linear-gradient(90deg, #8B5CF6, #F5A524); } .hbarsw { background: var(--primary-text-color); opacity: .12; }
    </style>`;
  }
}

if (!customElements.get("noxcast-day")) customElements.define("noxcast-day", NoxcastDay);
