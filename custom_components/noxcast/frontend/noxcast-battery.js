// Noxcast panel section "Battery & surplus": what-if runs on the current forecast and the last 30 days.
// Plain custom element, no build step. Data comes from the websocket command "noxcast/battery".
// The what-if simulation mirrors battery.simulate (one storage) and battery.simulate_units (separate systems) in the
// integration; without changes it gives the same numbers.
const { WS_SCHEMA, ask, errorText, esc, hm, hourCurve, hourStops, kwh, smoothPath, tsRows, siteArg } = await import(new URL("./noxcast-common.js" + new URL(import.meta.url).search, import.meta.url).href);

const BAT_TEXT = {
  de: {
    outdated: "Noxcast wurde aktualisiert – bitte Seite neu laden",
    noBattery: "Kein Akku eingerichtet. In der Noxcast-Konfiguration einen Akku hinzufügen.",
    noSim: "Für die Simulation fehlen Lastprognose oder Ladestand. Die Lastprognose braucht den Hausverbrauch-Sensor und einen Lernlauf, oder eine feste Grundlast in der Noxcast-Konfiguration.",
    socNow: "Ladestand jetzt", fullAt: "Voll um", emptyAt: "Leer um", lost: "Überschuss ohne Platz", fedIn: "davon eingespeist", curtailed: "davon abgeregelt", grid: "Netzbezug",
    until: "bis Ladebeginn morgen", never: "–",
    learnedTitle: "Kapazität, wie der Akku sie zeigt",
    learned: (n, c, k, eta, a, b) => `${n}: verhält sich wie ${c} kWh (eingetragen ${k} kWh), Wirkungsgrad im Zyklus ${eta} %, aus ${a} Lade- und ${b} Entladeläufen (aus den letzten 120 Tagen, als zuletzt genug da waren). Die Prognose rechnet mit dieser Kapazität, mit dem Wirkungsgrad nur, wenn keiner eingetragen ist.`,
    notLearned: (n) => `${n}: noch nicht gelernt. Dazu braucht es je drei Lade- und Entladeläufe über mindestens 15 Prozentpunkte, gezählt ab der letzten Änderung von Kapazität oder Sensoren.`,
    noPower: (n) => `${n}: braucht den Sensor Lade-/Entladeleistung, um die Kapazität zu lernen; bis dahin gilt die eingetragene.`,
    learnedHelp: "Beim Laden ergibt Energie durch Ladestand die Kapazität geteilt durch den Ladewirkungsgrad, beim Entladen die Kapazität mal den Entladewirkungsgrad. Aus beiden folgen Kapazität und Wirkungsgrad, ohne dass einer davon bekannt sein muss. Ein eingetragener Wirkungsgrad bleibt.",
    whatIf: "Was wäre, wenn …", capacity: "Akkukapazität", capacityOf: (n) => `Kapazität ${n}`, consumer: "Zusätzlicher Verbraucher", power: "Leistung",
    duration: "Dauer", start: "Start", reset: "Zurücksetzen", now: "jetzt", base: "Wie geplant", variant: "Variante",
    share: "Davon aus PV und Akku", chart: "Ladestand und Leistung", pv: "PV erwartet", load: "Last", soc: "Ladestand",
    socBase: "Ladestand wie geplant", socEnd: "Im Akku morgen 24 Uhr",
    review: "Rückblick", reviewHelp: "Tiefster und höchster Ladestand je Tag aus der Langzeitstatistik der Ladestand-Sensoren. Voll = obere Grenze erreicht, leer = untere Grenze plus Reserve erreicht.",
    daysFull: "Tage voll", daysEmpty: "Tage leer", noStats: "Noch keine Statistik für die Ladestand-Sensoren.",
    perSystem: "Je System", system: "System",
    help: "Die Akkus eines Systems zählen als ein Speicher. Getrennte Systeme rechnet die Prognose je für sich: jedes lädt aus seiner eigenen PV, den Verbrauch teilen sie sich gleichmäßig, jedes höchstens bis zu seiner Entladeleistung. Die Was-wäre-wenn-Rechnung rechnet genauso, mit einer Kapazität je System. Überschuss ohne Platz wird eingespeist, soweit die Einspeisevorgabe es erlaubt (bis zur Einspeisegrenze; Systeme mit eigener Abweichung nach ihrem Anteil an der PV), der Rest und PV über einer Ausgangsgrenze werden abgeregelt. Die Variante rechnet mit derselben Prognose; nur Kapazität und der zusätzliche Verbraucher ändern sich.",
    horizon: "(bis morgen 24 Uhr)", kwh: "kWh", h: "h", today: "heute", tomorrow: "morgen",
    pred: "Vorhersage und Wirklichkeit", predFull: "Voll: Abweichung", predEmpty: "Leer für die Nacht: Abweichung", predHit: "Voll ja/nein getroffen",
    predHitEmpty: "Nacht getroffen", notCharged: "nicht geladen", holds: "hält",
    withPlan: (n) => `Mit Plan aus ${n}: geplante Netzladungen und Entladepausen sind in allen Zahlen hier eingerechnet, auch im Was-wäre-wenn.`,
    planCharge: "Netzladen", planHold: "Entladepause",
    predPlan: "Blaue Bänder: geplantes Netzladen, schraffierte: Entladepause, aus dem Plan, mit dem die Vorhersage an dem Tag gerechnet hat. Weicht der Ladestand dort ab, wurde der Plan vielleicht anders ausgeführt.",
    predicted: "Vorhersage", happened: "Ist", notReached: "nicht erreicht", open: "offen", maxSoc: "Höchster Ladestand",
    later: "später", earlier: "früher", min: "min",
    predHelp: "Morgens, wenn die Tagesprognose festgeschrieben wird, merkt sich Noxcast, wann der Akku laut Simulation voll und wann er leer sein wird. Das Ist kommt aus den 5-Minuten-Statistiken der Ladestand-Sensoren (Home Assistant hält sie etwa zehn Tage). Hohle Punkte: Vorhersage, gefüllte: Ist. Leer heißt leer für die Nacht: ab wann der Akku an der unteren Grenze bleibt, bis er am nächsten Morgen wieder lädt; kurze Leerphasen davor zählen nicht. „Nacht getroffen“ zählt die Tage, an denen Vorhersage und Ist dasselbe sagen: leer, hält die Nacht oder gar nicht geladen.",
  },
  en: {
    outdated: "Noxcast was updated – please reload the page",
    noBattery: "No battery set up. Add a battery in the Noxcast configuration.",
    noSim: "The simulation needs the load forecast and the state of charge. The load forecast needs the house load sensor and a learning run, or a fixed base load in the Noxcast configuration.",
    socNow: "State of charge now", fullAt: "Full at", emptyAt: "Empty at", lost: "Surplus without room", fedIn: "of that fed in", curtailed: "of that curtailed", grid: "From grid",
    until: "until tomorrow's charge start", never: "–",
    learnedTitle: "Capacity as the battery shows it",
    learned: (n, c, k, eta, a, b) => `${n}: behaves like ${c} kWh (entered ${k} kWh), round trip ${eta} %, from ${a} charging and ${b} discharging runs (of the last 120 days when there were last enough). The forecast uses this capacity, and the round trip only where no efficiency is entered.`,
    notLearned: (n) => `${n}: not learned yet. It takes three charging and three discharging runs of at least 15 percent points each, counted from the last change of its capacity or sensors.`,
    noPower: (n) => `${n}: needs the battery power sensor (Charge / discharge power) to learn the capacity; until then the entered one counts.`,
    learnedHelp: "Charging, energy per level gives the capacity divided by the charging efficiency; discharging, the capacity times the discharging efficiency. Both together give capacity and efficiency, without knowing either. An entered efficiency stays.",
    whatIf: "What if …", capacity: "Battery capacity", capacityOf: (n) => `Capacity ${n}`, consumer: "Additional consumer", power: "Power",
    duration: "Duration", start: "Start", reset: "Reset", now: "now", base: "As planned", variant: "Variant",
    share: "Covered by PV and battery", chart: "State of charge and power", pv: "PV expected", load: "Load", soc: "State of charge",
    socBase: "State of charge as planned", socEnd: "In the battery tomorrow midnight",
    review: "Review", reviewHelp: "Lowest and highest state of charge per day from the long-term statistics of the state of charge sensors. Full = upper limit reached, empty = lower limit plus reserve reached.",
    daysFull: "days full", daysEmpty: "days empty", noStats: "No statistics for the state of charge sensors yet.",
    perSystem: "Per system", system: "System",
    help: "The batteries of one system count as one storage. Separate systems are forecast each on its own: each charges from its own PV, they share the consumption evenly, each up to its discharge power. The what-if works the same way, with a capacity per system. Surplus without room is fed in as far as the feed-in rule allows (up to the feed-in limit; systems with a deviation of their own by their share of the PV); the rest and PV above an output limit are curtailed. The variant uses the same forecast; only the capacity and the additional consumer change.",
    horizon: "(until tomorrow midnight)", kwh: "kWh", h: "h", today: "today", tomorrow: "tomorrow",
    pred: "Prediction and reality", predFull: "Full: deviation", predEmpty: "Empty for the night: deviation", predHit: "Full yes/no right",
    predHitEmpty: "Night right", notCharged: "not charged", holds: "lasts",
    withPlan: (n) => `With the plan from ${n}: planned grid charging and discharge pauses are in every figure here, also in the what-if.`,
    planCharge: "Grid charging", planHold: "Discharge pause",
    predPlan: "Blue bands: planned grid charging, hatched: discharge pause, from the plan the prediction of that day counted with. Where the level deviates there, the plan may have been carried out otherwise.",
    predicted: "Prediction", happened: "Actual", notReached: "not reached", open: "open", maxSoc: "Highest state of charge",
    later: "later", earlier: "earlier", min: "min",
    predHelp: "In the morning, when the day's forecast is fixed, Noxcast records when the simulation expects the battery to be full and when empty. The actual times come from the 5-minute statistics of the state of charge sensors (Home Assistant keeps them for about ten days). Hollow dots: prediction, filled: actual. Empty means empty for the night: from when the battery stays at its lower limit until it charges again the next morning; short empty phases before do not count. \"Night right\" counts the days on which prediction and actual say the same: empty, lasts the night, or not charged at all.",
  },
};

const H = 3600, QUARTER = 900, EVEN = [0.25, 0.25, 0.25, 0.25];

// hourly rows in quarter hours, as battery.in_quarters: PV and capped PV by the hour's PV shape, the load evenly; the
// discharge limit is a power and stays. Noxcast simulates in quarters, so the what-if does too and both agree.
function quarterRows(rows, shape) {
  return rows.flatMap(([t, pv, load, capped, discharge]) => (shape.get(t) || EVEN)
    .map((f, k) => [t + k * QUARTER, pv * f, load / 4, (capped || 0) * f, discharge]));
}
function quarterUnit(u, shape) {
  const rows = tsRows(u.hours, "pv", "capped", "discharge")
    .flatMap(([t, pv, capped, discharge]) => (shape.get(t) || EVEN).map((f, k) => [t + k * QUARTER, [pv * f, (capped || 0) * f, discharge]]));
  return { ...u, own: new Map(rows) };
}

// what of the surplus without room (capped PV left out) is fed in, as battery.FeedIn.fed_in
function fedIn(feed, t, wh, per) {
  const h = feed.hours.get(t - (t % H)) || [0, 0], free = h[0] * wh, rule = Math.max(1 - h[0] - h[1], 0) * wh;
  const room = feed.limit_w === null || feed.limit_w === undefined ? Infinity : feed.limit_w * per;
  return free + Math.min(rule, Math.max(room - free, 0));
}

// the plan's windows in a period, as battery._in_plan: the share without discharge, the charge windows with the
// hours they cover of it; plan entries as views (battery.window_dict): target_soc in percent
function inPlan(plan, a, b) {
  let blocked = 0;
  const charges = [];
  for (const w of plan || []) {
    const lo = Math.max(a, w.start), hi = Math.min(b, w.end);
    if (hi <= lo) continue;
    blocked += (hi - lo) / (b - a);
    if (w.mode === "charge") charges.push([(hi - lo) / H, w]);
  }
  return [Math.min(blocked, 1), charges];
}
const unblocked = (limit, blocked) => (blocked >= 1 ? 0 : limit * (1 - blocked));

// Wh from the grid in the plan's charge windows, as battery._grid_charge: PV first, then up to the window's power,
// its target and the upper limit
function gridCharge(charges, e, eMax, cap, eta, maxCharge, per, took, span) {
  const left = maxCharge ? maxCharge * per - took : Infinity;
  let grid = 0;
  for (const [hours, w] of charges) {
    const power = w.power_w || maxCharge;
    const allowed = power ? power * hours - took * hours / span : Infinity;
    const top = w.target_soc !== null && w.target_soc !== undefined ? Math.min(w.target_soc / 100 * cap, eMax) : eMax;
    const room = Math.max(top - e - grid * eta, 0) / eta;
    grid += Math.max(Math.min(allowed, room, left - grid), 0);
  }
  return grid;
}

// state of charge simulation, same rules as battery.simulate; rows per step (Wh per step start), powers in W
function simulate(st, hours, now, end, feed, step = H) {
  const cap = st.capacity_wh, eta = Math.sqrt(Math.max(0.01, Math.min(1, st.efficiency)));
  let e = (st.soc ?? st.min) * cap;
  // held_wh: room of batteries that stopped just below their limit (battery.held_back); an added battery keeps its own
  const eMax = Math.max(st.max * cap - (st.held_wh || 0), 0), eMin = st.min * cap;
  const r = { points: [[now, e / cap]], full: null, empty: null, lost: 0, fed: 0, grid: 0, gridCharge: 0 };
  // capped: PV above an inverter's output limit, only the battery can take it; discharge: limit of the hour (null = none)
  for (const [t, pv, load, capped, discharge] of hours) {
    if (t + step <= now || t >= end) continue;
    const start = Math.max(t, now), stop = Math.min(t + step, end), share = (stop - start) / step, per = (stop - start) / H;
    const over = (capped || 0) * share, net = (pv - load) * share - over, surplus = Math.max(net, 0) + over;
    const [blocked, charges] = inPlan(st.plan, start, stop);
    let take = 0;
    if (surplus > 0) {
      const room = Math.max(eMax - e, 0) / eta, limit = st.max_charge_w ? st.max_charge_w * per : Infinity;
      take = Math.min(surplus, room, limit);
      e += take * eta;
      if (take < surplus && room <= limit && r.full === null) r.full = start + (take / surplus) * (stop - start);
      r.lost += surplus - take;
      // the battery takes capped PV first; what it leaves of it is curtailed
      r.fed += fedIn(feed, t, Math.max(surplus - take - Math.max(over - take, 0), 0), per);
    }
    if (net < 0) {
      const power = discharge === undefined ? st.max_discharge_w : discharge;
      const need = -net, avail = Math.max(e - eMin, 0) * eta;
      const limit = unblocked(power !== null && power !== undefined ? power * per : Infinity, blocked);
      const give = Math.min(need * (1 - blocked), avail, limit);
      e -= give / eta;
      if (give < need * (1 - blocked) && avail <= limit && r.empty === null) r.empty = start + (give / need) * (stop - start);
      r.grid += need - give;
    }
    if (charges.length) {
      const g = gridCharge(charges, e, eMax, cap, eta, st.max_charge_w, per, take, (stop - start) / H);
      e += g * eta;
      r.gridCharge += g;
      if (g > 0 && e >= eMax - 1e-6 && r.full === null) r.full = stop;
    }
    r.points.push([stop, e / cap]);
  }
  r.endWh = e;
  return r;
}

// need split evenly over the parts, none above its cap; what a part cannot take goes to the others (battery._fill)
function fill(need, caps) {
  const out = caps.map(() => 0);
  let open = caps.map((c, i) => i).filter((i) => caps[i] > 0);
  while (need > 1e-9 && open.length) {
    const each = need / open.length, full = open.filter((i) => caps[i] - out[i] <= each);
    if (!full.length) { for (const i of open) out[i] += each; return out; }
    for (const i of full) { need -= caps[i] - out[i]; out[i] = caps[i]; }
    open = open.filter((i) => !full.includes(i));
  }
  return out;
}

// separate systems against one house load, same rules as battery.simulate_units; rows: [t, pv, load] of the house,
// units: as views.unit_entry, with own: step start -> [own pv, capped, discharge] (quarterUnit); the result is the whole house
function simulateUnits(units, rows, now, end, feed, step = H) {
  const n = units.length, caps = units.map((u) => u.storage.capacity_wh);
  const st = units.map((u) => u.storage), eta = st.map((s) => Math.sqrt(Math.max(0.01, Math.min(1, s.efficiency))));
  const e = st.map((s, i) => (s.soc ?? s.min) * caps[i]);
  const eMax = st.map((s, i) => Math.max(s.max * caps[i] - (units[i].held_wh || 0), 0)), eMin = st.map((s, i) => s.min * caps[i]);
  const follow = units.map((u, i) => i).filter((i) => !units[i].fixed_w), takers = units.map((u, i) => i).filter((i) => units[i].from_house);
  const own = units.map((u) => u.own || new Map(tsRows(u.hours, "pv", "capped", "discharge").map(([t, ...v]) => [t, v])));
  const total = caps.reduce((a, b) => a + b, 0), level = () => e.reduce((a, b) => a + b, 0) / total;
  const r = { points: [[now, level()]], full: null, empty: null, lost: 0, fed: 0, grid: 0, gridCharge: 0, units: units.map(() => ({ full: null, empty: null })) };
  for (const [t, pvAll, load] of rows) {
    if (t + step <= now || t >= end) continue;
    const start = Math.max(t, now), stop = Math.min(t + step, end), share = (stop - start) / step, per = (stop - start) / H;
    const hour = own.map((m, i) => m.get(t) || [0, 0, units[i].storage.max_discharge_w]);
    const ownPv = hour.map(([pv]) => pv * share), capped = hour.map(([, c], i) => Math.min(c * share, ownPv[i]));
    const deliverable = ownPv.map((o, i) => o - capped[i]);
    const free = Math.max(pvAll * share - ownPv.reduce((a, b) => a + b, 0), 0);
    const plans = st.map((s) => inPlan(s.plan, start, stop));
    // a window of the plan: the battery delivers nothing, the others share the load as when it is empty
    const power = hour.map(([, , w], i) => unblocked(w === null || w === undefined ? Infinity : w * per, plans[i][0]));
    const avail = e.map((x, i) => Math.max(x - eMin[i], 0) * eta[i]), giveMax = avail.map((a, i) => Math.min(a, power[i]));
    let need = load * share - free, out = Math.max(-need, 0);
    need = Math.max(need, 0);
    const fromPv = units.map(() => 0), give = units.map(() => 0), short = units.map(() => false);
    units.forEach((u, i) => {
      if (!u.fixed_w) return;
      const target = u.fixed_w * per;
      fromPv[i] = Math.min(deliverable[i], target);
      give[i] = Math.min(target - fromPv[i], giveMax[i]);
      short[i] = fromPv[i] + give[i] < target - 0.5;
    });
    const fixedOut = fromPv.reduce((a, b) => a + b, 0) + give.reduce((a, b) => a + b, 0);
    out += Math.max(fixedOut - need, 0);
    need = Math.max(need - fixedOut, 0);
    const pvLeft = follow.reduce((a, i) => a + deliverable[i], 0);
    if (pvLeft > 0 && need > 0) {
      const part = Math.min(need / pvLeft, 1);
      for (const i of follow) fromPv[i] = deliverable[i] * part;
      need -= pvLeft * part;
    }
    // in a window covering part of the period only the load of the rest counts, after PV, as in simulate
    for (const i of follow) if (plans[i][0]) giveMax[i] = Math.min(giveMax[i], need * (1 - plans[i][0]));
    fill(need, follow.map((i) => giveMax[i])).forEach((g, k) => { give[follow[k]] = g; });
    const grid = Math.max(need - follow.reduce((a, i) => a + give[i], 0), 0);
    const lost = units.map(() => 0), gone = units.map(() => 0), taken = units.map(() => 0);
    units.forEach((u, i) => {
      const surplus = deliverable[i] - fromPv[i] + capped[i];
      let took = 0;
      if (surplus > 0) {
        const room = Math.max(eMax[i] - e[i], 0) / eta[i], limit = st[i].max_charge_w ? st[i].max_charge_w * per : Infinity;
        took = Math.min(surplus, room, limit);
        e[i] += took * eta[i];
        if (took < surplus && room <= limit && r.units[i].full === null) r.units[i].full = start + (took / surplus) * (stop - start);
        lost[i] = surplus - took;
      }
      taken[i] = took;
      gone[i] = u.fixed_w ? 0 : Math.max(lost[i] - Math.max(capped[i] - took, 0), 0);   // a fixed power holds the output
      if (give[i] > 0) e[i] -= give[i] / eta[i];
      if (avail[i] <= power[i] && give[i] >= avail[i] - 1e-9 && (short[i] || (follow.includes(i) && grid > 0.5)) && r.units[i].empty === null) r.units[i].empty = stop;
    });
    out += gone.reduce((a, b) => a + b, 0);
    if (takers.length && out > 0) {
      const limit = takers.map((i) => (st[i].max_charge_w ? st[i].max_charge_w * per : Infinity));
      const rooms = takers.map((i, k) => Math.min(Math.max(eMax[i] - e[i], 0) / eta[i], limit[k]));
      fill(out, rooms).forEach((w, k) => {
        if (w <= 0) return;
        e[takers[k]] += w * eta[takers[k]];
        taken[takers[k]] += w;
        out -= w;
      });
      takers.forEach((i, k) => {
        if (rooms[k] < limit[k] && e[i] >= eMax[i] - 1e-6 && r.units[i].full === null) r.units[i].full = rooms[k] <= 1e-9 ? start : stop;
      });
    }
    const fed = out > 0 ? fedIn(feed, t, out, per) : 0;
    units.forEach((u, i) => {
      if (!plans[i][1].length) return;
      const g = gridCharge(plans[i][1], e[i], eMax[i], caps[i], eta[i], st[i].max_charge_w, per, taken[i], (stop - start) / H);
      e[i] += g * eta[i];
      r.gridCharge += g;
      if (g > 0 && e[i] >= eMax[i] - 1e-6 && r.units[i].full === null) r.units[i].full = stop;
    });
    const leaves = out + lost.reduce((a, b) => a + b, 0) - gone.reduce((a, b) => a + b, 0);
    r.lost += leaves; r.fed += fed; r.grid += grid;
    r.points.push([stop, level()]);
  }
  const first = (k) => r.units.map((u) => u[k]).filter((v) => v !== null);
  r.full = first("full").length ? Math.min(...first("full")) : null;
  r.empty = first("empty").length ? Math.min(...first("empty")) : null;
  r.endWh = e.reduce((a, b) => a + b, 0);
  return r;
}

class NoxcastBattery extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({ mode: "open" });
    this._v = null;          // what-if settings: capacity_wh, power, minutes, start
  }

  set hass(hass) {
    const first = !this._hass, dark = this._dark;
    this._hass = hass;
    if (first) this._load();
    else if (this._dark !== dark) this._render();
  }

  connectedCallback() { if (this._hass && this._data && Date.now() - this._loaded > 300000) this._load(); }

  get _dark() { return !!(this._hass && this._hass.themes && this._hass.themes.darkMode); }
  get _t() { return BAT_TEXT[(this._hass.language || "en").slice(0, 2)] || BAT_TEXT.en; }
  get _lang() { return this._hass.language || "en"; }

  async _load() {
    try {
      // a request lost while the connection is rebuilt never answers: give up after 20 s and try again
      const data = await ask(this._hass, { type: "noxcast/battery", ...siteArg(this.site) });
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

  _defaults(e) {
    // several systems: a capacity per system (cap:<key>), else one for the storage
    const caps = Object.fromEntries((e.units || []).map((u) => [`cap:${u.key}`, u.storage.capacity_wh]));
    return { capacity_wh: e.storage.capacity_wh, ...caps, power: 0, minutes: 120, start: Math.ceil(this._data.now / 900) * 900 };
  }

  _render() {
    const t = this._t, e = this._data && (this._data.entries || [])[0];
    let body;
    if (this._error) body = `<section class="card pad">${esc(this._error)}</section>`;
    else if (!this._data) body = `<div class="pad muted">…</div>`;
    else if (!e) body = `<section class="card pad">${t.noBattery}</section>`;
    else {
      // a system can appear or go after the first load (a level sensor becomes available): keep what was set, add the rest
      if (e.storage && !this._v) this._v = this._defaults(e);
      else if (e.storage) this._v = { ...this._defaults(e), ...Object.fromEntries(Object.entries(this._v).filter(([k]) => !k.startsWith("cap:") || k in this._defaults(e))) };
      body = `${e.storage ? this._whatIf(e) : `<section class="card pad">${t.noSim}</section>`}${this._predictions(e)}${this._review(e)}`;
    }
    this.shadowRoot.innerHTML = `${this._style()}<div class="stack">${body}</div>`;
    this.shadowRoot.querySelectorAll("input[data-k]").forEach((el) => el.addEventListener("input", () => {
      this._v[el.dataset.k] = Number(el.value);
      this._update(e);
    }));
    const reset = this.shadowRoot.querySelector("#reset");
    if (reset) reset.addEventListener("click", () => { this._v = this._defaults(e); this._render(); });
  }

  // ------------------------------------------------------------ what-if

  _variant(e) {
    const v = this._v, a = v.start, b = v.start + v.minutes * 60;
    const hours = tsRows(e.hours, "pv", "load", "capped", "discharge").map(([ts, pv, load, capped, discharge]) => {
      const overlap = Math.max(0, Math.min(ts + H, b) - Math.max(ts, a)) / H;
      return [ts, pv, load + v.power * overlap, capped, discharge];
    });
    const shape = this._shape(e), rows = quarterRows(hours, shape);
    if (this._several(e)) {
      const units = e.units.map((u) => quarterUnit({ ...u, storage: { ...u.storage, capacity_wh: v[`cap:${u.key}`] } }, shape));
      return { sim: simulateUnits(units, rows, this._data.now, this._end(e), this._feed(e), QUARTER), hours };
    }
    return { sim: simulate({ ...e.storage, capacity_wh: v.capacity_wh }, rows, this._data.now, this._end(e), this._feed(e), QUARTER), hours };
  }

  _several(e) { return (e.units || []).length > 1; }

  _base(e) {
    const shape = this._shape(e), rows = quarterRows(tsRows(e.hours, "pv", "load", "capped", "discharge"), shape);
    return this._several(e) ? simulateUnits(e.units.map((u) => quarterUnit(u, shape)), rows, this._data.now, this._end(e), this._feed(e), QUARTER)
      : simulate(e.storage, rows, this._data.now, this._end(e), this._feed(e), QUARTER);
  }

  // per hour start the share of each quarter in the hour's PV (battery.shape_of); hours without one spread evenly
  _shape(e) {
    return new Map(e.shape ? tsRows(e.shape, "q0", "q1", "q2", "q3").map(([t, ...q]) => [t, q]) : []);
  }

  // the feed-in rule of the payload: limit in W (null = free), hour -> [share always, share never feeding in]
  _feed(e) {
    const f = e.feed_in || {};
    return { limit_w: f.limit_w ?? null, hours: new Map(f.hours ? tsRows(f.hours, "free", "never").map(([t, a, b]) => [t, [a, b]]) : []) };
  }

  // the variant runs to the end of the forecast (tomorrow midnight), so a consumer can be placed in tomorrow's surplus
  _end(e) { const ts = e.hours.t; return ts.length ? ts[ts.length - 1] + H : e.charge_start; }

  _results(e) {
    const t = this._t, now = this._data.now;
    const base = this._base(e), { sim, hours } = this._variant(e);
    const v = this._v, energy = v.power * v.minutes / 60;
    const extra = sim.grid - base.grid;
    const row = (label, a, b, fmt, goodIfLower) => {
      const diff = b - a, cls = Math.abs(diff) < 1 ? "" : (diff < 0) === goodIfLower ? "good" : "bad";
      return `<tr><td>${label}</td><td class="num">${fmt(a)}</td><td class="num ${cls}">${fmt(b)}</td></tr>`;
    };
    const time = (ts) => (ts === null ? t.never : this._when(ts));
    const timeRow = (label, a, b) => `<tr><td>${label}</td><td class="num">${time(a)}</td><td class="num${a !== b ? " chg" : ""}">${time(b)}</td></tr>`;
    const kwh = (wh) => `${this._kwh(wh)} ${t.kwh}`;
    const table = `<table><thead><tr><th></th><th class="num">${t.base}</th><th class="num">${t.variant}</th></tr></thead><tbody>
      ${timeRow(t.fullAt, base.full, sim.full)}${timeRow(t.emptyAt, base.empty, sim.empty)}
      ${row(t.lost, base.lost, sim.lost, kwh, true)}${row(t.fedIn, base.fed, sim.fed, kwh, false)}
      ${row(t.curtailed, base.lost - base.fed, sim.lost - sim.fed, kwh, true)}${row(t.grid, base.grid, sim.grid, kwh, true)}
      ${row(t.socEnd, base.endWh, sim.endWh, kwh, false)}
      ${energy > 0 ? `<tr><td>${t.share}</td><td></td><td class="num"><b>${Math.round(Math.max(0, Math.min(1, 1 - extra / energy)) * 100)} %</b></td></tr>` : ""}
    </tbody></table>`;
    return { table, chart: this._chart(e, base, sim, hours) };
  }

  _whatIf(e) {
    const t = this._t, st = e.storage, v = this._v, now = this._data.now;
    const figs = [
      [t.socNow, `${Math.round((st.soc ?? 0) * 100)} %`],
      [t.fullAt, e.sim.full ? this._when(e.sim.full) : t.never],
      [t.emptyAt, e.sim.empty ? this._when(e.sim.empty) : t.never],
      [t.lost, `${this._kwh(e.sim.lost_wh)} ${t.kwh}`],
      ...(e.sim.fed_in_wh !== undefined ? [[t.fedIn, `${this._kwh(e.sim.fed_in_wh)} ${t.kwh}`], [t.curtailed, `${this._kwh(e.sim.curtailed_wh)} ${t.kwh}`]] : []),
      [t.grid, `${this._kwh(e.sim.grid_wh)} ${t.kwh}`],
    ].map(([k, val]) => `<div class="fig"><span class="muted small">${k}</span><span class="big">${val}</span></div>`).join("");
    // several separate systems: when each one is full and empty (the figures above are the earliest)
    const systems = (e.systems || []).length ? `<table class="systems"><thead><tr><th>${t.perSystem}</th><th class="num">${t.fullAt}</th>
      <th class="num">${t.emptyAt}</th><th class="num">${t.maxSoc}</th></tr></thead><tbody>${e.systems.map((y) => `<tr><td>${esc(y.name)}</td>
      <td class="num">${y.full ? this._when(y.full) : t.never}</td><td class="num">${y.empty ? this._when(y.empty) : t.never}</td>
      <td class="num">${Math.round(y.max_soc * 100)} %</td></tr>`).join("")}</tbody></table>` : "";
    const lastStart = Math.max(now, this._end(e) - 900);
    const res = this._results(e);
    const slider = (k, label, min, max, step, out) => `<label class="ctl"><span>${label}</span>
      <input type="range" data-k="${k}" min="${min}" max="${max}" step="${step}" value="${v[k]}"><output id="o-${k.replace(":", "-")}"${k.startsWith("cap") ? ` data-cap="${k}"` : ""}>${out}</output></label>`;
    return `
      <section class="card pad"><div class="figs">${figs}</div>${systems}<p class="help">${t.until}: ${this._when(e.charge_start)}. ${t.help}${(e.plan_names || []).length ? ` ${esc(t.withPlan(e.plan_names.map((n) => `„${n}“`).join(", ")))}` : ""}</p></section>
      ${this._learned(e)}
      <section class="card pad"><div class="head"><h3>${t.whatIf} <span class="muted small">${t.horizon}</span></h3><button id="reset">${t.reset}</button></div>
        <div class="ctls">
          ${this._several(e) ? e.units.map((u) => slider(`cap:${u.key}`, t.capacityOf(esc(u.name)), 0, Math.max(10000, u.storage.capacity_wh * 3), 250, `${this._kwh(v[`cap:${u.key}`])} ${t.kwh}`)).join("")
            : slider("capacity_wh", t.capacity, 0, Math.max(30000, st.capacity_wh * 3), 500, `${this._kwh(v.capacity_wh)} ${t.kwh}`)}
          <div class="sub muted small">${t.consumer}</div>
          ${slider("power", t.power, 0, 5000, 100, `${v.power} W`)}
          ${slider("minutes", t.duration, 15, 480, 15, this._dur(v.minutes))}
          ${slider("start", t.start, Math.ceil(now / 900) * 900, lastStart, 900, this._when(v.start))}
        </div>
        <div class="split"><div class="grow" id="table">${res.table}</div><div class="grow2" id="chart">${res.chart}</div></div>
      </section>`;
  }

  // per battery the capacity and round trip learned from its level and power (battery.learn_capacity)
  _learned(e) {
    const t = this._t, list = e.batteries || [];
    if (!list.length) return "";
    const rows = list.map((b) => {
      const n = esc(b.name || "");
      if (b.learned) return t.learned(n, this._kwh(b.learned.capacity_wh), this._kwh((b.capacity_kwh || 0) * 1000), Math.round(b.learned.efficiency * 100), b.learned.charges, b.learned.discharges);
      return b.power_sensor ? t.notLearned(n) : t.noPower(n);
    });
    return `<section class="card pad"><h3>${t.learnedTitle}</h3>${rows.map((r) => `<p>${r}</p>`).join("")}<p class="help">${t.learnedHelp}</p></section>`;
  }

  _update(e) {
    const t = this._t, v = this._v, root = this.shadowRoot;
    root.querySelectorAll("output[data-cap]").forEach((o) => { o.textContent = `${this._kwh(v[o.dataset.cap])} ${t.kwh}`; });
    root.querySelector("#o-power").textContent = `${v.power} W`;
    root.querySelector("#o-minutes").textContent = this._dur(v.minutes);
    root.querySelector("#o-start").textContent = this._when(v.start);
    const res = this._results(e);
    root.querySelector("#table").innerHTML = res.table;
    root.querySelector("#chart").innerHTML = res.chart;
  }

  _chart(e, base, sim, hours) {
    const t = this._t, W = 640, Hh = 220, pad = 34, now = this._data.now, end = this._end(e);
    const shown = hours.filter(([ts]) => ts + H > now && ts < end);
    if (!shown.length) return "";
    const t0 = Math.max(shown[0][0], now - (now % H)), t1 = end;
    const x = (ts) => pad + ((ts - t0) / (t1 - t0 || 1)) * (W - pad - 30);
    const max = Math.max(500, ...shown.flatMap(([, pv, load]) => [pv, load])) * 1.08;
    const y = (w) => Hh - 18 - (w / max) * (Hh - 28), ys = (f) => Hh - 18 - f * (Hh - 28);
    const step = [250, 500, 1000, 2000, 5000].find((s) => max / s <= 5) || 10000;
    let svg = `<defs><linearGradient id="nx-pvfill" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="var(--nx-pv-line)" stop-opacity=".55"></stop>
      <stop offset="1" stop-color="var(--nx-pv-line)" stop-opacity=".04"></stop></linearGradient></defs>`;
    for (let w = step; w < max; w += step) svg += `<line x1="${pad}" x2="${W - 30}" y1="${y(w).toFixed(1)}" y2="${y(w).toFixed(1)}" class="rail"></line><text x="${pad - 4}" y="${(y(w) + 3).toFixed(1)}" text-anchor="end" class="ax">${w >= 1000 ? `${w / 1000} k` : w}</text>`;
    for (const f of [0, 0.5, 1]) svg += `<text x="${W - 26}" y="${(ys(f) + 3).toFixed(1)}" class="ax">${f * 100} %</text>`;
    const st = e.storage;
    svg += `<line x1="${pad}" x2="${W - 30}" y1="${ys(st.max).toFixed(1)}" y2="${ys(st.max).toFixed(1)}" class="lim"></line><line x1="${pad}" x2="${W - 30}" y1="${ys(st.min).toFixed(1)}" y2="${ys(st.min).toFixed(1)}" class="lim"></line>`;
    // the curves of the dashboard card: hourly means at the middle of the hour, smooth, PV from zero where production
    // begins; the running hour at the left edge is already producing, so its value is held to the edge instead
    const pvOf = new Map(shown.map(([ts, pv]) => [ts, pv])), loadOf = new Map(shown.map(([ts, , load]) => [ts, load]));
    const stops = hourStops(shown.map(([ts]) => ts), (ts) => pvOf.get(ts) > 1);
    if (stops.length > 1 && stops[0][1] === null && stops[1][1] !== null && stops[0][0] <= t0) stops[0] = [t0, stops[1][1]];
    const pvPts = hourCurve(stops, (ts) => pvOf.get(ts)).map(([ts, w]) => [x(Math.min(Math.max(ts, t0), t1)), y(w)]);
    svg += `<path d="${smoothPath(pvPts)} L${x(t1).toFixed(1)},${y(0).toFixed(1)} L${x(t0).toFixed(1)},${y(0).toFixed(1)} Z" class="pv"></path>`;
    // the load spans the whole axis: the first and last hourly means are held to the edges
    const mids = shown.map(([ts]) => ts).filter((ts) => ts + H / 2 >= t0 && ts + H / 2 <= t1);
    const loadPts = [[t0, loadOf.get(mids[0])], ...mids.map((ts) => [ts + H / 2, loadOf.get(ts)]), [t1, loadOf.get(mids[mids.length - 1])]]
      .map(([ts, w]) => [x(ts), y(w)]);
    svg += `<path d="${smoothPath(loadPts)}" class="load"></path>`;
    const socLine = (pts, cls) => `<path d="${smoothPath(pts.map(([ts, f]) => [x(ts), ys(f)]))}" class="${cls}"></path>`;
    svg += socLine(base.points, "soc0") + socLine(sim.points, "soc");
    for (let ts = Math.ceil(t0 / H) * H; ts <= t1; ts += H) {
      const hour = Number(this._hm(ts).slice(0, 2));
      if (hour % 3 === 0) svg += `<text x="${x(ts).toFixed(1)}" y="${Hh - 4}" text-anchor="middle" class="ax">${hour}</text>`;
      if (ts === e.day_end) svg += `<line x1="${x(ts).toFixed(1)}" x2="${x(ts).toFixed(1)}" y1="0" y2="${Hh - 18}" stroke="var(--secondary-text-color)" stroke-dasharray="3 3"></line>`;
    }
    const legend = [[t.pv, `<i class="sw pvsw"></i>`], [t.load, `<i class="ln" style="border-top:2px solid var(--nx-load)"></i>`],
      [t.soc, `<i class="ln" style="border-top:2px solid var(--nx-soc)"></i>`], [t.socBase, `<i class="ln" style="border-top:2px dashed var(--nx-soc0)"></i>`]]
      .map(([n, i]) => `<span>${i}${n}</span>`).join("");
    return `<svg viewBox="0 0 ${W} ${Hh}" role="img" aria-label="${t.chart}">${svg}</svg><div class="legend">${legend}</div>`;
  }

  // ------------------------------------------------------------ review

  // the morning predictions against the 5-minute statistics: a dumbbell per day for full and empty
  _predictions(e) {
    const t = this._t, rows = e.predictions || [];
    if (!rows.length) return "";
    const rel = (ts, key) => {                        // hours since the day's local midnight, past 24 into the next day
      const [h, m] = this._hm(ts).split(":").map(Number), k = this._dayKey(ts);
      return h + m / 60 + (k > key ? 24 : k < key ? -24 : 0);   // before it: a window from the evening before
    };
    const dFull = [], dEmpty = [];
    let hits = 0, judged = 0, nightHits = 0, nightJudged = 0;
    // "empty" is comparable only for predictions of empty for the night; the night ends in one of three ways
    const night = (x) => (x.charged === false ? "none" : x.empty_at ? "empty" : "lasts");
    for (const r of rows) {
      const p = r.predicted, a = r.actual;
      if (p.full_at && a.full_at) dFull.push((a.full_at - p.full_at) / 60);
      if (p.night && p.empty_at && a.empty_at) dEmpty.push((a.empty_at - p.empty_at) / 60);
      if (a.day_complete) { judged++; if (!!p.full_at === !!a.full_at) hits++; }
      if (p.night && a.complete) { nightJudged++; if (night(p) === night(a)) nightHits++; }
    }
    const mean = (v) => (v.length ? Math.round(v.reduce((x, y) => x + Math.abs(y), 0) / v.length) : null);
    const bias = (v) => (v.length ? Math.round(v.reduce((x, y) => x + y, 0) / v.length) : null);
    const devFig = (v) => (mean(v) === null ? "–" : `±${mean(v)} ${t.min} <span class="muted small">${bias(v) > 0 ? `${bias(v)} ${t.min} ${t.later}` : bias(v) < 0 ? `${-bias(v)} ${t.min} ${t.earlier}` : ""}</span>`);
    const figs = [[t.predFull, devFig(dFull)], [t.predEmpty, devFig(dEmpty)], [t.predHit, judged ? `${hits} / ${judged}` : "–"],
      [t.predHitEmpty, nightJudged ? `${nightHits} / ${nightJudged}` : "–"]]
      .map(([k, v]) => `<div class="fig"><span class="muted small">${k}</span><span class="big">${v}</span></div>`).join("");
    const W = 900, X0 = 70, X1 = W - 120, rh = 26, h0 = 4, h1 = 34, top = 18;
    const x = (hr) => X0 + (Math.max(h0, Math.min(h1, hr)) - h0) / (h1 - h0) * (X1 - X0);
    let svg = "";
    for (let hr = 6; hr <= h1; hr += 3) svg += `<line x1="${x(hr).toFixed(1)}" x2="${x(hr).toFixed(1)}" y1="${top - 4}" y2="${top + rows.length * rh}" class="rail"></line><text x="${x(hr).toFixed(1)}" y="10" text-anchor="middle" class="ax">${hr % 24}:00</text>`;
    svg += `<rect x="${x(24).toFixed(1)}" y="${top - 4}" width="${(x(h1) - x(24)).toFixed(1)}" height="${rows.length * rh + 4}" class="night"></rect>`;
    const pair = (p, a, key, cls, y, done, none) => {
      if (!p && !a) return "";
      let g = "";
      if (p && a) g += `<line x1="${x(rel(p, key)).toFixed(1)}" x2="${x(rel(a, key)).toFixed(1)}" y1="${y}" y2="${y}" class="${cls} link"></line>`;
      if (p) g += `<circle cx="${x(rel(p, key)).toFixed(1)}" cy="${y}" r="5" class="${cls} hollow"><title>${t.predicted} ${this._hm(p)}</title></circle>`;
      if (a) g += `<circle cx="${x(rel(a, key)).toFixed(1)}" cy="${y}" r="5" class="${cls} solid"><title>${t.happened} ${this._hm(a)}</title></circle>`;
      else if (p) g += `<text x="${(x(rel(p, key)) + 9).toFixed(1)}" y="${y + 3}" class="ax">${done ? none || t.notReached : t.open}</text>`;
      return g;
    };
    let planned = false;
    rows.forEach((r, i) => {
      const y = top + i * rh + rh / 2, p = r.predicted, a = r.actual;
      svg += `<text x="${X0 - 10}" y="${y + 4}" text-anchor="end" class="ax strong">${this._date(r.date)}</text>`;
      // the plan the prediction counted with, as bands behind the row
      for (const w of p.plan || []) {
        const xa = x(rel(w.start, r.date)), xb = x(rel(w.end, r.date));
        if (xb - xa < 0.5) continue;
        planned = true;
        svg += `<rect x="${xa.toFixed(1)}" y="${y - rh / 2 + 2}" width="${(xb - xa).toFixed(1)}" height="${rh - 4}" rx="3" class="${w.mode === "charge" ? "pcharge" : "phold"}"><title>${this._hm(w.start)}–${this._hm(w.end)} ${w.mode === "charge" ? t.planCharge : t.planHold}</title></rect>`;
      }
      svg += pair(p.full_at, a.full_at, r.date, "pfull", y - 4, a.day_complete);
      // an older prediction holds the first time empty after the morning, which is not comparable: no empty row
      if (p.night) {
        // "not charged" only once the window is over: until then the battery may still charge
        const none = a.charged === false ? t.notCharged : t.holds;
        if (p.empty_at || a.empty_at) svg += pair(p.empty_at, a.empty_at, r.date, "pempty", y + 4, a.complete, none);
        else if (a.complete) svg += `<text x="${x(a.charged === false ? 7 : 24.5).toFixed(1)}" y="${y + 7}" class="ax">${none}</text>`;
      }
      const ms = `${p.max_soc === null ? "–" : Math.round(p.max_soc * 100)} / ${Math.round(a.max_soc * 100)} %`;
      svg += `<text x="${W - 4}" y="${y + 4}" text-anchor="end" class="ax"><title>${t.maxSoc}: ${t.predicted} / ${t.happened}</title>${ms}</text>`;
    });
    const H = top + rows.length * rh + 6;
    return `<section class="card pad"><h3>${t.pred}</h3><div class="figs">${figs}</div>
      <svg viewBox="0 0 ${W} ${H}" role="img" aria-label="${t.pred}"><defs><pattern id="nx-phold" width="6" height="6" patternUnits="userSpaceOnUse" patternTransform="rotate(45)"><line x1="0" y1="0" x2="0" y2="6" stroke="var(--secondary-text-color)" stroke-width="1.2" stroke-opacity=".4"></line></pattern></defs>${svg}</svg>
      <div class="legend"><span><i class="dotp pfull"></i>${t.fullAt}</span><span><i class="dotp pempty"></i>${t.emptyAt}</span>
        <span>○ ${t.predicted} · ● ${t.happened}</span><span>${t.maxSoc} ${t.predicted} / ${t.happened}</span></div>
      <p class="help">${t.predHelp}${planned ? ` ${t.predPlan}` : ""}</p></section>`;
  }

  _review(e) {
    const t = this._t, days = e.days || [];
    if (!days.length) return `<section class="card pad"><h3>${t.review}</h3><p class="muted">${t.noStats}</p></section>`;
    const st = e.storage || {}, hi = st.max ?? 1, lo = st.min ?? 0;
    const full = days.filter((d) => d.max >= hi - 0.02).length, empty = days.filter((d) => d.min <= lo + 0.02).length;
    const W = 900, Hh = 180, pad = 34, n = days.length, bw = (W - pad) / n, y = (f) => Hh - 18 - f * (Hh - 28);
    let svg = "";
    for (const f of [0, 0.5, 1]) svg += `<line x1="${pad}" x2="${W}" y1="${y(f).toFixed(1)}" y2="${y(f).toFixed(1)}" class="rail"></line><text x="${pad - 4}" y="${(y(f) + 3).toFixed(1)}" text-anchor="end" class="ax">${f * 100}</text>`;
    svg += `<line x1="${pad}" x2="${W}" y1="${y(hi).toFixed(1)}" y2="${y(hi).toFixed(1)}" class="lim"></line><line x1="${pad}" x2="${W}" y1="${y(lo).toFixed(1)}" y2="${y(lo).toFixed(1)}" class="lim"></line>`;
    days.forEach((d, i) => {
      const x = pad + i * bw, isFull = d.max >= hi - 0.02, isEmpty = d.min <= lo + 0.02;
      svg += `<g><title>${this._date(d.date)}: ${Math.round(d.min * 100)}–${Math.round(d.max * 100)} %</title>
        <rect x="${(x + 2).toFixed(1)}" y="${y(d.max).toFixed(1)}" width="${Math.max(1, bw - 4).toFixed(1)}" height="${Math.max(2, y(d.min) - y(d.max)).toFixed(1)}" rx="2" class="${isFull ? "full" : isEmpty ? "empty" : "bar"}"></rect></g>`;
      if (i % Math.ceil(n / 10) === 0) svg += `<text x="${(x + bw / 2).toFixed(1)}" y="${Hh - 4}" text-anchor="middle" class="ax">${this._date(d.date)}</text>`;
    });
    const figs = [[t.daysFull, `${full} / ${n}`], [t.daysEmpty, `${empty} / ${n}`]]
      .map(([k, v]) => `<div class="fig"><span class="muted small">${k}</span><span class="big">${v}</span></div>`).join("");
    return `<section class="card pad"><h3>${t.review} (${this._data.review_days} d)</h3><div class="figs">${figs}</div>
      <svg viewBox="0 0 ${W} ${Hh}" role="img" aria-label="${t.review}">${svg}</svg><p class="help">${t.reviewHelp}</p></section>`;
  }

  // ------------------------------------------------------------ formatting

  _kwh(wh) { return kwh(wh, this._lang); }
  _hm(ts) { return hm(ts, this._lang, this._data.time_zone, { hourCycle: "h23" }); }
  _dayKey(ts) { return new Date(ts * 1000).toLocaleDateString("en-CA", { timeZone: this._data.time_zone }); }
  _when(ts) {
    const t = this._t, d = this._dayKey(ts), today = this._dayKey(this._data.now);
    return `${d === today ? "" : `${t.tomorrow} `}${this._hm(ts)}`;
  }
  _date(key) { const [y, m, d] = key.split("-").map(Number); return new Date(Date.UTC(y, m - 1, d)).toLocaleDateString(this._lang, { day: "numeric", month: "numeric", timeZone: "UTC" }); }
  _dur(min) { return min < 60 ? `${min} min` : `${(min / 60).toLocaleString(this._lang, { maximumFractionDigits: 2 })} ${this._t.h}`; }

  _style() {
    const d = this._dark;
    return `<style>
      :host { display: block; --nx-rail: ${d ? "rgba(255,255,255,.08)" : "rgba(0,0,0,.07)"};
        --nx-pv: ${d ? "rgba(240,180,40,.35)" : "rgba(240,170,20,.30)"}; --nx-pv-line: ${d ? "#F0B428" : "#D99A00"};
        --nx-load: ${d ? "#D6DADF" : "#4F5964"}; --nx-soc: ${d ? "#4CC77A" : "#2E9E5B"}; --nx-soc0: ${d ? "rgba(76,199,122,.55)" : "rgba(46,158,91,.5)"};
        --nx-good: ${d ? "#4CC77A" : "#2E9E5B"}; --nx-bad: ${d ? "#E0574A" : "#C83A2E"}; }
      .stack { display: flex; flex-direction: column; gap: 16px; }
      .split { display: flex; gap: 16px; flex-wrap: wrap; align-items: flex-start; margin-top: 12px; }
      .grow { flex: 1 1 260px; min-width: 0; } .grow2 { flex: 2 1 380px; min-width: 0; }
      .card { background: var(--card-background-color); border-radius: var(--ha-card-border-radius, 12px);
        box-shadow: var(--ha-card-box-shadow, none); border: 1px solid var(--divider-color); }
      .pad { padding: 16px; }
      .head { display: flex; justify-content: space-between; align-items: center; gap: 8px; }
      h3 { margin: 0 0 8px; font-size: 15px; font-weight: 500; }
      button { font: inherit; font-size: 13px; color: var(--primary-color); background: none; border: 1px solid var(--divider-color);
        border-radius: 8px; padding: 4px 10px; cursor: pointer; }
      .muted { color: var(--secondary-text-color); } .small { font-size: 12px; }
      .help { color: var(--secondary-text-color); font-size: 12px; margin: 12px 0 0; line-height: 1.45; }
      .figs { display: flex; flex-wrap: wrap; gap: 12px 32px; margin-bottom: 8px; }
      .fig { display: flex; flex-direction: column; gap: 2px; }
      .big { font-size: 22px; font-weight: 500; font-variant-numeric: tabular-nums; }
      .ctls { display: grid; grid-template-columns: repeat(auto-fill, minmax(240px, 1fr)); gap: 8px 24px; }
      .sub { grid-column: 1 / -1; margin-top: 4px; }
      .ctl { display: grid; grid-template-columns: 1fr auto; align-items: center; gap: 2px 8px; font-size: 13px; }
      .ctl input { grid-column: 1 / -1; width: 100%; accent-color: var(--primary-color); }
      .ctl output { font-variant-numeric: tabular-nums; font-weight: 500; }
      svg { display: block; width: 100%; height: auto; }
      .ax { font-size: 10px; fill: var(--secondary-text-color); }
      .rail { stroke: var(--nx-rail); } .lim { stroke: var(--secondary-text-color); stroke-dasharray: 2 4; opacity: .6; }
      .pv { fill: url(#nx-pvfill); stroke: var(--nx-pv-line); stroke-width: 1.2; stroke-linejoin: round; }
      .load { fill: none; stroke: var(--nx-load); stroke-width: 1.6; }
      .soc { fill: none; stroke: var(--nx-soc); stroke-width: 2.6; stroke-linejoin: round; stroke-linecap: round;
        filter: drop-shadow(0 0 5px color-mix(in srgb, var(--nx-soc) 55%, transparent)); }
      .soc0 { fill: none; stroke: var(--nx-soc0); stroke-width: 1.6; stroke-dasharray: 5 4; }
      .bar { fill: var(--secondary-text-color); opacity: .35; } .full { fill: var(--nx-soc); filter: drop-shadow(0 0 4px color-mix(in srgb, var(--nx-soc) 50%, transparent)); }
      .empty { fill: var(--nx-bad); opacity: .85; }
      .legend { display: flex; flex-wrap: wrap; gap: 4px 14px; font-size: 12px; color: var(--secondary-text-color); margin-top: 6px; }
      .legend span { display: inline-flex; align-items: center; gap: 5px; }
      .legend i { display: inline-block; } .legend i.ln { width: 16px; height: 0; } .legend i.sw { width: 12px; height: 10px; border-radius: 2px; }
      .pvsw { background: var(--nx-pv); border: 1px solid var(--nx-pv-line); }
      table { width: 100%; border-collapse: collapse; font-size: 13px; }
      table.systems { margin: 4px 0 8px; }
      th { text-align: left; font-weight: 500; color: var(--secondary-text-color); font-size: 12px; padding: 4px 6px; }
      td { padding: 6px; border-top: 1px solid var(--divider-color); }
      .num { text-align: right; font-variant-numeric: tabular-nums; white-space: nowrap; }
      .good { color: var(--nx-good); font-weight: 500; } .bad { color: var(--nx-bad); font-weight: 500; } .chg { font-weight: 500; }
          .pfull { --c: #F5A524; } .pempty { --c: #8B5CF6; }
      .pcharge { fill: #0A9BC0; fill-opacity: .16; } .phold { fill: url(#nx-phold); }
      circle.hollow { fill: var(--card-background-color); stroke: var(--c); stroke-width: 2; }
      circle.solid { fill: var(--c); filter: drop-shadow(0 0 3px var(--c)); }
      line.link { stroke: var(--c); stroke-width: 3; stroke-opacity: .35; stroke-linecap: round; }
      .night { fill: var(--primary-text-color); fill-opacity: .04; }
      .ax.strong { fill: var(--primary-text-color); font-weight: 500; }
      .dotp { display: inline-block; width: 9px; height: 9px; border-radius: 50%; background: var(--c); }
    </style>`;
  }
}

if (!customElements.get("noxcast-battery")) customElements.define("noxcast-battery", NoxcastBattery);
