/* Austin serious crash dashboard: the web companion to the Power BI report.
   1. Prepare the crash records  2. Work out the numbers  3. Draw the page  4. Look for newer data */
(function () {
  "use strict";
  const SAVED = window.SAVED;
  const API = "https://data.austintexas.gov/resource/y2wy-tgr5.json";
  const MODES = [["motor_vehicle", "Car or truck"], ["pedestrian", "On foot"], ["motorcycle", "Motorcycle"], ["bicycle", "Bicycle"], ["micromobility", "E-scooter or similar"], ["other", "Other"]];
  const DAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];
  const BLOCKS = ["12-3 am", "3-6 am", "6-9 am", "9 am-12", "12-3 pm", "3-6 pm", "6-9 pm", "9 pm-12"];
  const SHORT = ["12a", "3a", "6a", "9a", "12p", "3p", "6p", "9p"];
  const MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"];
  const HOTSPOT = 5, TOP_ROADS = 10;
  const $ = (id) => document.getElementById(id);
  const css = (name) => getComputedStyle(document.documentElement).getPropertyValue(name).trim();

  let data, filter = {}, mapMode = "hot", roadMode = "count", allRoads = false;

  // ---------- 1. Prepare the crash records ----------
  const radians = (x) => x * Math.PI / 180;
  function milesBetween(lat1, lon1, lat2, lon2) { // haversine formula: straight-line distance on a globe
    const a = Math.sin(radians(lat2 - lat1) / 2) ** 2 + Math.cos(radians(lat1)) * Math.cos(radians(lat2)) * Math.sin(radians(lon2 - lon1) / 2) ** 2;
    return 2 * 3958.8 * Math.asin(Math.sqrt(a));
  }
  function findRoad(street, address, lat) { // police spell the same road many ways, so the first matching rule wins
    const reported = !street || street === "NOT REPORTED" ? (address || "").split(" & ")[0] : street;
    const text = " " + reported.toUpperCase() + " ";
    if (text.includes(" 290 ")) return lat !== null && lat > 30.28 ? "US 290 East" : "Ben White / SH 71";
    const rule = SAVED.roadRules.find((r) => text.includes(r[0]));
    return rule ? rule[1] : "Other road";
  }
  const tidy = (name) => name.toLowerCase().replace(/\bsvrd\b/g, "service road").replace(/\bstate highway\b/g, "SH") // easier to read than all capitals
    .replace(/\b(us|ih|sh|fm|eb|wb|nb|sb)\b/gi, (w) => w.toUpperCase()).replace(/(^|\s)([a-z])/g, (m, a, b) => a + b.toUpperCase());
  function bestName(names) { // the most common address, preferring intersections
    const crossings = names.filter((n) => n.includes(" & "));
    const count = {};
    (crossings.length ? crossings : names).forEach((n) => { count[n] = (count[n] || 0) + 1; });
    const sorted = Object.keys(count).sort((a, b) => count[b] - count[a] || (a < b ? -1 : 1));
    return tidy(sorted[0] || "Address not given");
  }
  const mean = (list) => list.reduce((a, b) => a + b, 0) / list.length;
  function median(list) {
    if (!list.length) return null;
    const s = [...list].sort((a, b) => a - b), m = s.length >> 1;
    return s.length % 2 ? s[m] : (s[m - 1] + s[m]) / 2;
  }
  function prepare(rows, days) {
    const at = {};
    SAVED.fields.forEach((f, i) => { at[f] = i; });
    const crashes = rows.map((r) => {
      const when = r[at.crash_timestamp_ct], date = when.slice(0, 10);
      const lat = r[at.latitude], lon = r[at.longitude];
      let miles = null;
      if (lat !== null && lon !== null) miles = Math.min(...SAVED.hospitals.map((h) => milesBetween(lat, lon, h.lat, h.lon)));
      const hurt = {};
      MODES.forEach(([key, label]) => {
        const n = (r[at[key + "_death_count"]] || 0) + (r[at[key + "_serious_injury_count"]] || 0);
        if (n) hurt[label] = n;
      });
      return {
        date, year: +date.slice(0, 4), day: date.slice(5), lat, lon, miles, hurt,
        weekday: (new Date(date + "T12:00:00Z").getUTCDay() + 6) % 7, block: Math.floor(+when.slice(11, 13) / 3),
        deaths: r[at.death_cnt], place: r[at.location_id] || null, address: r[at.address_display],
        road: findRoad(r[at.rpt_street_name], r[at.address_display], lat)
      };
    });
    const last = Object.keys(days).sort().pop();
    const groups = {};
    crashes.forEach((c) => { if (c.place) (groups[c.place] = groups[c.place] || []).push(c); });
    const places = {};
    Object.keys(groups).filter((k) => groups[k].length >= HOTSPOT).forEach((k) => {
      const g = groups[k], located = g.filter((c) => c.lat !== null);
      if (!located.length) return;
      places[k] = { id: k, name: bestName(g.map((c) => c.address).filter(Boolean)), lat: mean(located.map((c) => c.lat)), lon: mean(located.map((c) => c.lon)), miles: median(located.map((c) => c.miles)) };
    });
    const years = [];
    for (let y = 2021; y <= +last.slice(0, 4); y++) years.push(y);
    return { crashes, days, last, places, years };
  }

  // ---------- 2. Work out the numbers ----------
  const TESTS = {
    year: (c, v) => c.year === v, mode: (c, v) => c.hurt[v] > 0, road: (c, v) => c.road === v,
    place: (c, v) => c.place === v, weekday: (c, v) => c.weekday === v, block: (c, v) => c.block === v
  };
  // Crashes that pass every filter, apart from the ones a chart should ignore
  function pick(...ignore) {
    const active = Object.keys(filter).filter((k) => !ignore.includes(k));
    return data.crashes.filter((c) => active.every((k) => TESTS[k](c, filter[k])));
  }
  const total = (list, get) => list.reduce((sum, x) => sum + get(x), 0);
  function chance(z) { // two-sided P value from a normal score
    const x = Math.abs(z) / Math.SQRT2, t = 1 / (1 + 0.3275911 * x);
    return (((((1.061405429 * t - 1.453152027) * t) + 1.421413741) * t - 0.284496736) * t + 0.254829592) * t * Math.exp(-x * x);
  }
  function monthlyVariation() { // how much more months vary than pure chance would explain
    const end = new Date(data.last + "T12:00:00Z"), next = new Date(end.getTime() + 864e5);
    const lastMonth = next.getUTCMonth() !== end.getUTCMonth() ? data.last.slice(0, 7) : new Date(Date.UTC(end.getUTCFullYear(), end.getUTCMonth(), 0)).toISOString().slice(0, 7);
    let spread = 0, months = 0, yearCount = 0;
    data.years.forEach((y) => {
      const counts = [];
      for (let m = 1; m <= 12; m++) {
        const key = y + "-" + String(m).padStart(2, "0");
        if (key <= lastMonth) counts.push(data.crashes.filter((c) => c.date.startsWith(key)).length);
      }
      if (!counts.length) return;
      const avg = mean(counts);
      spread += total(counts, (n) => (n - avg) ** 2 / avg); months += counts.length; yearCount++;
    });
    return Math.max(1, spread / (months - yearCount));
  }
  function weather() {
    const seriousByDay = {};
    data.crashes.forEach((c) => { seriousByDay[c.date] = (seriousByDay[c.date] || 0) + 1; });
    const sides = { rainy: [], dry: [] };
    for (let t = Date.UTC(2021, 0, 1); ; t += 864e5) {
      const d = new Date(t).toISOString().slice(0, 10);
      if (d > data.last) break;
      if (filter.year && +d.slice(0, 4) !== filter.year) continue;
      if (!(d in SAVED.rain)) continue; // no reading: leave the day out
      sides[SAVED.rain[d] >= 0.01 ? "rainy" : "dry"].push([seriousByDay[d] || 0, data.days[d] || 0]);
    }
    const stats = (list) => {
      const s = list.map((x) => x[0]), m = mean(s);
      return { days: list.length, serious: m, all: mean(list.map((x) => x[1])), error: total(s, (n) => (n - m) ** 2) / (list.length - 1) / list.length };
    };
    const rainy = stats(sides.rainy), dry = stats(sides.dry);
    return { rainy, dry, p: chance((rainy.serious - dry.serious) / Math.sqrt(rainy.error + dry.error)) };
  }
  function daysCovered() { // days in the chosen year, or in the whole period
    const from = Date.UTC(filter.year || 2021, 0, 1), end = Date.parse(data.last);
    const to = filter.year ? Math.min(Date.UTC(filter.year, 11, 31), end) : end;
    return Math.round((to - from) / 864e5) + 1;
  }

  // ---------- 3. Draw the page ----------
  function el(tag, props, ...children) {
    const node = document.createElement(tag);
    Object.entries(props || {}).forEach(([k, v]) => {
      if (k === "class") node.className = v;
      else if (k === "style") Object.assign(node.style, v);
      else if (k === "onclick") node.addEventListener("click", v);
      else if (k === "tip") addTip(node, v);
      else node.setAttribute(k, v);
    });
    node.append(...children.filter((c) => c !== null && c !== undefined));
    return node;
  }
  const tip = $("tip");
  function addTip(node, text) {
    const move = (e) => {
      tip.textContent = text; tip.hidden = false;
      const r = node.getBoundingClientRect(), x = e.clientX || r.left + r.width / 2, y = e.clientY || r.top;
      tip.style.left = Math.max(6, Math.min(x + 14, innerWidth - tip.offsetWidth - 6)) + "px";
      tip.style.top = (y + tip.offsetHeight + 24 > innerHeight ? y - tip.offsetHeight - 12 : y + 18) + "px";
    };
    node.addEventListener("pointermove", (e) => { if (e.pointerType === "mouse") move(e); });
    node.addEventListener("focus", (e) => { if (node.matches(":focus-visible")) move(e); });
    ["pointerleave", "blur", "click"].forEach((n) => node.addEventListener(n, () => { tip.hidden = true; }));
  }
  const plural = (n, one, many) => n.toLocaleString("en-US") + " " + (n === 1 ? one : many);
  const crashesText = (n) => plural(n, "serious crash", "serious crashes");
  const longDate = (d) => MONTHS[+d.slice(5, 7) - 1] + " " + +d.slice(8, 10) + ", " + d.slice(0, 4);
  const shortDate = (d) => MONTHS[+d.slice(5, 7) - 1].slice(0, 3) + " " + +d.slice(8, 10);
  const percent = (x) => (x > 0 ? "+" : x < 0 ? "−" : "") + Math.abs(Math.round(x * 100)) + "%";

  function toggle(changes) { // click once to filter, click again to undo
    const same = Object.keys(changes).every((k) => filter[k] === changes[k]);
    Object.keys(changes).forEach((k) => { if (same) delete filter[k]; else filter[k] = changes[k]; });
    draw();
  }
  const isOn = (key, value) => filter[key] === value;
  const faded = (key, value) => (key in filter && filter[key] !== value ? " dim" : "");

  function drawFilters() {
    const fill = (id, key, options) => {
      const s = $(id);
      s.replaceChildren(el("option", { value: "" }, "All"), ...options.map((o) => el("option", { value: o }, String(o))));
      s.value = key in filter ? filter[key] : "";
    };
    fill("fYear", "year", [...data.years].reverse());
    fill("fMode", "mode", MODES.map((m) => m[1]));
    fill("fRoad", "road", [...new Set(data.crashes.map((c) => c.road))].filter((r) => r !== "Other road").sort());
    const chips = [];
    const chip = (key, text) => { if (key in filter) chips.push(el("button", { type: "button", class: "chip", "aria-label": "Remove filter: " + text(), onclick: () => { delete filter[key]; draw(); } }, text())); };
    chip("place", () => data.places[filter.place].name);
    chip("weekday", () => DAYS[filter.weekday]);
    chip("block", () => BLOCKS[filter.block]);
    $("chips").replaceChildren(...chips);
    $("reset").disabled = !Object.keys(filter).length;
  }

  function drawCards() {
    const latest = data.years[data.years.length - 1], year = filter.year || latest, partial = year === latest;
    const until = partial ? data.last.slice(5) : "12-31";
    const rows = pick("year"), upTo = (y) => rows.filter((c) => c.year === y && c.day <= until);
    const now = upTo(year), before = upTo(year - 1), hasBefore = data.years.includes(year - 1);
    const miles = median(pick().map((c) => c.miles).filter((m) => m !== null));
    const card = (value, label) => el("div", { class: "card" }, el("b", {}, value), el("span", {}, label));
    $("cards").replaceChildren(
      card(now.length.toLocaleString("en-US"), "Serious crashes in " + year + (partial ? ", to " + shortDate(data.last) : "")),
      card(hasBefore ? before.length.toLocaleString("en-US") : "–", hasBefore ? (partial ? "Same dates in " : "In ") + (year - 1) : "No earlier year in the data"),
      card(hasBefore && before.length ? percent(now.length / before.length - 1) : "–", "Change"),
      card(total(now, (c) => c.deaths).toLocaleString("en-US"), "People killed in " + year + (partial ? ", to " + shortDate(data.last) : "")),
      card(miles === null ? "–" : miles.toFixed(1) + " mi", "Middle distance to an ER" + (filter.year ? "" : ", since 2021"))
    );
    const note = $("test");
    if (Object.keys(filter).length) { note.textContent = "Showing " + crashesText(pick().length) + ". Small groups move up and down a lot by chance."; return; }
    const v = monthlyVariation();
    const p = (y) => { const b = upTo(y).length; return chance((now.length - b) / Math.sqrt(v * (now.length + b))); };
    const say = (x) => (x < 0.01 ? "is clear" : x < 0.05 ? "is borderline" : "could still be chance");
    note.replaceChildren(el("b", {}, "How sure is this? "), "Crash counts jump around from month to month. Allowing for that, the change since " + (latest - 1) + " " + say(p(latest - 1)) + ". The change since 2022, from " + upTo(2022).length + " to " + now.length + ", " + say(p(2022)) + ".");
  }

  function bars(id, rows, key, unit) {
    const max = Math.max(...rows.map((r) => r.value), 1e-9);
    $(id).replaceChildren(...rows.map((r) => el("button", { type: "button", class: "bar" + faded(key, r.name), "aria-pressed": isOn(key, r.name), tip: r.tip, onclick: () => toggle({ [key]: r.name }) },
      el("span", { class: "name" }, r.name), el("span", { class: "t" }, el("i", { style: { width: (100 * r.value / max) + "%" } })), el("span", { class: "n" }, r.label, el("span", { class: "sr" }, " " + unit)))));
  }

  function drawYears() {
    const rows = pick("year"), until = data.last.slice(5), latest = data.years[data.years.length - 1];
    const counts = data.years.map((y) => {
      const all = rows.filter((c) => c.year === y), same = all.filter((c) => c.day <= until).length;
      return { y, same, rest: all.length - same };
    });
    const max = Math.max(...counts.map((c) => c.same + c.rest), 1), height = 150;
    $("yearSub").textContent = "Numbers compare the same dates in every year: January 1 to " + longDate(data.last).split(",")[0];
    $("legA").textContent = "January 1 to " + longDate(data.last).split(",")[0];
    $("years").replaceChildren(...counts.map((c) => el("button", { type: "button", class: faded("year", c.y).trim(), "aria-pressed": isOn("year", c.y), onclick: () => toggle({ year: c.y }), tip: c.y + "\n" + crashesText(c.same) + " to " + shortDate(data.last) + (c.y === latest ? "" : "\n" + crashesText(c.same + c.rest) + " in the full year") },
      el("span", { class: "v" }, String(c.same)),
      c.rest ? el("span", { class: "rest", style: { height: (height * c.rest / max) + "px" } }) : null,
      el("span", { class: "same", style: { height: (height * c.same / max) + "px", borderRadius: c.rest ? "0" : "4px 4px 0 0" } }),
      el("span", { class: "y" }, String(c.y)))));
  }

  function drawModes() {
    const rows = pick("mode");
    bars("modes", MODES.map(([, name]) => { const n = total(rows, (c) => c.hurt[name] || 0); return { name, value: n, label: n.toLocaleString("en-US"), tip: name + "\n" + plural(n, "person", "people") + " killed or seriously hurt" }; }), "mode", "people");
  }

  function drawRoads() {
    const rate = roadMode === "rate";
    const rows = rate ? pick("road", "weekday", "block", "place") : pick("road");
    const count = {};
    rows.forEach((c) => { if (c.road !== "Other road") count[c.road] = (count[c.road] || 0) + 1; });
    let list;
    if (rate) {
      const days = daysCovered();
      list = Object.keys(SAVED.miles).map((name) => {
        const n = count[name] || 0, r = n / (SAVED.miles[name] * days) * 1e8, w = n ? Math.exp(1.96 / Math.sqrt(n)) : 1;
        return { name, value: r, label: r.toFixed(1), tip: name + "\n" + r.toFixed(1) + " serious crashes per 100 million miles\n" + (n ? "Likely range " + (r / w).toFixed(1) + " to " + (r * w).toFixed(1) + ", from " + crashesText(n) : "No crashes match the filters") };
      });
    } else list = Object.keys(count).map((name) => ({ name, value: count[name], label: count[name].toLocaleString("en-US"), tip: name + "\n" + crashesText(count[name]) }));
    list.sort((a, b) => b.value - a.value || (a.name < b.name ? -1 : 1));
    const shown = allRoads ? list : list.filter((r, i) => i < TOP_ROADS || r.name === filter.road || (rate && r.name === "I-35"));
    bars("roads", shown, "road", rate ? "serious crashes per 100 million miles driven" : "serious crashes");
    const ties = list.length > 1 && list[0].value > 0;
    $("roadTitle").textContent = ties ? (rate ? list[0].name + " has the highest rate for its traffic" : list[0].name + " has the most serious crashes") : "Main roads";
    $("roadSub").textContent = rate ? "Serious crashes per 100 million miles driven. Ignores the day, time and place filters." : "Busy roads collect more crashes. Switch to Per mile driven to compare fairly.";
    $("more").hidden = list.length <= TOP_ROADS;
    $("more").textContent = allRoads ? "Show fewer roads" : "Show all " + list.length + " roads";
  }

  function drawHeat() {
    const rows = pick("weekday", "block"), grid = DAYS.map(() => BLOCKS.map(() => 0));
    rows.forEach((c) => { grid[c.weekday][c.block]++; });
    const max = Math.max(...grid.flat(), 1), cells = [el("span", {})];
    BLOCKS.forEach((b, j) => cells.push(el("button", { type: "button", class: "lab" + (isOn("block", j) ? " on" : ""), "aria-label": "Filter to " + b, "aria-pressed": isOn("block", j), tip: b, onclick: () => toggle({ block: j }) }, SHORT[j])));
    DAYS.forEach((d, i) => {
      cells.push(el("button", { type: "button", class: "lab row" + (isOn("weekday", i) ? " on" : ""), "aria-label": "Filter to " + d, "aria-pressed": isOn("weekday", i), onclick: () => toggle({ weekday: i }) }, d));
      BLOCKS.forEach((b, j) => {
        const n = grid[i][j], t = n / max, mix = (a, z) => Math.round(a + (z - a) * t);
        const dim = ("weekday" in filter && filter.weekday !== i) || ("block" in filter && filter.block !== j);
        cells.push(el("button", { type: "button", class: dim ? "dim" : "", "aria-pressed": isOn("weekday", i) && isOn("block", j), "aria-label": d + " " + b + ", " + crashesText(n), tip: d + ", " + b + "\n" + crashesText(n), onclick: () => toggle({ weekday: i, block: j }), style: { background: `rgb(${mix(234, 28)},${mix(241, 82)},${mix(249, 148)})`, color: t > 0.62 ? "#fff" : "#0d1b2e" } }, String(n)));
      });
    });
    $("heat").replaceChildren(...cells);
  }

  function drawRain() {
    const w = weather(), more = w.rainy.serious > w.dry.serious;
    $("rainTitle").textContent = w.p >= 0.05 ? "Rainy days: no clear difference in serious crashes" : "Rainy days have " + (more ? "more" : "fewer") + " serious crashes";
    $("rainSub").textContent = "Average per day, " + plural(w.rainy.days, "rainy day", "rainy days") + " and " + plural(w.dry.days, "dry day", "dry days") + (filter.year ? " in " + filter.year : "") + ". Only the year filter applies.";
    const block = (title, key, digits) => {
      const max = Math.max(w.rainy[key], w.dry[key]);
      return el("div", {}, el("h3", {}, title), ...[["Rainy", w.rainy], ["Dry", w.dry]].map(([name, s]) => el("div", { class: "r" }, el("span", {}, name), el("span", { class: "t" }, el("i", { style: { width: (100 * s[key] / max) + "%" } })), el("span", { class: "n" }, s[key].toFixed(digits)))));
    };
    $("rain").replaceChildren(block("Serious crashes", "serious", 2), block("Crashes of every kind", "all", 1));
  }

  // Map: a street map on top of a saved drawing, so there is still a map if the street map cannot load
  const map = L.map("map", { preferCanvas: true, scrollWheelZoom: false, minZoom: 9 }).setView([30.29, -97.72], 11);
  L.imageOverlay("assets/austin_map.png", [[30.15, -97.954], [30.49, -97.516]], { alt: "Drawn map of Austin", pane: "tilePane", zIndex: 0 }).addTo(map);
  if (location.protocol.startsWith("http")) {
    L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", { maxZoom: 19, zIndex: 1, attribution: '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors' }).addTo(map);
  }
  SAVED.hospitals.forEach((h) => L.marker([h.lat, h.lon], { icon: L.divIcon({ className: "hosp", html: "H", iconSize: [20, 20] }), alt: h.name, keyboard: false }).bindTooltip(h.name + (h.trauma === "None" ? "" : " (" + h.trauma + " trauma center)")).addTo(map));
  const dots = L.layerGroup().addTo(map);
  const distanceColor = (m) => (m === null ? "#8a95a5" : m < 2 ? css("--near") : m < 4 ? css("--mid") : css("--far"));

  function mapsLink(p, street) {
    const at = p.lat.toFixed(6) + "%2C" + p.lon.toFixed(6);
    return street ? "https://www.google.com/maps/@?api=1&map_action=pano&viewpoint=" + at : "https://www.google.com/maps/search/?api=1&query=" + at;
  }
  function drawMap() {
    dots.clearLayers();
    const rows = pick("place"), found = {};
    rows.forEach((c) => { if (c.place in data.places) { const f = found[c.place] = found[c.place] || { n: 0, killed: 0 }; f.n++; f.killed += c.deaths; } });
    const list = Object.keys(found).map((id) => ({ ...data.places[id], ...found[id] })).sort((a, b) => b.n - a.n || b.killed - a.killed || (a.name < b.name ? -1 : 1));
    if (mapMode === "hot") {
      list.forEach((p) => {
        const on = isOn("place", p.id), off = "place" in filter && !on;
        const text = el("div", {}, el("b", {}, p.name), el("br"), crashesText(p.n) + ", " + p.killed + " killed", el("br"), p.miles.toFixed(1) + " miles to an ER");
        L.circleMarker([p.lat, p.lon], { radius: 4 + 3 * Math.sqrt(p.n), color: on ? css("--ink") : "#fff", weight: on ? 3 : 2, fillColor: distanceColor(p.miles), fillOpacity: off ? 0.3 : 0.88 }).bindTooltip(text).on("click", () => toggle({ place: p.id })).addTo(dots);
      });
    } else {
      pick().forEach((c) => {
        if (c.lat === null) return;
        const text = el("div", {}, el("b", {}, c.address ? tidy(c.address) : c.road), el("br"), longDate(c.date) + ", " + BLOCKS[c.block], el("br"), c.deaths ? c.deaths + " killed" : "Serious injury");
        L.circleMarker([c.lat, c.lon], { radius: c.deaths ? 6 : 4, color: "#fff", weight: 1, fillColor: distanceColor(c.miles), fillOpacity: 0.8 }).bindTooltip(text).addTo(dots);
      });
    }
    $("mapTitle").textContent = "place" in filter ? data.places[filter.place].name : list.length ? (Object.keys(filter).length ? "Most serious crashes: " : "Start with ") + list[0].name : "No hotspots match these filters";
    $("places").replaceChildren(...list.map((p) => el("tr", { class: isOn("place", p.id) ? "on" : "" },
      el("td", {}, el("button", { type: "button", "aria-pressed": isOn("place", p.id), onclick: () => { toggle({ place: p.id }); if ("place" in filter) map.setView([p.lat, p.lon], 14); } }, p.name)),
      el("td", { class: "n" }, String(p.n)), el("td", { class: "n" }, String(p.killed)), el("td", { class: "n" }, p.miles.toFixed(1)),
      el("td", {}, el("a", { href: mapsLink(p), target: "_blank", rel: "noopener", "aria-label": "Open " + p.name + " in Google Maps" }, "Map"), " ", el("a", { href: mapsLink(p, true), target: "_blank", rel: "noopener", "aria-label": "Open " + p.name + " in Google Street View" }, "Street")))));
  }

  function draw() {
    const scroll = document.querySelector(".places-box").scrollTop;
    drawFilters(); drawCards(); drawMap(); drawYears(); drawModes(); drawRoads(); drawHeat(); drawRain();
    document.querySelector(".places-box").scrollTop = scroll;
  }

  [["fYear", "year", Number], ["fMode", "mode", String], ["fRoad", "road", String]].forEach(([id, key, type]) => $(id).addEventListener("change", (e) => {
    if (e.target.value) filter[key] = type(e.target.value); else delete filter[key];
    draw();
  }));
  $("reset").addEventListener("click", () => { filter = {}; draw(); map.setView([30.29, -97.72], 11); });
  $("more").addEventListener("click", () => { allRoads = !allRoads; drawRoads(); });
  const press = (name, set) => document.querySelectorAll("[data-" + name + "]").forEach((b) => b.addEventListener("click", () => {
    document.querySelectorAll("[data-" + name + "]").forEach((x) => x.setAttribute("aria-pressed", x === b));
    set(b.dataset[name]);
  }));
  press("map", (v) => { mapMode = v; drawMap(); });
  press("road", (v) => { roadMode = v; drawRoads(); });

  // ---------- 4. Look for newer data ----------
  async function ask(query) {
    const response = await fetch(API + "?" + new URLSearchParams(query), { signal: AbortSignal.timeout(45000) });
    if (!response.ok) throw new Error("The city site answered " + response.status);
    return response.json();
  }
  async function loadLive() {
    const text = new Set(["crash_timestamp_ct", "rpt_street_name", "address_display", "location_id"]);
    const [serious, perDay] = await Promise.all([
      ask({ $select: SAVED.fields.join(","), $where: SAVED.whereSerious, $order: "id", $limit: 50000 }),
      ask({ $select: "date_trunc_ymd(crash_timestamp_ct) as d,count(*) as n", $where: SAVED.where, $group: "d", $order: "d", $limit: 50000 })
    ]);
    if (serious.length < SAVED.rows.length * 0.95) throw new Error("The live data looks incomplete");
    const rows = serious.map((r) => SAVED.fields.map((f) => (text.has(f) ? r[f] || "" : r[f] === undefined || r[f] === null || r[f] === "" ? null : +r[f])));
    return prepare(rows, Object.fromEntries(perDay.map((r) => [r.d.slice(0, 10), +r.n])));
  }
  const newest = () => "Newest crash record: " + longDate(data.last) + ". ";
  data = prepare(SAVED.rows, SAVED.days);
  draw();
  $("fresh").textContent = newest() + "Checking for newer records…";
  loadLive().then((live) => {
    data = live;
    if ("place" in filter && !(filter.place in data.places)) delete filter.place;
    draw();
    $("fresh").textContent = newest() + "Crash records loaded just now from the City of Austin. Weather was saved on " + longDate(SAVED.saved) + ", and traffic and hospitals on " + longDate(SAVED.savedOnce || SAVED.saved) + ".";
  }).catch(() => {
    $("fresh").textContent = newest() + "This is a saved copy from " + longDate(SAVED.saved) + ", because the city’s data site did not answer.";
  });
})();
