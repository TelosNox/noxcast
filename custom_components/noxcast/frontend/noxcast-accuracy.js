// Noxcast panel section "Forecast accuracy": day-ahead forecasts from the archive against what happened.
// Plain custom element, no build step. Data comes from the websocket command "noxcast/accuracy".
const { WS_SCHEMA, ask, errorText, esc, hm, hourCurve, hourStops, kwh, smoothPath, siteArg } = await import(new URL("./noxcast-common.js" + new URL(import.meta.url).search, import.meta.url).href);

const ACC_TEXT = {
  de: {
    outdated: "Noxcast wurde aktualisiert – bitte Seite neu laden",
    title: "Prognosegüte", days: "Tage", error: "Tagesfehler", bias: "Abweichung", noData: "Noch keine abgeschlossenen Tage im Archiv. Die Tagesprognose wird jeden Abend archiviert und nachts mit den Messwerten ergänzt.",
    source: "Wetterquelle", primary: "Ausgegebene Prognose", primaryOf: (m) => `Ausgegeben (${m})`, open_meteo: "Open-Meteo (früherer Vergleich)", all: "Alle Gruppen", allDays: "Alle Tage",
    switched: (d, a, b) => `Modelle gewechselt am ${d}: ${a} → ${b}`,
    range: "Zeitraum", perDay: "Prognose und Ist pro Tag", forecast: "Prognose", actual: "Ist", calendar: "Kalender",
    byWeather: "Nach Wetterlage", clear: "klar", mixed: "wechselhaft", overcast: "bedeckt", compare: "Modelle einzeln",
    sameDays: "Ausgegebene Prognose an denselben Tagen", hourly: "Stundenverlauf", curtailed: "Akku voll (evtl. abgeregelt)", issued: "erstellt",
    pick: "Tag im Diagramm oder Kalender anklicken", over: "zu hoch", under: "zu niedrig", kwh: "kWh",
    help: "Fehler = Summe der absoluten Tagesabweichungen geteilt durch die Summe der Ist-Werte. Abweichung > 0 heißt: im Mittel zu hoch prognostiziert. Die Wetterlage folgt aus der prognostizierten Einstrahlung im Verhältnis zum klaren Himmel.",
    cleaned: "Ohne markierte Tage", snow: "Schnee auf den Modulen", noOutput: "Kaum Ertrag (Ausfall oder sehr dunkel)",
    cleanedOf: (d, h) => [d ? `ohne ${d} ${d === 1 ? "Tag" : "Tage"}` : "", h ? `${h} Std. Akku voll` : ""].filter(Boolean).join(", "),
    cleanedHelp: "Markiert sind Tage, die das Lernen ausgelassen hat, weil Schnee auf den Modulen lag oder die Anlage fast nichts geliefert hat (ein Sensorausfall oder ein sehr dunkler Tag), und Stunden mit vollem Akku. Dort zeigt der Ist-Wert nicht, was die Sonne hergab. „Ohne markierte Tage“ rechnet den Fehler ohne diese Tage und ohne die Stunden mit vollem Akku. Der Tagesfehler bleibt die Zahl über alle Tage: Tage nur deshalb auszulassen, weil die Prognose weit danebenlag, würde ihn schönrechnen.",
    split: "Wetter oder Modell?", weatherPart: "Wetteranteil", modelPart: "Modellanteil", modelBias: "Modell-Abweichung",
    measured: "Mit gemessenem Wetter", splitDays: "Tage mit Satellitendaten",
    verdictWeather: "Der größte Teil des Fehlers kommt aus der Wettervorhersage. Mit dem tatsächlichen Wetter liegt das Modell deutlich näher am Ist.",
    verdictModel: "Der größere Teil des Fehlers bleibt auch mit gemessenem Wetter. Hier lohnt ein Blick auf Verschattung, Ausrichtung und Wirkungsgrad.",
    verdictBoth: "Wettervorhersage und Modell tragen etwa gleich viel zum Fehler bei.",
    splitHelp: "Für jede vergangene Stunde rechnet Noxcast das Modell noch einmal mit der Einstrahlung aus dem Satellitenarchiv. Wetteranteil = Prognose − Modell mit gemessenem Wetter, Modellanteil = Modell mit gemessenem Wetter − Ist. Beide Balken zusammen ergeben die Tagesabweichung in kWh. Der Modellanteil enthält auch die Messfehler des Satelliten: Seine Werte sind Flächenmittel und keine Messung am Dach, bei Nebel oder Hochnebel liegen sie oft deutlich daneben. Ein einzelner Tag sagt deshalb wenig über das Modell; aussagekräftig ist der Modellanteil über viele Tage.",
    band: "Trifft der Bereich P10–P90?", bandDays: "Ganze Tage", bandHours: "Einzelne Stunden",
    below: "darunter", inside: "im Bereich", above: "darüber", target: "Ziel",
    bandFew: (n, k) => `zu wenig Daten (${n} von ${k} Tagen)`, bandNone: "Noch keine Tage mit veröffentlichtem Bereich und Messwerten.",
    bandLeftOut: (n) => `${n} Tage ausgelassen (Akku voll, Grenze erreicht oder Messwert fehlt).`,
    bandHelp: "Der Bereich P10–P90 soll den Ist-Wert in etwa 8 von 10 Fällen einschließen, je etwa 1 von 10 darunter und darüber. Gezählt wird der Bereich, den die Tagesprognose am Vorabend veröffentlicht hat, für alle PV-Gruppen zusammen. Er wurde auf den Tagen davor gelernt, die Prüfung ist also ehrlich. Ausgelassen sind Stunden mit möglicher Abregelung oder an einer festen Grenze, und ein Tag mit solchen Stunden ganz. Unter 30 Tagen je Wetterlage sagt der Anteil wenig.",
    backtest: "Rückrechnung", hourError: "Stundenfehler",
    btSmaller: (p, vs) => `Fehler ${p} % kleiner als ${vs}`, btLarger: (p, vs) => `Fehler ${p} % größer als ${vs}`,
    btVsThen: "die Prognose damals", btVsNoMap: "ohne Verschattungskarte",
    btReplay: "Archivierte Tage, vorhergesagtes Wetter", btThen: "Prognose damals", btNow: "Heutiges Modell", btNoMap: "Ohne Verschattungskarte",
    btHoldout: "Ungelernte Tage, gemessenes Wetter", btUnseen: "Ungelernte Tage", btSeen: "Gelernte Tage",
    btPending: "Noch keine Rückrechnung. Sie läuft nachts nach dem Lernen.", btNoSat: "Dafür braucht es das Satellitenarchiv (Optionen der Integration).",
    btFew: (days, needed) => `Noch zu wenig Daten: ${days} von ${needed} Tagen.`,
    btHelp: "Die Prozentzahl zeigt, wie stark der Fehler gegenüber dem Vergleichswert schrumpft: 20 % → 18 % sind 10 % kleiner. Oben: Hätte das heutige Modell die archivierten Tage besser getroffen? Der Fehler der Wettervorhersage bleibt dabei enthalten. Unten: Das Modell lernt auf jedem zweiten Tag und wird auf den übrigen mit gemessener Einstrahlung geprüft; das zeigt, was die Verschattungskarte auf unbekannten Tagen bringt. Liegen die ungelernten Tage deutlich über den gelernten, merkt sich das Modell Zufälle. Die beiden Zahlen beantworten verschiedene Fragen und sind nicht direkt vergleichbar.",
    weekdays: ["Mo", "Di", "Mi", "Do", "Fr", "Sa", "So"],
    mcTitle: "Wettermodelle vergleichen", mcStart: "Vergleich starten", mcCombo: "Wettermodelle", mcRank: "Platz",
    mcIntro: "Welche Wettermodelle passen zu deiner Anlage? Noxcast holt für jedes Modell die Vortagsprognosen des letzten Jahres, rechnet sie mit deinem gelernten Modell durch und vergleicht mit der gemessenen Erzeugung, jedes Modell einzeln und jedes Paar gemittelt, wie in der Prognose, aber ohne die Regel für tiefe Wolken im Winter.",
    mcNever: "Noch kein Vergleich.", mcLast: (d, n, a, b) => `Verglichen am ${d}: ${n} Tage (${a} – ${b})`,
    mcRunning: (i, n) => (i < n ? `Läuft: Modell ${i + 1} von ${n} wird abgefragt …` : "Läuft: rechnet …"),
    mcCooldown: (d) => `Nächster Vergleich ab ${d} möglich.`, mcNotLearned: "Möglich nach dem ersten Lernlauf.",
    mcAdmin: "Starten können nur Administratoren.",
    mcFailed: (e) => `Letzter Versuch abgebrochen: ${e.replace(/[.\s]+$/, "")}. Das vorige Ergebnis bleibt, ein neuer Versuch ist sofort möglich.`,
    mcLimited: "Open-Meteo hat das Abfragelimit gemeldet. Die Prognose nutzt bis zu 24 Stunden lang die letzte Antwort; den Vergleich später erneut starten. Fragt weitere Software über dieselbe Internetverbindung bei Open-Meteo ab, teilt sie sich das Kontingent.",
    mcQuota: (n, calls) => `Ein Vergleich fragt ${n} Modelle je einmal für ein Jahr ab, nacheinander mit Pausen. Das kostet etwa ${calls} Aufrufe vom kostenlosen Kontingent von Open-Meteo (10.000 am Tag je Internetanschluss), Prognose und nächtliches Lernen brauchen etwa 100 bis 200 am Tag. Das Ergebnis ändert sich über Wochen kaum: Sinnvoll ist ein Vergleich etwa vierteljährlich oder nach Änderungen an der Anlage. Nach einem erfolgreichen Vergleich ist der nächste frühestens nach 7 Tagen möglich.`,
    mcFew: (n, k) => `Zu wenig Tage zum Vergleichen: ${n} von ${k}. Es zählen Tage mit Messwerten, die auch das Lernen nutzt.`,
    mcBest: (m, n) => `Deine Auswahl (${m}) ist die beste von ${n} Kombinationen. Kein Wechsel nötig.`,
    mcKeep: (b, e, m, f, r) => `${b} liegt mit ${e} vorn, deine Auswahl (${m}) mit ${f} auf Platz ${r}. Der Vorsprung ist nicht verlässlich: Auf Tagen, die bei der Auswahl nicht verwendet wurden, gewinnt die jeweils beste Kombination nicht sicher genug. Kein Wechsel nötig.`,
    mcChange: (b, e, m, f, s1, s2) => `${b} wäre besser: Tagesfehler ${e} statt ${f} mit deiner Auswahl (${m}). Die auf einer Hälfte der Tage beste Kombination gewinnt auch auf der anderen Hälfte, in ${s1} und ${s2} der Stichproben.`,
    mcWhere: "Die Wettermodelle stellst du unter Einstellungen → Geräte & Dienste → Noxcast → Konfigurieren ein.",
    mcUnscored: (m) => `Deine Auswahl (${m}) ließ sich nicht bewerten, weil ein Modell darin hier keine ausreichenden Daten hat.`,
    mcStale: (m) => `Seit diesem Vergleich hast du die Wettermodelle geändert (jetzt ${m}); die Empfehlung bezieht sich auf die damalige Auswahl. Ein neuer Vergleich für die aktuelle Auswahl ist möglich.`,
    mcRefused: { running: "Ein Vergleich läuft bereits.", cooldown: "Der nächste Vergleich ist noch gesperrt.", not_learned: "Erst nach dem ersten Lernlauf möglich." },
    mcYours: "deine Auswahl", mcShowAll: (n) => `Alle ${n} anzeigen`, mcShowLess: "Weniger anzeigen",
    mcByWeather: "Nach Wetterlage", mcByMonth: "Nach Monat", mcBestShort: "Beste",
    mcSkipped: "Nicht bewertet", mcNoData: "keine Daten für diesen Standort", mcCoverage: (p) => `nur ${p} der Stunden`,
    mcHelp: "Grundlage ist die Prognose, die jedes Modell 24 Stunden vor jeder Stunde abgegeben hat (Archiv früherer Modellläufe von Open-Meteo), gerechnet mit dem heute gelernten Modell. Bewertet werden nur Stunden, die auch das Lernen nutzt, und für alle Modelle dieselben. Die echte Prognose für einen Tag entsteht am Abend davor, mit kürzerem Vorlauf; die Fehler hier liegen daher etwas höher als oben; da alle Modelle denselben Vorlauf haben, sollte sich ihre Reihenfolge kaum ändern. Die Wetterlage eines Tages folgt hier aus der gemessenen Erzeugung im Verhältnis zur Erzeugung bei klarem Himmel. Damit nicht der Zufall gewinnt, wird ein Wechsel nur empfohlen, wenn die auf der einen Hälfte der Tage beste Kombination auch auf der anderen Hälfte gewinnt, in beide Richtungen.",
  },
  en: {
    outdated: "Noxcast was updated – please reload the page",
    title: "Forecast accuracy", days: "days", error: "Daily error", bias: "Bias", noData: "No completed days in the archive yet. The day-ahead forecast is archived every evening and completed with measurements at night.",
    source: "Weather source", primary: "Issued forecast", primaryOf: (m) => `Issued (${m})`, open_meteo: "Open-Meteo (earlier comparison)", all: "All arrays", allDays: "All days",
    switched: (d, a, b) => `Models changed on ${d}: ${a} → ${b}`,
    range: "Period", perDay: "Forecast and actual per day", forecast: "Forecast", actual: "Actual", calendar: "Calendar",
    byWeather: "By weather", clear: "clear", mixed: "mixed", overcast: "overcast", compare: "Models on their own",
    sameDays: "issued forecast on the same days", hourly: "Hourly", curtailed: "Battery full (possibly curtailed)", issued: "issued",
    pick: "Click a day in the chart or calendar", over: "too high", under: "too low", kwh: "kWh",
    help: "Error = sum of the absolute daily deviations divided by the sum of the actual values. Bias > 0 means forecast too high on average. The weather class follows from the forecast irradiance relative to a clear sky.",
    cleaned: "Without marked days", snow: "Snow on the modules", noOutput: "Almost no output (outage or very dark)",
    cleanedOf: (d, h) => [d ? `without ${d} ${d === 1 ? "day" : "days"}` : "", h ? `${h} h battery full` : ""].filter(Boolean).join(", "),
    cleanedHelp: "Marked are days that learning left out because snow lay on the modules or the system delivered almost nothing (a sensor outage or a very dark day), and hours with a full battery. There the actual value does not show what the sun gave. \"Without marked days\" computes the error without those days and without the hours with a full battery. The daily error stays the figure over all days: leaving days out only because the forecast was far off would flatter it.",
    split: "Weather or model?", weatherPart: "Weather part", modelPart: "Model part", modelBias: "Model bias",
    measured: "With measured weather", splitDays: "days with satellite data",
    verdictWeather: "Most of the error comes from the weather forecast. With the actual weather the model is much closer to what happened.",
    verdictModel: "The larger part of the error remains even with measured weather. Shading, orientation and efficiency are worth a look.",
    verdictBoth: "Weather forecast and model contribute about equally to the error.",
    splitHelp: "For every past hour Noxcast runs the model again on the irradiance from the satellite archive. Weather part = forecast − model on measured weather, model part = model on measured weather − actual. Both bars together are the daily deviation in kWh. The model part also contains the satellite's measurement errors: its values are area means, not a measurement on the roof, and in fog or low stratus they are often far off. A single day therefore says little about the model; the model part over many days is what counts.",
    band: "Does the P10–P90 range hold?", bandDays: "Whole days", bandHours: "Single hours",
    below: "below", inside: "inside", above: "above", target: "Target",
    bandFew: (n, k) => `not enough data (${n} of ${k} days)`, bandNone: "No days with a published range and measurements yet.",
    bandLeftOut: (n) => `${n} days left out (battery full, a limit reached or a measurement missing).`,
    bandHelp: "The P10–P90 range should hold the actual value in about 8 of 10 cases, with about 1 in 10 below and above. It counts the range the day-ahead forecast published the evening before, for all PV arrays together. It was learned on the days before, so the check is fair. Hours with possible curtailment or at a fixed limit are left out, and a day with such hours entirely. Below 30 days per weather class the share says little.",
    backtest: "Backtest", hourError: "Hourly error",
    btSmaller: (p, vs) => `Error ${p} % smaller than ${vs}`, btLarger: (p, vs) => `Error ${p} % larger than ${vs}`,
    btVsThen: "the forecast then", btVsNoMap: "without the shading map",
    btReplay: "Archived days, forecast weather", btThen: "Forecast then", btNow: "Today's model", btNoMap: "Without shading map",
    btHoldout: "Unlearned days, measured weather", btUnseen: "Unlearned days", btSeen: "Learned days",
    btPending: "No backtest yet. It runs at night after learning.", btNoSat: "This needs the satellite archive (options of the integration).",
    btFew: (days, needed) => `Not enough data yet: ${days} of ${needed} days.`,
    btHelp: "The percentage shows how much the error shrinks against the comparison: 20 % → 18 % is 10 % smaller. Above: would today's model have matched the archived days better? The error of the weather forecast stays in. Below: the model learns on every other day and is checked on the rest with measured irradiance; this shows what the shading map brings on unknown days. If the unlearned days lie well above the learned ones, the model memorises chance. The two figures answer different questions and cannot be compared directly.",
    weekdays: ["Mo", "Tu", "We", "Th", "Fr", "Sa", "Su"],
    mcTitle: "Compare weather models", mcStart: "Start comparison", mcCombo: "Weather models", mcRank: "Rank",
    mcIntro: "Which weather models suit your installation? Noxcast fetches each model's day-ahead forecasts of the past year, runs them through your learned model and compares them with the measured output, each model on its own and each pair averaged, as in the forecast, but without the rule for low cloud in winter.",
    mcNever: "No comparison yet.", mcLast: (d, n, a, b) => `Compared on ${d}: ${n} days (${a} – ${b})`,
    mcRunning: (i, n) => (i < n ? `Running: asking for model ${i + 1} of ${n} …` : "Running: computing …"),
    mcCooldown: (d) => `Next comparison possible from ${d}.`, mcNotLearned: "Possible after the first learning run.",
    mcAdmin: "Only administrators can start it.",
    mcFailed: (e) => `Last attempt stopped: ${e.replace(/[.\s]+$/, "")}. The previous result stays; a new attempt is possible right away.`,
    mcLimited: "Open-Meteo reported its request limit. The forecast uses the last answer for up to 24 hours; start the comparison again later. Other software asking Open-Meteo over the same internet connection shares the quota.",
    mcQuota: (n, calls) => `A comparison asks for ${n} models once each for a year, one after the other with pauses. That costs about ${calls} calls of Open-Meteo's free quota (10,000 a day per internet connection); the forecast and the nightly learning need about 100 to 200 a day. The result hardly changes over weeks: a comparison about every quarter or after changes to the installation is enough. After a successful comparison the next one is possible after 7 days at the earliest.`,
    mcFew: (n, k) => `Not enough days to compare: ${n} of ${k}. Days count with measurements that learning uses as well.`,
    mcBest: (m, n) => `Your choice (${m}) is the best of ${n} combinations. No change needed.`,
    mcKeep: (b, e, m, f, r) => `${b} leads with ${e}, your choice (${m}) ranks ${r} with ${f}. The lead is not reliable: on days not used for picking, the best combination does not win clearly enough. No change needed.`,
    mcChange: (b, e, m, f, s1, s2) => `${b} would be better: daily error ${e} instead of ${f} with your choice (${m}). The combination best on one half of the days also wins on the other half, in ${s1} and ${s2} of the resamples.`,
    mcWhere: "Weather models are set under Settings → Devices & services → Noxcast → Configure.",
    mcUnscored: (m) => `Your choice (${m}) could not be scored, because one of its models lacks enough data here.`,
    mcStale: (m) => `You changed the weather models since this comparison (now ${m}); the recommendation refers to the choice then. A new comparison for the current choice is possible.`,
    mcRefused: { running: "A comparison is already running.", cooldown: "The next comparison is not possible yet.", not_learned: "Possible after the first learning run." },
    mcYours: "your choice", mcShowAll: (n) => `Show all ${n}`, mcShowLess: "Show fewer",
    mcByWeather: "By weather", mcByMonth: "By month", mcBestShort: "Best",
    mcSkipped: "Not scored", mcNoData: "no data for this location", mcCoverage: (p) => `only ${p} of the hours`,
    mcHelp: "The basis is the forecast each model issued 24 hours before every hour (Open-Meteo's archive of earlier model runs), computed with today's learned model. Only hours that learning uses count, the same ones for all models. The real forecast for a day is made the evening before, with a shorter lead time; the errors here are therefore somewhat higher than above; as all models have the same lead, their order should hardly change. The weather of a day here follows from the measured output against the output under a clear sky. So that chance does not win, a change is recommended only when the combination that is best on one half of the days also wins on the other half, in both directions.",
  },
};

// "alt" sources of the archive: each Open-Meteo model when several are averaged; "open_meteo" on days
// archived next to a weather entity
const MODEL_NAMES = { icon_seamless: "ICON", icon_d2: "ICON-D2", icon_eu: "ICON-EU", icon_global: "ICON global",
  ecmwf_ifs: "ECMWF IFS", ecmwf_ifs025: "ECMWF IFS 0.25°", ecmwf_aifs025_single: "ECMWF AIFS", meteoswiss_icon_ch2: "ICON-CH2",
  meteofrance_seamless: "Météo-France", gfs_seamless: "GFS", knmi_seamless: "KNMI", ukmo_seamless: "UK Met Office",
  gem_seamless: "GEM", best_match: "Open-Meteo best match" };
const ALT_COLORS = ["var(--nx-alt)", "var(--nx-mix)", "#2EA36B", "#D0543C"];
const CLASSES = [["clear", 0.7, Infinity], ["mixed", 0.35, 0.7], ["overcast", -Infinity, 0.35]];

class NoxcastAccuracy extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({ mode: "open" });
    this._s = { range: 30, source: "primary", array: "all", day: null, allCombos: false };
    this.shadowRoot.addEventListener("click", (ev) => this._click(ev));
  }

  set hass(hass) {
    const first = !this._hass, dark = this._dark;
    this._hass = hass;
    if (first) this._load();
    else if (this._dark !== dark) this._render();
  }

  get _dark() { return !!(this._hass && this._hass.themes && this._hass.themes.darkMode); }
  get _t() { return ACC_TEXT[(this._hass.language || "en").slice(0, 2)] || ACC_TEXT.en; }
  get _lang() { return this._hass.language || "en"; }

  async _load() {
    try {
      // a request lost while the connection is rebuilt never answers: give up after 20 s and try again
      const data = await ask(this._hass, { type: "noxcast/accuracy", ...siteArg(this.site) });
      if (data.v !== WS_SCHEMA) { this._data = null; this._error = this._t.outdated; this._render(); return; }
      this._data = data;
      this._error = null;
      this._loadBacktest();
      this._loadModels();
    } catch (err) {
      this._error = errorText(err, this._hass.language);
      clearTimeout(this._retry);                // Noxcast may still be starting after a restart
      this._retry = setTimeout(() => { if (this.isConnected) this._load(); }, 10000);
    }
    this._render();
  }

  // the backtest comes separately and only adds a section: the tab works without it
  async _loadBacktest() {
    const data = await ask(this._hass, { type: "noxcast/backtest", ...siteArg(this.site) }).catch(() => null);
    this._bt = data && data.v === WS_SCHEMA ? data : null;
    if (this._bt) this._render();
  }

  // the weather model comparison comes separately as well; while it runs, ask again every few seconds
  async _loadModels() {
    clearTimeout(this._mcPoll);
    const data = await ask(this._hass, { type: "noxcast/weather_models", ...siteArg(this.site) }).catch(() => null);
    this._mc = data && data.v === WS_SCHEMA ? data : null;
    this._updateModels();
    const entry = this._mc && (this._mc.entries || [])[0];
    if (entry && entry.state.running) this._mcPoll = setTimeout(() => { if (this.isConnected) this._loadModels(); }, 5000);
  }

  async _startCompare() {
    this._mcStarting = true;
    this._updateModels();
    this._mcError = null;
    const answer = await ask(this._hass, { type: "noxcast/compare_weather_models", ...siteArg(this.site) }).catch((err) => { this._mcError = String((err && err.message) || err); });
    if (answer && !answer.started) this._mcError = (answer.reasons || []).map((r) => this._t.mcRefused[r] || r).join(" ");
    this._mcStarting = false;
    this._loadModels();
  }

  // ------------------------------------------------------------ evaluation

  // "primary" (the issued forecast) and every model archived on its own, in order of appearance. A day made
  // from one model alone counts for that model's chip (_fc), but adds no chip: with a single model throughout,
  // it would only repeat the issued forecast
  get _sources() {
    const entry = this._data && (this._data.entries || [])[0];
    const out = new Set(["primary"]);
    for (const d of (entry && entry.days) || []) for (const h of d.hours) for (const k of Object.keys(h.alt || {})) out.add(k);
    return [...out];
  }

  _label(src) {
    if (src === "primary") {
      const sets = this._modelSets();
      return sets.length === 1 && sets[0].models.length ? this._t.primaryOf(this._names(sets[0].models)) : this._t.primary;
    }
    return this._t[src] || MODEL_NAMES[src] || src;
  }

  _names(models) { return models.map((m) => MODEL_NAMES[m] || m).join(" + "); }

  // the weather models of the issued forecast within the chosen period: runs of days with the same models
  _modelSets() {
    const entry = this._data && (this._data.entries || [])[0];
    const days = this._inRange((entry && entry.days) || []);
    const out = [];
    for (const d of days) {
      const key = (d.models || []).join("+");
      if (!out.length || out[out.length - 1].key !== key) out.push({ key, models: d.models || [], from: d.date });
    }
    return out;
  }

  _color(src) {
    if (src === "primary") return "var(--nx-fc)";
    if (src === "measured") return "var(--nx-md)";
    const alts = this._sources.slice(1);
    return ALT_COLORS[Math.max(0, alts.indexOf(src)) % ALT_COLORS.length];
  }

  // forecast of one hour for the chosen source; null when that source has no value
  _fc(h, source, ids, day) {
    const pick = (f) => (ids.every((id) => id in f) ? ids.reduce((a, id) => a + f[id], 0) : null);
    if (source === "primary" || this._single(day, source)) return pick(h.forecast);
    return h.alt && h.alt[source] ? pick(h.alt[source].forecast || h.alt[source]) : null;
  }

  // the day's issued forecast came from this model alone
  _single(day, source) { return !!day && (day.models || []).length === 1 && day.models[0] === source; }

  // complete days: every hour has an actual value and a forecast of the source
  _days(source) {
    const entry = (this._data.entries || [])[0];
    if (!entry) return [];
    const ids = this._s.array === "all" ? entry.arrays.map((a) => a.id) : [this._s.array];
    const out = [];
    for (const d of entry.days) {
      let f = 0, a = 0, m = 0, ghi = 0, clear = 0, curtailed = 0, cf = 0, ca = 0, ok = d.hours.length >= 20, meas = true;
      for (const h of d.hours) {
        const fc = this._fc(h, source, ids, d);
        if (!ok || fc === null || !h.actual || !ids.every((id) => id in h.actual)) { ok = false; break; }
        const act = ids.reduce((s, id) => s + h.actual[id], 0);
        f += fc;
        a += act;
        // a full battery may have held the actual value down: the hour is left out of the error without marked days
        if (!h.curtailed) { cf += fc; ca += act; }
        if (meas && h.measured && ids.every((id) => id in h.measured)) m += ids.reduce((s, id) => s + h.measured[id], 0);
        else meas = false;
        ghi += h.ghi || 0; clear += h.clear || 0;
        if (h.curtailed) curtailed++;
      }
      // why learning left the day out, for the arrays shown: snow first, as in the data basis
      const why = ids.map((id) => (d.left_out || {})[id]).filter(Boolean);
      const left = why.includes("snow") ? "snow" : why.length ? "no_output" : null;
      if (ok && a > 0) out.push({ date: d.date, f, a, m: meas ? m : null, k: clear > 0 ? ghi / clear : null, curtailed, cf, ca, left, raw: d });
    }
    return out;
  }

  _inRange(days) {
    if (!days.length) return days;
    const last = new Date(`${days[days.length - 1].date}T12:00:00Z`);
    const from = new Date(last.getTime() - (this._s.range - 1) * 86400000).toISOString().slice(0, 10);
    return days.filter((d) => d.date >= from);
  }

  _score(days) {
    const a = days.reduce((s, d) => s + d.a, 0);
    if (!days.length || a <= 0) return { error: null, bias: null, n: days.length };
    return { error: days.reduce((s, d) => s + Math.abs(d.f - d.a), 0) / a, bias: days.reduce((s, d) => s + d.f - d.a, 0) / a, n: days.length };
  }

  // ------------------------------------------------------------ rendering

  _render() {
    const t = this._t;
    let body;
    if (this._error) body = `<div class="card pad">${esc(this._error)}</div>`;
    else if (!this._data) body = `<div class="pad muted">…</div>`;
    else {
      const all = this._days(this._s.source), days = this._inRange(all);
      body = days.length ? this._view(days) : `<div class="card pad">${t.noData}</div>${this._backtest()}${this._modelsSlot()}`;
    }
    this.shadowRoot.innerHTML = `${this._style()}<div class="stack">${this._controls()}${body}</div>`;
  }

  _controls() {
    const t = this._t, s = this._s;
    const entry = this._data && (this._data.entries || [])[0];
    const hasAlt = entry && this._sources.length > 1;
    const sets = this._modelSets().filter((x) => x.models.length);
    const switches = sets.slice(1).map((x, i) => `<span class="muted small">${t.switched(this._date(x.from), esc(this._names(sets[i].models)), esc(this._names(x.models)))}</span>`).join("");
    const chip = (key, val, label) => `<button class="chip ${s[key] === val ? "on" : ""}" data-set="${key}" data-val="${val}">${label}</button>`;
    const arrays = entry ? [chip("array", "all", t.all), ...entry.arrays.map((a) => chip("array", a.id, esc(a.name)))] : [];
    return `<div class="controls">
      <div class="group"><span class="muted small">${t.range}</span>${[14, 30, 90].map((r) => chip("range", r, `${r} ${t.days}`)).join("")}</div>
      ${hasAlt ? `<div class="group"><span class="muted small">${t.source}</span>${this._sources.map((src) => chip("source", src, esc(this._label(src)))).join("")}</div>` : ""}
      ${arrays.length > 2 ? `<div class="group">${arrays.join("")}</div>` : ""}
      ${hasAlt && switches ? `<div class="group">${switches}</div>` : ""}
    </div>`;
  }

  _view(days) {
    const t = this._t, sc = this._score(days);
    const sel = days.find((d) => d.date === this._s.day);
    const figs = [
      [t.error, this._pct(sc.error)], [t.bias, this._pct(sc.bias, true)], [t.days, String(sc.n)],
      [`${t.forecast} / ${t.actual}`, `${this._kwh(days.reduce((s, d) => s + d.f, 0))} / ${this._kwh(days.reduce((s, d) => s + d.a, 0))} ${t.kwh}`],
    ].map(([k, v]) => `<div class="fig"><span class="muted small">${k}</span><span class="big">${v}</span></div>`).join("");
    const marked = days.some((d) => d.left || d.curtailed);
    return `
      <section class="card pad"><div class="figs">${figs}${marked ? this._cleaned(days) : ""}</div><p class="help">${t.help}${marked ? ` ${t.cleanedHelp}` : ""}</p></section>
      <section class="card pad"><h3>${t.perDay}</h3>${this._bars(days)}</section>
      ${this._split(days)}
      ${this._band()}
      ${this._backtest()}
      ${this._modelsSlot()}
      <section class="card pad">${sel ? this._hourly(sel) : `<h3>${t.hourly}</h3><p class="muted">${t.pick}</p>`}</section>
      <div class="split">
        <section class="card pad"><h3>${t.calendar}</h3>${this._calendar(days)}</section>
        <section class="card pad grow"><h3>${t.byWeather}</h3>${this._weather(days)}</section>
        ${this._compare(days)}
      </div>`;
  }

  // the daily error without the days learning left out and without hours with a full battery
  _cleaned(days) {
    const t = this._t, kept = days.filter((d) => !d.left);
    const sc = this._score(kept.filter((d) => d.ca > 0).map((d) => ({ f: d.cf, a: d.ca })));
    const hours = kept.reduce((s, d) => s + d.curtailed, 0);
    return `<div class="fig"><span class="muted small">${t.cleaned}</span><span class="big">${this._pct(sc.error)}</span>
      <span class="muted small">${t.cleanedOf(days.length - kept.length, hours)}</span></div>`;
  }

  _mark(d) {
    const t = this._t;
    return d.left === "snow" ? t.snow : d.left ? t.noOutput : d.curtailed ? t.curtailed : "";
  }

  _bars(days) {
    const t = this._t, W = 720, H = 200, pad = 28;
    const max = Math.max(...days.map((d) => Math.max(d.f, d.a)), 1) * 1.08;
    const bw = (W - pad) / days.length;
    const y = (v) => H - 18 - (v / max) * (H - 30);
    const step = [500, 1000, 2000, 5000, 10000, 20000, 50000].find((s) => max / s <= 5) || 100000;
    let grid = "";
    for (let v = step; v < max; v += step) grid += `<line x1="${pad}" x2="${W}" y1="${y(v).toFixed(1)}" y2="${y(v).toFixed(1)}" class="rail"></line><text x="${pad - 4}" y="${(y(v) + 3).toFixed(1)}" text-anchor="end" class="ax">${this._kwh(v, 0)}</text>`;
    const bars = days.map((d, i) => {
      const x = pad + i * bw, err = (d.f - d.a) / d.a;
      const on = d.date === this._s.day;
      const mark = this._mark(d);
      const label = `${this._date(d.date)}: ${t.forecast} ${this._kwh(d.f)}, ${t.actual} ${this._kwh(d.a)} ${t.kwh} (${this._pct(err, true)})${mark ? ` – ${mark}` : ""}`;
      const ax = (x + bw * 0.15).toFixed(1), aw = (bw * 0.7).toFixed(1), ah = (H - 18 - y(d.a)).toFixed(1);
      return `<g data-day="${d.date}" class="hit"><title>${label}</title>
        <rect x="${ax}" y="${y(d.a).toFixed(1)}" width="${aw}" height="${ah}" rx="2" class="${on ? "abar on" : "abar"}"></rect>
        ${d.curtailed ? `<rect x="${ax}" y="${y(d.a).toFixed(1)}" width="${aw}" height="${ah}" rx="2" fill="url(#acc-hatch-day)"></rect>` : ""}
        ${d.left ? `<text x="${(x + bw / 2).toFixed(1)}" y="${Math.max(10, Math.min(y(d.a), y(d.f)) - 6).toFixed(1)}" text-anchor="middle" class="mark">${d.left === "snow" ? "❄" : "⊘"}</text>` : ""}
        <line x1="${(x + bw * 0.05).toFixed(1)}" x2="${(x + bw * 0.95).toFixed(1)}" y1="${y(d.f).toFixed(1)}" y2="${y(d.f).toFixed(1)}" stroke="${this._errColor(err)}" stroke-width="3" stroke-linecap="round"></line>
        <rect x="${x.toFixed(1)}" y="0" width="${bw.toFixed(1)}" height="${H}" fill="transparent"></rect></g>`;
    }).join("");
    const every = Math.ceil(days.length / 8);
    const labels = days.map((d, i) => (i % every ? "" : `<text x="${(pad + (i + 0.5) * bw).toFixed(1)}" y="${H - 4}" text-anchor="middle" class="ax">${this._date(d.date, true)}</text>`)).join("");
    const has = (key) => days.some((d) => (key === "curtailed" ? d.curtailed : d.left === key));
    const marks = [["snow", `<i class="glyph">❄</i>${t.snow}`], ["no_output", `<i class="glyph">⊘</i>${t.noOutput}`],
      ["curtailed", `<i class="sw" style="background:var(--nx-hatch)"></i>${t.curtailed}`]].filter(([k]) => has(k)).map(([, v]) => `<span>${v}</span>`).join("");
    return `<svg viewBox="0 0 ${W} ${H}" role="img" aria-label="${t.perDay}"><defs><pattern id="acc-hatch-day" width="6" height="6" patternUnits="userSpaceOnUse" patternTransform="rotate(45)"><rect width="3" height="6" fill="var(--nx-hatch)"></rect></pattern></defs>${grid}${bars}${labels}</svg>
      <div class="legend"><span><i class="sw abar"></i>${t.actual}</span><span><i class="sw line" style="background:${this._errColor(0)}"></i>${t.forecast} (${this._pct(0.05)})</span>
      <span><i class="sw line" style="background:${this._errColor(0.3)}"></i>${this._pct(0.3)}</span><span><i class="sw line" style="background:${this._errColor(0.8)}"></i>${this._pct(0.8)}</span>${marks}</div>`;
  }

  // deviation split: weather part (forecast − model on measured weather) and model part (that − actual)
  _split(days) {
    const t = this._t, sel = days.filter((d) => d.m !== null);
    if (sel.length < 3) return "";
    const a = sel.reduce((s, d) => s + d.a, 0);
    const wErr = sel.reduce((s, d) => s + Math.abs(d.f - d.m), 0) / a, mErr = sel.reduce((s, d) => s + Math.abs(d.m - d.a), 0) / a;
    const mBias = sel.reduce((s, d) => s + d.m - d.a, 0) / a;
    const verdict = wErr > 1.4 * mErr ? t.verdictWeather : mErr > 1.4 * wErr ? t.verdictModel : t.verdictBoth;
    const share = wErr + mErr > 0 ? wErr / (wErr + mErr) : 0.5;
    const figs = [[t.weatherPart, this._pct(wErr), "var(--nx-wx)"], [t.modelPart, this._pct(mErr), "var(--nx-md)"],
      [t.modelBias, this._pct(mBias, true), null], [t.splitDays, String(sel.length), null]]
      .map(([k, v, c]) => `<div class="fig"><span class="muted small">${c ? `<i class="dot" style="background:${c}"></i>` : ""}${k}</span><span class="big">${v}</span></div>`).join("");
    const W = 720, H = 180, pad = 34, mid = H / 2 - 6;
    // bars in kWh, not relative to each day's actual: a dark day's few hundred Wh would otherwise show as a huge share
    const span = Math.max(100, ...sel.flatMap((d) => [Math.abs(d.f - d.m), Math.abs(d.m - d.a)])) * 1.1;
    const y = (v) => mid - (Math.max(-span, Math.min(span, v)) / span) * (mid - 8);
    // signed kWh; a value that rounds to zero shows as plain 0 instead of "+0,0" or "-0,0"
    const dg = span < 2000 ? 2 : 1;
    const sk = (v) => { const s = this._kwh(v, dg); return /[1-9]/.test(s) ? `${v > 0 ? "+" : ""}${s}` : this._kwh(0, dg); };
    const bw = (W - pad) / sel.length;
    const ticks = [-span / 2, span / 2].map((v) => `<line x1="${pad}" x2="${W}" y1="${y(v).toFixed(1)}" y2="${y(v).toFixed(1)}" class="rail"></line>
      <text x="${pad - 4}" y="${(y(v) + 3).toFixed(1)}" text-anchor="end" class="ax">${sk(v)}</text>`).join("");
    const bars = sel.map((d, i) => {
      const x = pad + i * bw, w = d.f - d.m, m = d.m - d.a, on = d.date === this._s.day;
      const bar = (v, x0, cls) => `<rect x="${x0.toFixed(1)}" y="${Math.min(y(v), mid).toFixed(1)}" width="${(bw * 0.36).toFixed(1)}" height="${Math.max(1, Math.abs(y(v) - mid)).toFixed(1)}" rx="2" class="${cls}${on ? " on" : ""}"></rect>`;
      return `<g data-day="${d.date}" class="hit"><title>${this._date(d.date)}: ${t.weatherPart} ${sk(w)}, ${t.modelPart} ${sk(m)} ${t.kwh}</title>
        ${bar(w, x + bw * 0.12, "wx")}${bar(m, x + bw * 0.52, "md")}
        <rect x="${x.toFixed(1)}" y="0" width="${bw.toFixed(1)}" height="${H}" fill="transparent"></rect></g>`;
    }).join("");
    const every = Math.ceil(sel.length / 8);
    const labels = sel.map((d, i) => (i % every ? "" : `<text x="${(pad + (i + 0.5) * bw).toFixed(1)}" y="${H - 2}" text-anchor="middle" class="ax">${this._date(d.date, true)}</text>`)).join("");
    return `<section class="card pad"><h3>${t.split}</h3>
      <div class="figs">${figs}</div>
      <div class="share"><div style="width:${(share * 100).toFixed(0)}%"></div></div>
      <p class="verdict">${verdict}</p>
      <svg viewBox="0 0 ${W} ${H}" role="img" aria-label="${t.split}">${ticks}<line x1="${pad}" x2="${W}" y1="${mid}" y2="${mid}" class="zero"></line>
        <text x="${pad - 4}" y="${mid + 3}" text-anchor="end" class="ax">0</text>${bars}${labels}</svg>
      <div class="legend"><span><i class="sw" style="background:var(--nx-wx)"></i>${t.weatherPart}</span><span><i class="sw" style="background:var(--nx-md)"></i>${t.modelPart}</span>
        <span>${t.kwh}, &gt; 0 = ${t.over}</span></div>
      <p class="help">${t.splitHelp}</p></section>`;
  }

  // the model against the past: forecast then vs. today's model, unlearned vs. learned days, each with the baseline
  _backtest() {
    const t = this._t, entry = this._bt && (this._bt.entries || [])[0];
    if (!entry) return "";
    if (!entry.replay && !entry.holdout) return `<section class="card pad"><h3>${t.backtest}</h3><p class="muted">${t.btPending}</p></section>`;
    const pick = (part) => part && (this._s.array === "all" ? part.total : (part.arrays || {})[this._s.array]);
    const pc = (v, signed = false) => (v === null || v === undefined ? "–" : `${signed && v > 0 ? "+" : ""}${(v * 100).toLocaleString(this._lang, { minimumFractionDigits: 1, maximumFractionDigits: 1 })} %`);
    const row = (label, m, on) => `<tr${on ? ` class="on"` : ""}><td>${label}</td><td class="num">${pc(m.day_error)}</td><td class="num">${pc(m.hour_error)}</td><td class="num">${pc(m.bias, true)}</td></tr>`;
    const gain = (m, base, key, vs) => {
      if (!m[key] || !base[key]) return "";
      const g = 1 - m[key] / base[key];
      return ` · <b class="${g >= 0 ? "good" : "bad"}">${(g >= 0 ? t.btSmaller : t.btLarger)(Math.abs(Math.round(g * 100)), vs)}</b>`;
    };
    const fig = (label, m, key, name, detail) => `<div class="fig"><span class="muted small">${label} (${m.days} ${t.days}, ${m.hours} h)</span>
      <span class="big">${pc(m[key])} <span class="muted small">${name}</span></span><span class="small muted">${detail}</span></div>`;
    const missing = (label, r) => `<div class="fig"><span class="muted small">${label}</span><span class="small">${r.reason === "no_satellite" ? t.btNoSat : t.btFew(r.days, r.needed)}</span></div>`;
    const rep = pick(entry.replay), hold = pick(entry.holdout), figs = [], rows = [];
    const group = (label) => `<tr><th colspan="4">${label}</th></tr>`;
    if (rep && rep.status === "ok") {
      figs.push(fig(t.btReplay, rep.now, "day_error", t.error, `${t.btThen} ${pc(rep.then.day_error)}${gain(rep.now, rep.then, "day_error", t.btVsThen)} · ${t.btNoMap} ${pc(rep.baseline.day_error)}`));
      rows.push(group(t.btReplay), row(t.btThen, rep.then), row(t.btNow, rep.now, true), row(t.btNoMap, rep.baseline));
    } else if (rep) figs.push(missing(t.btReplay, rep));
    if (hold && hold.status === "ok") {
      figs.push(fig(t.btHoldout, hold.holdout, "hour_error", t.hourError, `${t.btSeen} ${pc(hold.in_sample.hour_error)} · ${t.btNoMap} ${pc(hold.baseline.hour_error)}${gain(hold.holdout, hold.baseline, "hour_error", t.btVsNoMap)}`));
      rows.push(group(t.btHoldout), row(t.btUnseen, hold.holdout, true), row(t.btSeen, hold.in_sample), row(t.btNoMap, hold.baseline));
    } else if (hold) figs.push(missing(t.btHoldout, hold));
    const table = rows.length ? `<table class="btable"><thead><tr><th></th><th class="num">${t.error}</th><th class="num">${t.hourError}</th><th class="num">${t.bias}</th></tr></thead><tbody>${rows.join("")}</tbody></table>` : "";
    return `<section class="card pad"><h3>${t.backtest}</h3><div class="figs">${figs.join("")}</div>${table}<p class="help">${t.btHelp}</p></section>`;
  }

  // the comparison polls every few seconds while it runs. Rebuilding the whole view each time would make it flicker
  // and redraw every chart: while nothing but the progress changes, only the status line and the button are updated,
  // and the section is rebuilt only when what it shows changes (a result, an error, the view of the pairs)
  _modelsSlot() {
    this._mcShown = this._mcKey();
    return `<div id="nx-models" class="slot">${this._models()}</div>`;
  }

  _mcKey() {
    const entry = this._mc && (this._mc.entries || [])[0];
    if (!entry) return "";
    const r = entry.result, st = entry.state;
    return JSON.stringify([r && r.computed_at, r && r.status, entry.current, entry.candidates.length, st.error, st.limited, this._mcError, this._s.allCombos]);
  }

  _updateModels() {
    const slot = this.shadowRoot.getElementById("nx-models");
    if (!slot) { this._render(); return; }
    const key = this._mcKey(), status = this.shadowRoot.getElementById("nx-mc-status"), button = slot.querySelector('[data-act="compare"]');
    if (key === this._mcShown && status && button) {
      const head = this._mcHead((this._mc.entries || [])[0]);
      status.innerHTML = head.text;
      button.disabled = !head.can;
      return;
    }
    this._mcShown = key;
    slot.innerHTML = this._models();
  }

  // the status line above the comparison and whether it can be started now
  _mcHead(entry) {
    const t = this._t, st = entry.state, r = entry.result, admin = !!(this._hass.user && this._hass.user.is_admin);
    const day = (ts) => new Date(ts * 1000).toLocaleDateString(this._lang, { day: "numeric", month: "short", year: "numeric" });
    const iso = (key) => new Date(`${key}T12:00:00Z`).toLocaleDateString(this._lang, { day: "numeric", month: "short", year: "numeric" });
    let status;
    if (st.running || this._mcStarting) status = t.mcRunning(st.done || 0, st.total || entry.candidates.length);
    else if (entry.blocked === "cooldown") status = t.mcCooldown(day(entry.until));
    else if (entry.blocked === "not_learned") status = t.mcNotLearned;
    else if (!admin) status = t.mcAdmin;
    const last = r && r.first ? t.mcLast(day(r.computed_at), r.days, iso(r.first), iso(r.last)) : r ? day(r.computed_at) : t.mcNever;
    return { text: `${last}${status ? `<br><span class="muted">${status}</span>` : ""}`, can: admin && !entry.blocked && !this._mcStarting };
  }

  // which weather models suit the installation: the hindcast of every model and pair (hindcast.py)
  _models() {
    const t = this._t, entry = this._mc && (this._mc.entries || [])[0];
    if (!entry) return "";
    const st = entry.state, r = entry.result;
    const pc = (v, signed = false) => (v === null || v === undefined ? "–" : `${signed && v > 0 ? "+" : ""}${(v * 100).toLocaleString(this._lang, { minimumFractionDigits: 1, maximumFractionDigits: 1 })} %`);
    const h = this._mcHead(entry);
    const head = `<div class="mchead"><span class="small" id="nx-mc-status">${h.text}</span>
      <button class="btn" data-act="compare"${h.can ? "" : " disabled"}>${t.mcStart}</button></div>`;
    const failed = (st.error ? `<p class="note warn">${esc(t.mcFailed(st.error))}${st.limited ? `<br>${t.mcLimited}` : ""}</p>` : "")
      + (this._mcError ? `<p class="note warn">${esc(this._mcError)}</p>` : "");
    // a call counts per two weeks of data: a year is about 26
    const quota = `<p class="help">${t.mcQuota(entry.candidates.length, entry.candidates.length * 26)}</p>`;
    const intro = `<p class="help" style="margin-top:0">${t.mcIntro}</p>`;
    if (!r) return `<section class="card pad"><h3>${t.mcTitle}</h3>${intro}${head}${failed}${quota}</section>`;
    if (r.status !== "ok") {
      const why = r.status === "not_enough_data" ? t.mcFew(r.days || 0, r.needed || 0) : t.mcNotLearned;
      return `<section class="card pad"><h3>${t.mcTitle}</h3>${intro}${head}${failed}<p class="note">${why}</p>${this._skipped(r)}${quota}</section>`;
    }

    const combos = r.combos, mine = combos.find((c) => c.models.join("+") === r.current.join("+"));
    const best = combos[0], rec = r.recommendation, name = (c) => esc(this._names(c.models));
    const same = (a, b) => [...a].sort().join("+") === [...b].sort().join("+");
    const stale = same(r.current, entry.current) ? "" : `<p class="note">${t.mcStale(esc(this._names(entry.current)))}</p>`;
    let verdict;
    if (!rec || !mine) verdict = `<p class="note">${t.mcUnscored(esc(this._names(r.current)))}</p>`;
    else if (rec.verdict === "current_best") verdict = `<p class="note good">${t.mcBest(name(mine), combos.length)}</p>`;
    else if (rec.verdict === "change") verdict = `<p class="note good">${t.mcChange(name(best), pc(best.day_error), name(mine), pc(mine.day_error),
      ...rec.checks.map((c) => `${Math.round(c.share * 100)} %`))} ${t.mcWhere}</p>`;
    else verdict = `<p class="note">${t.mcKeep(name(best), pc(best.day_error), name(mine), pc(mine.day_error), rec.current_rank)}</p>`;

    const limit = 10, shown = this._s.allCombos ? combos : combos.filter((c, i) => i < limit || c === mine);
    const rows = shown.map((c) => {
      const yours = c === mine;
      return `<tr${yours ? ` class="on"` : ""}><td class="num">${combos.indexOf(c) + 1}</td><td>${name(c)}${yours ? ` <span class="muted small">(${t.mcYours})</span>` : ""}</td>
        <td class="num">${pc(c.day_error)}</td><td class="num">${pc(c.bias, true)}</td><td class="num">${pc(c.hour_error)}</td><td>${this._meter(c.day_error)}</td></tr>`;
    }).join("");
    const more = combos.length > limit ? `<button class="link" data-act="combos">${this._s.allCombos ? t.mcShowLess : t.mcShowAll(combos.length)}</button>` : "";
    const table = `<table><thead><tr><th class="num">${t.mcRank}</th><th>${t.mcCombo}</th><th class="num">${t.error}</th><th class="num">${t.bias}</th>
      <th class="num">${t.hourError}</th><th></th></tr></thead><tbody>${rows}</tbody></table>${more}`;

    // where the difference lies: by weather class and by month, the choice against the best
    const pair = mine && mine !== best ? [mine, best] : [best];
    const label = (c) => (c === mine ? t.mcYours : t.mcBestShort);
    const cls = `<table><thead><tr><th></th>${pair.map((c) => `<th class="num" title="${name(c)}">${label(c)}</th>`).join("")}<th class="num">${t.days}</th></tr></thead><tbody>
      ${["clear", "mixed", "overcast"].map((k) => `<tr><td>${t[k]}</td>${pair.map((c) => `<td class="num">${pc(c.classes[k].day_error)} <span class="muted small">${pc(c.classes[k].bias, true)}</span></td>`).join("")}
      <td class="num">${pair[0].classes[k].days}</td></tr>`).join("")}</tbody></table>`;
    return `<section class="card pad"><h3>${t.mcTitle}</h3>${intro}${head}${failed}${stale}${verdict}${table}
      <div class="split" style="margin-top:12px">
        <div class="grow"><h3>${t.mcByWeather}</h3>${cls}</div>
        <div class="grow"><h3>${t.mcByMonth}</h3>${this._monthChart(pair, label)}</div>
      </div>${this._skipped(r)}<p class="help">${t.mcHelp}</p>${quota}</section>`;
  }

  _skipped(r) {
    const t = this._t, pct = (v) => `${Math.round(v * 100)} %`;
    if (!r.skipped || !r.skipped.length) return "";
    const items = r.skipped.map((s) => `${esc(MODEL_NAMES[s.model] || s.model)} (${esc(s.error || (s.reason === "no_data" ? t.mcNoData : t.mcCoverage(pct(s.coverage))))})`);
    return `<p class="help">${t.mcSkipped}: ${items.join(", ")}</p>`;
  }

  // daily error per month of the choice and the best combination
  _monthChart(pair, label) {
    const months = Object.keys(pair[0].months).sort();
    if (months.length < 2) return "";
    const W = 360, H = 150, pad = 34, x = (i) => pad + (i + 0.5) * ((W - pad) / months.length);
    const vals = pair.flatMap((c) => months.map((m) => (c.months[m] || {}).day_error).filter((v) => v !== null && v !== undefined));
    const max = Math.max(0.1, ...vals) * 1.1, y = (v) => H - 18 - (v / max) * (H - 28);
    const colors = ["var(--nx-fc)", "var(--nx-alt)"];
    const step = [0.05, 0.1, 0.2, 0.5].find((s) => max / s <= 4) || 1;
    let grid = "";
    for (let v = step; v < max; v += step) grid += `<line x1="${pad}" x2="${W}" y1="${y(v).toFixed(1)}" y2="${y(v).toFixed(1)}" class="rail"></line><text x="${pad - 4}" y="${(y(v) + 3).toFixed(1)}" text-anchor="end" class="ax">${this._pct(v)}</text>`;
    const lines = pair.map((c, k) => {
      const pts = months.map((m, i) => [i, (c.months[m] || {}).day_error]).filter(([, v]) => v !== null && v !== undefined);
      return `${pts.length > 1 ? `<path d="${smoothPath(pts.map(([i, v]) => [x(i), y(v)]))}" fill="none" stroke="${colors[k]}" stroke-width="2"${k ? ` stroke-dasharray="4 3"` : ""}></path>` : ""}
        ${pts.map(([i, v]) => `<circle cx="${x(i).toFixed(1)}" cy="${y(v).toFixed(1)}" r="2.5" fill="${colors[k]}"><title>${months[i]}: ${this._pct(v)}</title></circle>`).join("")}`;
    }).join("");
    const every = Math.ceil(months.length / 6);
    const labels = months.map((m, i) => (i % every ? "" : `<text x="${x(i).toFixed(1)}" y="${H - 4}" text-anchor="middle" class="ax">${new Date(`${m}-15T12:00:00Z`).toLocaleDateString(this._lang, { month: "short" })}</text>`)).join("");
    const legend = pair.map((c, k) => `<span><i class="sw line" style="background:${colors[k]}"></i>${label(c)}: ${esc(this._names(c.models))}</span>`).join("");
    return `<svg viewBox="0 0 ${W} ${H}" role="img" aria-label="${this._t.mcByMonth}">${grid}${lines}${labels}</svg><div class="legend">${legend}</div>`;
  }


  _calendar(days) {
    const t = this._t, by = new Map(days.map((d) => [d.date, d]));
    const first = new Date(`${days[0].date}T12:00:00Z`), last = new Date(`${days[days.length - 1].date}T12:00:00Z`);
    const start = new Date(first.getTime() - ((first.getUTCDay() + 6) % 7) * 86400000);
    const weeks = Math.ceil(((last - start) / 86400000 + 1) / 7);
    const c = 16, g = 3, left = 22, W = left + weeks * (c + g), H = 7 * (c + g) + 2;
    let cells = "";
    for (let w = 0; w < weeks; w++) for (let wd = 0; wd < 7; wd++) {
      const day = new Date(start.getTime() + (w * 7 + wd) * 86400000);
      if (day > last) continue;
      const key = day.toISOString().slice(0, 10), d = by.get(key);
      const fill = d ? this._errColor((d.f - d.a) / d.a) : "var(--nx-empty)";
      cells += `<rect x="${left + w * (c + g)}" y="${wd * (c + g)}" width="${c}" height="${c}" rx="3" fill="${fill}"${d ? ` data-day="${key}" class="hit${key === this._s.day ? " selcell" : ""}"` : ""}>${d ? `<title>${this._date(key)}: ${this._pct((d.f - d.a) / d.a, true)}${this._mark(d) ? ` – ${this._mark(d)}` : ""}</title>` : ""}</rect>`;
    }
    const wdLabels = [0, 2, 4, 6].map((wd) => `<text x="0" y="${wd * (c + g) + 12}" class="ax">${t.weekdays[wd]}</text>`).join("");
    return `<svg viewBox="0 0 ${W} ${H}" style="width:${Math.round(W * 1.4)}px;max-width:100%" role="img" aria-label="${t.calendar}">${wdLabels}${cells}</svg>`;
  }

  _hourly(day) {
    const t = this._t, entry = this._data.entries[0];
    const ids = this._s.array === "all" ? entry.arrays.map((a) => a.id) : [this._s.array];
    const hours = day.raw.hours.filter((h) => h.actual);
    const series = this._sources.filter((src) => !this._single(day.raw, src))
      .map((src) => [src, hours.map((h) => this._fc(h, src, ids, day.raw))]).filter(([, v]) => v.some((x) => x !== null));
    const actual = hours.map((h) => ids.reduce((s, id) => s + (h.actual[id] || 0), 0));
    const measured = hours.map((h) => (h.measured && ids.every((id) => id in h.measured) ? ids.reduce((s, id) => s + h.measured[id], 0) : null));
    if (measured.some((x) => x !== null)) series.push(["measured", measured]);
    const lit = hours.map((h, i) => actual[i] > 1 || series.some(([, v]) => (v[i] || 0) > 1));
    const i0 = Math.max(0, lit.indexOf(true) - 1), i1 = Math.min(hours.length - 1, lit.lastIndexOf(true) + 1);
    const W = 720, H = 200, pad = 28, n = i1 - i0 + 1, bw = (W - pad) / n;
    const max = Math.max(...actual.slice(i0, i1 + 1), ...series.flatMap(([, v]) => v.slice(i0, i1 + 1).map((x) => x || 0)), 1) * 1.1;
    const y = (v) => H - 18 - (v / max) * (H - 30);
    let svg = "";
    for (let i = i0; i <= i1; i++) {
      const x = pad + (i - i0) * bw, h = hours[i];
      if (h.curtailed) svg += `<rect x="${x.toFixed(1)}" y="0" width="${bw.toFixed(1)}" height="${H - 18}" fill="url(#acc-hatch)"></rect>`;
      svg += `<rect x="${(x + bw * 0.15).toFixed(1)}" y="${y(actual[i]).toFixed(1)}" width="${(bw * 0.7).toFixed(1)}" height="${(H - 18 - y(actual[i])).toFixed(1)}" rx="2" class="abar"><title>${this._hm(h.t)} ${t.actual} ${Math.round(actual[i])} Wh</title></rect>`;
      svg += `<text x="${(x + bw / 2).toFixed(1)}" y="${H - 4}" text-anchor="middle" class="ax">${this._hm(h.t).slice(0, 2)}</text>`;
    }
    // smooth through the hour middles and from zero where production begins, as every PV curve; counted in bar
    // positions, since the listed hours may have gaps. An hour without a value (left out of learning) breaks the
    // line: its neighbours end at their middles instead of falling to a zero that was never measured
    for (const [src, v] of series) {
      const missing = (i) => i >= i0 && i <= i1 && v[i] === null, runs = [];
      for (let i = i0; i <= i1; i++) {
        if (v[i] === null) continue;
        if (!runs.length || missing(i - 1)) runs.push([]);
        runs[runs.length - 1].push(i);
      }
      for (const run of runs) {
        const stops = hourStops(run, (i) => (v[i] || 0) > 1, 1), first = run[0], last = run[run.length - 1];
        if (stops.length && stops[0][1] === null && stops[0][0] === first && missing(first - 1)) stops.shift();
        if (stops.length && stops.at(-1)[1] === null && stops.at(-1)[0] === last + 1 && missing(last + 1)) stops.pop();
        const pts = hourCurve(stops, (i) => v[i]).map(([k, w]) => [pad + (k - i0) * bw, y(w)]);
        if (pts.length > 1) svg += `<path d="${smoothPath(pts)}" fill="none" stroke="${this._color(src)}" stroke-width="2" stroke-linejoin="round"${src === "primary" ? "" : ` stroke-dasharray="4 3"`}></path>`;
      }
    }
    const sums = series.map(([src, v]) => `<span><i class="sw line" style="background:${this._color(src)}"></i>${src === "measured" ? t.measured : esc(this._label(src))} ${this._kwh(v.reduce((a, x) => a + (x || 0), 0))}</span>`).join("");
    const issued = day.raw.issued ? ` · ${t.issued} ${new Date(day.raw.issued).toLocaleString(this._lang, { timeZone: this._data.time_zone, dateStyle: "short", timeStyle: "short" })}` : "";
    return `<h3>${t.hourly} ${this._date(day.date)}<span class="muted small">${issued}</span></h3>
      <svg viewBox="0 0 ${W} ${H}" role="img" aria-label="${t.hourly}"><defs><pattern id="acc-hatch" width="6" height="6" patternUnits="userSpaceOnUse" patternTransform="rotate(45)"><rect width="3" height="6" fill="var(--nx-hatch)"></rect></pattern></defs>${svg}</svg>
      <div class="legend"><span><i class="sw abar"></i>${t.actual} ${this._kwh(actual.reduce((a, x) => a + x, 0))}</span>${sums}
      ${day.curtailed ? `<span><i class="sw" style="background:var(--nx-hatch)"></i>${t.curtailed}</span>` : ""}</div>`;
  }

  _weather(days) {
    const t = this._t;
    const rows = CLASSES.map(([name, lo, hi]) => {
      const sel = days.filter((d) => d.k !== null && d.k >= lo && d.k < hi);
      const sc = this._score(sel);
      return `<tr><td>${t[name]}</td><td class="num">${sel.length}</td><td class="num">${this._pct(sc.error)}</td>
        <td class="num">${this._pct(sc.bias, true)}</td><td>${this._meter(sc.error)}</td></tr>`;
    }).join("");
    return `<table><thead><tr><th></th><th class="num">${t.days}</th><th class="num">${t.error}</th><th class="num">${t.bias}</th><th></th></tr></thead><tbody>${rows}</tbody></table>`;
  }

  // how often the actual value fell below, inside or above the published range (band.coverage), per weather class
  _band() {
    const t = this._t, cov = ((this._data.entries || [])[0] || {}).band;
    if (!cov) return "";
    const head = `<thead><tr><th></th><th class="num">${t.days}</th><th class="num">${t.below}</th><th class="num">${t.inside}</th><th class="num">${t.above}</th></tr></thead>`;
    const [lo, mid, hi] = cov.target;
    const target = `<tr class="muted"><td>${t.target}</td><td></td><td class="num">${this._pct(lo)}</td><td class="num">${this._pct(mid)}</td><td class="num">${this._pct(hi)}</td></tr>`;
    const table = (rows) => {
      const body = ["all", "clear", "mixed", "overcast"].filter((k) => rows[k]).map((k) => {
        const r = rows[k], name = k === "all" ? t.allDays : t[k];
        if (r.days < cov.min_days) return `<tr><td>${name}</td><td class="num">${r.days}</td><td colspan="3" class="muted">${t.bandFew(r.days, cov.min_days)}</td></tr>`;
        const cells = ["below", "inside", "above"].map((x) => `<td class="num">${this._pct(r[x] / r.n)}</td>`).join("");
        return `<tr><td>${name}</td><td class="num">${r.days}</td>${cells}</tr>`;
      }).join("");
      return `<table>${head}<tbody>${body}${target}</tbody></table>`;
    };
    const parts = [[t.bandDays, cov.days], [t.bandHours, cov.hours]].filter(([, rows]) => Object.keys(rows || {}).length);
    const content = parts.length
      ? `<div class="split">${parts.map(([title, rows]) => `<div class="grow"><h4>${title}</h4>${table(rows)}</div>`).join("")}</div>`
      : `<p class="muted">${t.bandNone}</p>`;
    const left = cov.left_out ? `<p class="muted small">${t.bandLeftOut(cov.left_out)}</p>` : "";
    return `<section class="card pad"><h3>${t.band}</h3>${content}${left}<p class="help">${t.bandHelp}</p></section>`;
  }

  // each model on its own against the main source (their mean) on the days the model was archived
  _compare(days) {
    const t = this._t, shown = new Set(days.map((d) => d.date));
    const prim = new Map(this._days("primary").filter((d) => shown.has(d.date)).map((d) => [d.date, d]));
    const rows = this._sources.slice(1).map((src) => {
      const own = this._inRange(this._days(src)).filter((d) => prim.has(d.date));
      if (own.length < 3) return "";
      const sc = this._score(own), base = this._score(own.map((d) => prim.get(d.date)));
      return `<tr${src === this._s.source ? ` class="on"` : ""}><td>${esc(this._label(src))}</td><td class="num">${own.length}</td>
        <td class="num">${this._pct(sc.error)}</td><td class="num">${this._pct(sc.bias, true)}</td><td class="num">${this._pct(base.error)}</td><td>${this._meter(sc.error)}</td></tr>`;
    }).join("");
    if (!rows) return "";
    return `<section class="card pad grow"><h3>${t.compare}</h3>
      <table><thead><tr><th></th><th class="num">${t.days}</th><th class="num">${t.error}</th><th class="num">${t.bias}</th><th class="num" title="${t.sameDays}">${t.primary}</th><th></th></tr></thead><tbody>${rows}</tbody></table></section>`;
  }

  _meter(v) {
    if (v === null) return "";
    const w = Math.min(1, v / 0.6) * 100;
    return `<div class="meter"><div style="width:${w.toFixed(0)}%;background:${this._errColor(v)}"></div></div>`;
  }

  _errColor(e) {
    const a = Math.abs(e);
    const P = this._dark ? ["#4CC77A", "#C9B03A", "#E08A3C", "#E0574A"] : ["#2E9E5B", "#C2A21C", "#D9772B", "#C83A2E"];
    return a < 0.1 ? P[0] : a < 0.25 ? P[1] : a < 0.5 ? P[2] : P[3];
  }

  // ------------------------------------------------------------ events and formatting

  _click(ev) {
    const el = ev.composedPath().find((n) => n.dataset && (n.dataset.set || n.dataset.day || n.dataset.act));
    if (!el) return;
    if (el.dataset.act === "compare") { this._startCompare(); return; }
    if (el.dataset.act === "combos") { this._s.allCombos = !this._s.allCombos; this._updateModels(); return; }
    if (el.dataset.set) {
      const v = el.dataset.val;
      this._s[el.dataset.set] = el.dataset.set === "range" ? Number(v) : v;
    } else this._s.day = this._s.day === el.dataset.day ? null : el.dataset.day;
    this._render();
  }

  _pct(v, signed = false) {
    if (v === null || v === undefined) return "–";
    const s = (v * 100).toLocaleString(this._lang, { maximumFractionDigits: 0 });
    return `${signed && v > 0 ? "+" : ""}${s} %`;
  }

  _kwh(wh, d = 1) { return kwh(wh, this._lang, d); }
  _date(key, short = false) { return new Date(`${key}T12:00:00Z`).toLocaleDateString(this._lang, short ? { day: "numeric", month: "numeric" } : { weekday: "short", day: "numeric", month: "short" }); }
  _hm(ts) { return hm(ts, this._lang, this._data.time_zone); }

  _style() {
    const d = this._dark;
    return `<style>
      :host { display: block; --nx-fc: ${d ? "#F2B233" : "#C27A06"}; --nx-alt: ${d ? "#5AA6E8" : "#2F80C8"}; --nx-mix: ${d ? "#B48CE8" : "#7B4FC2"};
        --nx-bar: ${d ? "rgba(255,255,255,.22)" : "rgba(0,0,0,.16)"}; --nx-bar-on: ${d ? "rgba(255,255,255,.45)" : "rgba(0,0,0,.38)"};
        --nx-empty: ${d ? "rgba(255,255,255,.06)" : "rgba(0,0,0,.05)"}; --nx-hatch: ${d ? "rgba(224,87,74,.35)" : "rgba(200,58,46,.22)"};
        --nx-rail: ${d ? "rgba(255,255,255,.08)" : "rgba(0,0,0,.07)"}; --nx-wx: #22C7E8; --nx-md: #8B5CF6; }
      .stack { display: flex; flex-direction: column; gap: 16px; }
      .slot { display: contents; }
      .split { display: flex; gap: 16px; flex-wrap: wrap; align-items: flex-start; }
      .grow { flex: 1 1 380px; min-width: 0; }
      .card { background: var(--card-background-color); border-radius: var(--ha-card-border-radius, 12px);
        box-shadow: var(--ha-card-box-shadow, none); border: 1px solid var(--divider-color); }
      .pad { padding: 16px; }
      h3 { margin: 0 0 8px; font-size: 15px; font-weight: 500; display: flex; gap: 8px; align-items: baseline; }
      h4 { margin: 0 0 6px; font-size: .9em; font-weight: 600; }
      .muted { color: var(--secondary-text-color); } .small { font-size: 12px; }
      .help { color: var(--secondary-text-color); font-size: 12px; margin: 12px 0 0; line-height: 1.45; }
      .controls { display: flex; flex-wrap: wrap; gap: 8px 20px; }
      .group { display: flex; flex-wrap: wrap; gap: 6px; align-items: center; }
      .chip { border: 1px solid var(--divider-color); background: none; color: var(--primary-text-color); border-radius: 16px;
        padding: 4px 12px; font: inherit; font-size: 13px; cursor: pointer; }
      .chip.on { background: var(--primary-color); border-color: var(--primary-color); color: var(--text-primary-color, #fff); }
      .figs { display: flex; flex-wrap: wrap; gap: 12px 32px; }
      .fig { display: flex; flex-direction: column; gap: 2px; }
      .big { font-size: 22px; font-weight: 500; font-variant-numeric: tabular-nums; }
      svg { display: block; width: 100%; height: auto; }
      .ax { font-size: 10px; fill: var(--secondary-text-color); }
      .rail { stroke: var(--nx-rail); }
      .abar { fill: var(--nx-bar); } .abar.on { fill: var(--nx-bar-on); }
      .hit { cursor: pointer; } .selcell { stroke: var(--primary-text-color); stroke-width: 1.5; }
      .legend { display: flex; flex-wrap: wrap; gap: 4px 14px; font-size: 12px; color: var(--secondary-text-color); margin-top: 6px; }
      .legend span { display: inline-flex; align-items: center; gap: 5px; }
      .sw { display: inline-block; width: 14px; height: 10px; border-radius: 2px; }
      .sw.abar { background: var(--nx-bar); } .sw.line { height: 3px; }
      .mark { font-size: 11px; fill: var(--secondary-text-color); } .glyph { font-style: normal; }
      table { width: 100%; border-collapse: collapse; font-size: 13px; }
      th { text-align: left; font-weight: 500; color: var(--secondary-text-color); font-size: 12px; padding: 4px 6px; }
      td { padding: 6px; border-top: 1px solid var(--divider-color); }
      tr.on td { font-weight: 500; }
      .num { text-align: right; font-variant-numeric: tabular-nums; white-space: nowrap; }
      .meter { width: 80px; height: 6px; border-radius: 3px; background: var(--nx-empty); overflow: hidden; }
      .meter div { height: 100%; border-radius: 3px; }
      .wx { fill: var(--nx-wx); opacity: .75; } .md { fill: var(--nx-md); opacity: .75; } .wx.on, .md.on { opacity: 1; }
      .zero { stroke: var(--secondary-text-color); stroke-opacity: .5; }
      .dot { display: inline-block; width: 8px; height: 8px; border-radius: 50%; margin-right: 6px; }
      .share { height: 8px; border-radius: 4px; margin: 14px 0 6px; background: linear-gradient(90deg, var(--nx-md), color-mix(in srgb, var(--nx-md) 70%, #fff)); overflow: hidden; }
      .share div { height: 100%; background: linear-gradient(90deg, var(--nx-wx), color-mix(in srgb, var(--nx-wx) 70%, #fff)); box-shadow: 0 0 10px var(--nx-wx); }
      .verdict { margin: 4px 0 10px; font-size: 13px; line-height: 1.45; }
      .btable { margin-top: 12px; } .btable tbody th { padding-top: 10px; }
      .btn { border: 1px solid var(--primary-color); background: var(--primary-color); color: var(--text-primary-color, #fff); border-radius: 16px;
        padding: 6px 14px; font: inherit; font-size: 13px; cursor: pointer; }
      .btn[disabled] { opacity: .45; cursor: default; }
      .link { border: none; background: none; color: var(--primary-color); font: inherit; font-size: 12px; cursor: pointer; padding: 6px 0 0; }
      .mchead { display: flex; flex-wrap: wrap; gap: 8px 16px; align-items: center; justify-content: space-between; margin: 8px 0; }
      .note { margin: 8px 0; font-size: 13px; line-height: 1.45; padding: 10px 12px; border-radius: 8px; background: var(--nx-empty); }
      .note.warn { background: color-mix(in srgb, ${d ? "#E0574A" : "#C83A2E"} 14%, transparent); }
      .note.good { color: inherit; font-weight: 400; background: color-mix(in srgb, ${d ? "#4CC77A" : "#2E9E5B"} 14%, transparent); }
      .good { color: ${d ? "#4CC77A" : "#2E9E5B"}; font-weight: 500; } .bad { color: ${d ? "#E0574A" : "#C83A2E"}; font-weight: 500; }
    </style>`;
  }
}

if (!customElements.get("noxcast-accuracy")) customElements.define("noxcast-accuracy", NoxcastAccuracy);
