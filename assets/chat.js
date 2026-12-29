/* CrashLens: the chat on the dashboard. It sends a question to the AI agents in the analyst folder and shows the reply.
   With no server running, as on GitHub Pages, it offers saved real answers instead. */
(function () {
  "use strict";
  const LIVE = "https://austin-crash-dashboard.onrender.com"; // the live version, where visitors type their own questions. GitHub Pages links to it
  const EXAMPLES = ["Which roads are most dangerous at night?", "Which road has the most serious crashes per mile driven?", "Show the number of people killed each year.", "How many crashes were caused by drunk drivers?"];
  const STEPS = { planner: "Planned the question", write_sql: "Wrote a query", run_sql: "Ran the query", checker: "Checked the result", give_up: "Stopped after three tries" };
  let saved = null, busy = false;

  // Build elements with textContent, never innerHTML, so text from the AI cannot run as code
  function el(tag, props = {}, ...children) {
    const node = Object.assign(document.createElement(tag), props);
    node.append(...children.filter(Boolean));
    return node;
  }
  const isNumber = (value) => typeof value === "number";
  const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
  const isDate = (name) => /year|month|hour/i.test(name);
  const show = (value, name = "") => value === null ? "none" : /^(crash_)?month$/i.test(name) && MONTHS[value - 1] ? MONTHS[value - 1] : isNumber(value) && !isDate(name) ? value.toLocaleString("en-US", { maximumFractionDigits: 2 }) : String(value);
  const label = (name) => name.replace(/_/g, " ");

  // ---------- The parts of an answer ----------
  function chart(report) { // the last column of numbers is drawn, and the columns before the first one are its names
    const { columns, rows } = report;
    const numbers = columns.map((_, i) => rows.every((row) => isNumber(row[i])));
    const value = numbers.lastIndexOf(true), first = columns.findIndex((name, i) => numbers[i] && !isDate(name));
    if (report.chart === "none" || rows.length < 2 || rows.length > 40 || value < 1 || rows.some((row) => row[value] < 0)) return null;
    const names = rows.map((row) => row.slice(0, first).map((v, i) => show(v, columns[i])).join("-") || String(row[0]));
    const values = rows.map((row) => row[value]), top = Math.max(...values) || 1;
    const box = el("div", { className: "chat-chart" }, el("p", { textContent: label(columns[value]) }));
    if (report.chart === "line") box.append(line(names, values, top, columns[value]));
    else values.forEach((v, i) => {
      const bar = el("i");
      bar.style.width = 78 * v / top + "%";
      box.append(el("div", { className: "chat-bar" }, el("div", { textContent: names[i] }), el("span", {}, bar, el("b", { textContent: show(v) }))));
    });
    return box;
  }
  function line(names, values, top, title) { // starts at zero, so a small change does not look big
    const svg = (tag, props, text = "") => { const n = document.createElementNS("http://www.w3.org/2000/svg", tag); Object.entries(props).forEach(([k, v]) => n.setAttribute(k, v)); n.textContent = text; return n; };
    const W = 420, x = (i) => 18 + i * (W - 36) / (values.length - 1), y = (v) => 160 - 130 * v / top;
    const picture = svg("svg", { viewBox: `0 0 ${W} 190`, role: "img", "aria-label": `Line chart of ${label(title)}. The table below has the numbers.` });
    picture.append(svg("line", { x1: 0, x2: W, y1: 160, y2: 160, stroke: "#aab5c3" }));
    picture.append(svg("polyline", { points: values.map((v, i) => `${x(i)},${y(v)}`).join(" "), fill: "none", stroke: "#2f6db5", "stroke-width": 2 }));
    const every = Math.ceil(values.length / 8);
    values.forEach((v, i) => {
      const dot = svg("circle", { cx: x(i), cy: y(v), r: 4, fill: "#2f6db5", stroke: "#fff", "stroke-width": 2 });
      dot.append(svg("title", {}, `${names[i]}: ${show(v)}`));
      picture.append(dot);
      if (i % every === 0) picture.append(svg("text", { x: x(i), y: 179, "text-anchor": "middle" }, names[i]));
      if (values.length <= 8) picture.append(svg("text", { x: x(i), y: y(v) - 10, "text-anchor": "middle", class: "value" }, show(v)));
    });
    return picture;
  }
  function table(columns, rows) {
    const side = (i) => rows.length && rows.every((row) => isNumber(row[i]) || row[i] === null) ? "n" : "";
    return el("div", { className: "chat-scroll" }, el("table", {},
      el("thead", {}, el("tr", {}, ...columns.map((c, i) => el("th", { className: side(i), textContent: label(c) })))),
      el("tbody", {}, ...rows.map((row) => el("tr", {}, ...row.map((v, i) => el("td", { className: side(i), textContent: show(v, columns[i]) })))))));
  }
  function answer(report) {
    const parts = [el("p", { className: "chat-answer", textContent: report.answer })];
    if (report.status === "answered") parts.push(
      el("p", { className: "chat-small", textContent: report.meaning }), chart(report),
      el("ul", { className: "chat-notes" }, ...report.caveats.map((note) => el("li", { textContent: note }))),
      el("details", {}, el("summary", { textContent: "The numbers" }), table(report.columns, report.rows),
        report.truncated && el("p", { className: "chat-small", textContent: "Only the first 100 rows are shown." })));
    const tries = report.attempts;
    if (tries.length) parts.push(el("details", {}, el("summary", { textContent: tries.length === 1 ? "The query" : `The query, after ${tries.length} tries` }),
      ...tries.flatMap((t) => [el("pre", { textContent: t.sql }), t.problem && el("p", { className: "chat-problem", textContent: "Sent back: " + t.problem })])));
    parts.push(el("p", { className: "chat-small", textContent: saved ? `Real answer from ${report.model}, saved on ${saved.date}.` : `${report.calls} AI ${report.calls === 1 ? "call" : "calls"} with ${report.model}.` }));
    return parts.filter(Boolean);
  }

  // ---------- The panel ----------
  const icon = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  icon.setAttribute("viewBox", "0 0 24 24");
  icon.setAttribute("aria-hidden", "true");
  const bubble = document.createElementNS("http://www.w3.org/2000/svg", "path");
  bubble.setAttribute("fill", "currentColor");
  bubble.setAttribute("d", "M4 3h16a2 2 0 0 1 2 2v11a2 2 0 0 1-2 2h-8.5L6 22.2V18H4a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2zm3 5v2h10V8zm0 4v2h7v-2z");
  icon.append(bubble);
  const opener = el("button", { type: "button", className: "chat-open", hidden: true }, icon, "Ask the data");
  const closer = el("button", { type: "button", className: "chat-close", ariaLabel: "Close the chat", textContent: "×" });
  const subtitle = el("p", { textContent: "Multi-Agent AI Data Analyst" });
  const log = el("div", { className: "chat-log", ariaLive: "polite" });
  const input = el("input", { maxLength: 300, minLength: 3, required: true, autocomplete: "off", placeholder: "Ask about crashes in Austin", ariaLabel: "Your question" });
  const send = el("button", { textContent: "Ask" });
  const form = el("form", { className: "chat-form" }, input, send);
  const foot = el("p", { className: "chat-foot" });
  const panel = el("section", { className: "chat", hidden: true, role: "dialog", ariaLabel: "CrashLens chat" },
    el("div", { className: "chat-top" }, el("div", {}, el("h2", { textContent: "CrashLens" }), subtitle), closer), log, form, foot);

  function open() {
    panel.hidden = false;
    opener.hidden = true;
    (form.hidden ? closer : input).focus();
  }
  function close() {
    panel.hidden = true;
    opener.hidden = false;
    opener.focus();
  }
  function setBusy(value) {
    busy = value;
    send.disabled = value;
    panel.querySelectorAll(".chat-examples button").forEach((b) => { b.disabled = value; });
  }
  async function ask(question) {
    if (busy) return;
    const asked = el("p", { className: "chat-q", textContent: question });
    const reply = el("div", {}), fill = (...parts) => {
      reply.replaceChildren(...parts);
      log.scrollTop = asked.offsetTop - log.offsetTop - 12; // keep the question at the top, so the answer reads from its start
    };
    const say = (text) => fill(el("p", { className: "chat-answer", textContent: text }));
    log.append(asked, reply);
    if (saved) return fill(...answer(saved.answers.find((a) => a.question === question)));

    setBusy(true);
    const now = el("li", { textContent: "Reading the question…" }), steps = el("ul", { className: "chat-steps" }, now);
    fill(steps);
    try {
      const response = await fetch("api/ask", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ question }) });
      if (!response.ok) return say(response.status === 429 ? (await response.json()).detail : "That question could not be sent. Please use 3 to 300 characters.");
      const reader = response.body.pipeThrough(new TextDecoderStream()).getReader();
      let text = "", finished = false;
      for (;;) { // each line is one finished step, and the last line is the answer
        const { value, done } = await reader.read();
        if (done) break;
        const lines = (text + value).split("\n");
        text = lines.pop();
        for (const item of lines.map((l) => JSON.parse(l))) {
          if (item.step) { now.before(el("li", { textContent: "✓ " + STEPS[item.step] })); now.textContent = "Working…"; }
          if (item.done) { finished = true; fill(...answer(item.done)); }
          if (item.error) { finished = true; say(item.error); }
        }
      }
      if (!finished) say("The connection was cut. Please try again.");
    } catch {
      say("The server did not answer. Check that it is still running, then try again.");
    } finally {
      setBusy(false);
    }
  }
  function offer(intro, questions) {
    log.append(el("p", { textContent: intro }), el("div", { className: "chat-examples" },
      ...questions.map((q) => el("button", { type: "button", textContent: q, onclick: () => ask(q) }))));
  }

  async function start() {
    const get = (url) => fetch(url).then((r) => r.ok ? r.json() : null).catch(() => null);
    const live = await get("api/about");
    if (live) {
      offer("Ask a question in plain English. One AI agent plans, one writes the query and one checks the result. Each question is answered on its own.", EXAMPLES);
      foot.textContent = `Data to ${live.last}. AI can be wrong, so every answer shows its query. Do not type personal information.`;
    } else {
      saved = await get("assets/chat-answers.json");
      form.hidden = true;
      if (saved) offer(`Pick a question. These are real answers from the AI agents, saved on ${saved.date}. ${LIVE ? "" : "Typing your own question needs the live version."}`, saved.answers.map((a) => a.question));
      else if (location.protocol === "file:") offer("The chat needs its server. Start it with the steps in analyst/README.md, then open http://localhost:8000", []);
      else return; // nothing to offer, so show no button
      foot.textContent = "AI can be wrong, so every answer shows its query.";
      if (saved && LIVE) form.after(el("div", { className: "chat-live" },
        el("a", { href: LIVE.replace(/\/+$/, "") + "/#chat", target: "_blank", rel: "noopener", textContent: "Ask your own question" }),
        el("p", { textContent: "Opens the live version. It sleeps when nobody uses it, so it may take about a minute to wake." })));
    }
    document.body.append(opener, panel);
    opener.hidden = false;
    opener.addEventListener("click", open);
    closer.addEventListener("click", close);
    panel.addEventListener("keydown", (event) => { if (event.key === "Escape") close(); });
    form.addEventListener("submit", (event) => {
      event.preventDefault();
      const question = input.value.trim();
      if (question.length < 3 || busy) return;
      input.value = "";
      ask(question);
    });
    const byLink = () => { if (location.hash === "#chat") open(); }; // the Power BI button opens .../#chat
    window.addEventListener("hashchange", byLink);
    byLink();
  }
  start();
})();
