// PixelMind console: polls /api/live and draws the current moment.
const $ = (id) => document.getElementById(id);
const LAYER = { fast: "Jev", slow: "Qwen-VL", heuristic: "Our code", random: "Random", system: "System" };
let THRESHOLD = 0.3;  // Jev asks Qwen-VL below this; each test says its own
const MAX_COUNTERS_SHOWN = 12;
// Board cells are drawn in the colour the game names ("red", "Blue Item"); other kinds get a stable hue.
const TILE = { red: "#d8433c", green: "#3fa35a", blue: "#3b7fd9", yellow: "#e6b422", purple: "#8c56c9",
  orange: "#e8853a", pink: "#e06aa8", cyan: "#3bb6c4", white: "#e8ecf0", brown: "#8a5a3c" };
const SPECIAL = { rocket_h: ["\u2194", "horizontal rocket"], rocket_v: ["\u2195", "vertical rocket"],
  tnt: ["\u2738", "TNT"], ball: ["\u25C9", "light ball"], propeller: ["\u2723", "propeller"] };
const ORACLE = { crash: "Crash", freeze: "Freeze", soft_lock: "Soft lock", rendering: "Rendering", invariant: "Game rule broken",
  vlm: "Looks wrong" };
const DEVICE = { unity: "Unity, on this computer", ios: "iPhone", android: "Android phone" };
const STRATEGY = { hierarchical: "Jev + Qwen-VL", fast_only: "Jev only", vlm_every_step: "Qwen-VL every step",
  heuristic: "Our code only", random: "Random taps" };
const MODEL_STRATEGIES = ["hierarchical", "fast_only", "vlm_every_step"];
const SLOTS = 40;  // pictures on the film strip
let lastFrame = -1, lastLog = -1, shownBugs = 0, wasRunning = false, options = null;
let choosing = false;  // the user asked for the "New test" page while an old result is still there
let starting = false;  // Start was pressed, the server has not said "running" yet
let now = null;        // the last /api/live answer
let opened = null;     // a finished test from the runs folder, shown instead of the live one
let peeked = null;     // a past step shown in the phone instead of the live picture
async function api(path, opts) {
  const r = await fetch(path, opts);
  if (!r.ok) throw new Error((await r.json().catch(() => ({}))).detail || r.statusText);
  return r.json();
}

// ---- new test ------------------------------------------------------------------------------------
const picked = (name) => (document.querySelector(`input[name=${name}]:checked`) || {}).value;

// The line under the name says what it runs on, so "Gem-Match3 (Unity, PixelMind Bridge)" is "Gem-Match3".
const gameName = (p) => p.target.replace(/ \((Unity, PixelMind Bridge|iPhone)\)$/, "");

async function loadOptions() {
  options = await api("/api/options");
  const first = options.profiles.find((p) => p.file === "gemmatch3-bugs.yaml") || options.profiles[0];
  $("profile").innerHTML = options.profiles.map((p) => `
    <label class="opt"><input type="radio" name="profile" value="${escapeHtml(p.file)}" ${p === first ? "checked" : ""}>
    <b>${escapeHtml(gameName(p))}</b><span>${DEVICE[p.device] || escapeHtml(p.device)}</span></label>`).join("");
  if (!options.has_key) {
    for (const v of MODEL_STRATEGIES) document.querySelector(`input[name=strategy][value=${v}]`).disabled = true;
    document.querySelector("input[name=strategy][value=heuristic]").checked = true;
  }
  showHint();
}

// Says what the chosen game needs before Start is pressed (a phone, a built Unity game, nothing).
function showHint() {
  const p = options.profiles.find((x) => x.file === picked("profile"));
  let hint = "", bad = false;
  if (p && p.device === "unity") {
    bad = !!p.problem;
    hint = p.problem || "The game opens in its own window on this computer.";
  } else if (p) {
    const dev = options.devices[0];
    hint = p.device === "ios" ? "Needs an unlocked iPhone with WebDriverAgent running."
      : dev ? `Connected: ${dev.model} (${dev.serial}).`
        : "No Android phone found. Connect one with USB debugging turned on.";
    bad = p.device === "android" && !dev;
  }
  say(hint + (options.has_key ? "" : " No OpenRouter key, so the models are off."), bad);
}
function say(text, bad) {
  $("device-hint").textContent = text;
  $("device-hint").classList.toggle("bad", !!bad);
}
$("start-form").addEventListener("change", showHint);

$("start-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  $("start").disabled = true;
  try {
    await api("/api/runs", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ profile: picked("profile"), strategy: picked("strategy") }),
    });
    choosing = false; starting = true; opened = null;
    resetLive();
    await tick();
  } catch (err) {
    say(err.message, true);
  }
  starting = false;
  $("start").disabled = false;
});
$("stop").addEventListener("click", () => { $("stop").disabled = true; api("/api/stop", { method: "POST" }); });
$("again").addEventListener("click", () => {
  choosing = true;
  loadOptions();
  showRecent();
  go("");
});

const runLink = (r) => `#run/${encodeURIComponent(r.id)}`;
const runPicture = (r) => framePath(r.id, Math.max(0, Math.floor(r.steps / 2)));

// The last few tests, on the start page: open one again instead of running it again.
async function showRecent() {
  const runs = (await api("/api/runs")).slice(0, 4);
  $("recent").hidden = !runs.length;
  $("recent-list").innerHTML = runs.map((r) => `
    <li><a href="${runLink(r)}"><img src="${runPicture(r)}" alt=""><span><b>${count(r.bugs, "bug")} in ${r.steps} steps</b>
    <span>${escapeHtml(r.profile)}, ${STRATEGY[r.strategy] || r.strategy}, ${when(r.when)}</span></span></a></li>`).join("");
}

// ---- which page is up: new test, the bench, or past tests -----------------------------------------
let view = "live";
function stage() {
  const setup = !opened && (choosing || !now || (!now.running && !now.frame_id && !now.error && !starting));
  $("history").hidden = view !== "history";
  $("setup").hidden = view !== "live" || !setup;
  $("live").hidden = view !== "live" || setup;
  $("running").hidden = view !== "live" || setup;
}
document.querySelectorAll(".view").forEach((b) => b.addEventListener("click", () => {
  go(b.dataset.view === "history" ? "past" : "");
}));

// The address says what is open (#past, #run/<folder>), so Back, reload and a bookmark work.
function go(where) {
  if (location.hash.slice(1) === where) route();
  else location.hash = where;
}
async function route() {
  const where = location.hash.slice(1), id = where.startsWith("run/") ? decodeURIComponent(where.slice(4)) : null;
  view = where === "past" ? "history" : "live";
  if (opened && opened.run !== id) { opened = null; resetLive(); }
  if (id && !opened) {
    try {
      const run = await api(`/api/runs/${encodeURIComponent(id)}`);
      if (location.hash.slice(1) !== where) return;  // the user went on to something else meanwhile
      opened = run;
    } catch (err) {
      say(err.message, true);
      choosing = true;
      return go("");
    }
    resetLive();
    render(opened);
  }
  document.querySelectorAll(".view").forEach((x) => x.classList.toggle("on", (x.dataset.view === "history") === (view === "history" || !!id)));
  if (view === "history") loadRuns();
  if (!opened) await tick();
  stage();
}
addEventListener("hashchange", route);

// ---- film, report or map: the same test, laid out three ways ---------------------------------------
function setLayout(name) {
  document.body.dataset.layout = name;
  document.querySelectorAll(".layout").forEach((b) => {
    b.classList.toggle("on", b.dataset.layout === name);
    b.setAttribute("aria-pressed", b.dataset.layout === name);
  });
  try { localStorage.setItem("pixelmind-layout", name); } catch { /* private window: not remembered */ }
  if (now && now.frame_id) { drawFilm(now); drawMap(now); }
}
document.querySelectorAll(".layout").forEach((b) => b.addEventListener("click", () => setLayout(b.dataset.layout)));

// ---- tabs: decisions, inside the game --------------------------------------------------------------
function showPane(id) {
  document.querySelectorAll(".tab").forEach((t) => {
    const on = t.dataset.pane === id;
    t.classList.toggle("on", on);
    t.setAttribute("aria-selected", on);
  });
  document.querySelectorAll(".pane").forEach((p) => { p.hidden = p.id !== id; });
}
document.querySelectorAll(".tab").forEach((t) => t.addEventListener("click", () => showPane(t.dataset.pane)));
const activePane = () => document.querySelector(".tab.on").dataset.pane;

function resetLive() {
  showPane("pane-log");
  lastFrame = -1; lastLog = -1; shownBugs = 0; peeked = null;
  for (const id of ["bug-list", "again-list", "log", "strip", "flags", "ticks", "map", "overlay"]) $(id).innerHTML = "";
  $("again-box").hidden = true;
  for (const id of ["layers", "now-why", "sum-text", "run-name"]) $(id).textContent = "";
  $("frame").removeAttribute("src");
  $("peek").hidden = $("peek-step").hidden = true; $("confidence").hidden = true;
  $("bug-count").textContent = "0"; $("bug-empty").hidden = false;
  $("n-step").textContent = $("n-screens").textContent = "0";
  $("n-esc").textContent = "0%"; $("n-cost").textContent = "$0";
  $("now-label").textContent = "Starting"; $("now-action").textContent = "Opening the game";
  $("sum-title").textContent = "Opening the game";
  document.querySelector(".now").className = "now";
  document.querySelector(".progress-fill").style.width = "0";
  drawInside({ bridge: null });
}

// ---- live view -----------------------------------------------------------------------------------
async function tick() {
  if (opened) return;
  let s;
  try { s = await api("/api/live"); } catch { return; }
  if (!opened) render(s);
}

function render(s) {
  if (s.frame_id < lastFrame) resetLive();  // a new test was started from another window
  now = s;
  if (s.threshold) THRESHOLD = s.threshold;
  stage();
  $("stop").hidden = !s.running;
  if (!s.running) $("stop").disabled = false;
  $("again").hidden = s.running;
  $("idle").hidden = s.frame_id > 0 || !s.running;
  const game = options.profiles.find((p) => (s.profile_file ? p.file === s.profile_file : p.name === s.profile));
  $("run-name").textContent = s.profile ? `${game ? gameName(game) : s.profile}, ${STRATEGY[s.strategy] || s.strategy}${s.when ? `, ${when(s.when)}` : ""}` : "";
  const fresh = s.frame_id !== lastFrame && s.frame_id > 0;
  if (fresh) {
    const loaded = lastFrame === -1;
    lastFrame = s.frame_id;
    if (s.event.aspect) document.querySelector(".screen").style.aspectRatio = s.event.aspect;
    if (peeked == null) showLive();
    drawNow(s.event);
    drawInside(s.event);
    drawLog(s.log, s.run);
    drawBugs($("bug-list"), s.findings.slice(shownBugs), s.run, !loaded);
    shownBugs = s.findings.length;
    drawSeen(s.findings);
    $("bug-count").textContent = shownBugs;
    $("bug-empty").hidden = shownBugs > 0;
    drawFilm(s);
    drawMap(s);
  }
  if (fresh || wasRunning !== s.running) drawSummary(s);
  if (peeked != null && !s.running) $("peek").textContent = "Show last step";
  if (!s.running && (s.frame_id > 0 || s.error) && (wasRunning || fresh)) finished(s);
  if (wasRunning && !s.running && peeked == null) showLive();  // the moving picture ended: show the last step
  wasRunning = s.running;
}

const when = (t) => new Intl.DateTimeFormat(undefined, { dateStyle: "medium", timeStyle: "short" }).format(new Date(t * 1000));
const framePath = (run, step) => `/runs/${run}/frames/${String(step).padStart(4, "0")}.jpg`;
const count = (n, what) => `${n} ${what}${n === 1 ? "" : "s"}`;

function showLive() {
  peeked = null;
  $("peek").hidden = $("peek-step").hidden = true;
  if (!now || !now.frame_id) return;
  const frame = $("frame");
  if (!opened && now.running && now.stream) {
    // A Unity game sends a moving picture. Set it once: setting it again at every step would restart it.
    if (!frame.src.endsWith("/api/live/stream")) {
      frame.onerror = () => { frame.onerror = null; frame.src = `/api/live/frame.jpg?${now.frame_id}`; };
      frame.src = "/api/live/stream";
    }
  } else {
    frame.onerror = null;
    frame.src = opened ? framePath(now.run, now.event.step) : `/api/live/frame.jpg?${now.frame_id}`;
  }
  drawOverlay(now.event);
}
// Shows the picture of a past step in the phone. The test goes on; the button on the phone leads back.
function peek(step) {
  if (!now || !now.run) return;
  peeked = step;
  $("frame").src = framePath(now.run, step);
  $("overlay").innerHTML = "";
  $("peek-step").textContent = `Step ${step}`;
  $("peek").textContent = now.running ? "Back to live" : "Show last step";
  $("peek").hidden = $("peek-step").hidden = false;
  if (document.body.dataset.layout === "film") drawFilm(now);
}
$("peek").addEventListener("click", () => { showLive(); drawFilm(now); });
document.addEventListener("click", (e) => {
  const b = e.target.closest("[data-step]");
  if (b) peek(Number(b.dataset.step));
});

function drawSummary(s) {
  const ev = s.event;
  if (!s.frame_id) return;
  $("sum-title").textContent = `${count(s.findings.length, "bug")} in ${count(ev.step + 1, "step")}`;
  const spent = ev.cost > 0 ? `$${ev.cost.toFixed(4)} on models, ${Math.round(ev.escalation_rate * 100)}% of steps sent to Qwen-VL`
    : "no model cost";
  $("sum-file").hidden = s.running || !s.run;
  $("sum-file").href = `/runs/${s.run}/report.html`;
  $("sum-text").textContent = s.error || `${count(ev.screens, "screen")} found, ${spent}. ${s.running
    ? `The test stops at ${ev.max_steps} steps.` : "Test finished."}`;
}

// ---- film: the run as a strip of its own pictures, a flag where each bug was caught ------------------
function drawFilm(s) {
  if (document.body.dataset.layout !== "film" || !s.run) return;
  const max = Math.max(s.event.max_steps, 1), at = s.event.step, strip = $("strip");
  if (strip.children.length !== SLOTS) {
    strip.innerHTML = "<button disabled></button>".repeat(SLOTS);
    $("ticks").innerHTML = [0, .25, .5, .75, 1].map((f) => `<span>${Math.round(f * max)}</span>`).join("");
  }
  [...strip.children].forEach((b, i) => {
    const step = Math.floor((i * max) / SLOTS);
    if (!b.disabled || step > at) return;
    b.disabled = false;
    b.dataset.step = step;
    b.setAttribute("aria-label", `Show step ${step}`);
    b.innerHTML = `<img src="${framePath(s.run, step)}" alt="" onerror="this.remove()">`;
  });
  $("head").style.left = `${Math.min(100, (100 * (peeked ?? at)) / max)}%`;
  $("head").classList.toggle("past", peeked != null);
  drawFlags(s.findings, max);
}

// A label may not be crossed by the pole of a later flag, so of two that overlap the earlier one stands higher.
function drawFlags(bugs, max) {
  const wide = $("flags").clientWidth, placed = [];
  for (const b of bugs.slice().sort((x, y) => y.step - x.step)) {
    const text = ORACLE[b.oracle] || b.oracle, x = (b.step / max) * wide, w = text.length * 6.6 + 14;
    const lane = placed.reduce((l, p) => (p.x < x + w ? Math.max(l, p.lane + 1) : l), 0);
    placed.push({ b, x, lane, text });
  }
  $("flags").innerHTML = placed.reverse().map(({ b, lane, text }) => `
    <button class="flag ${b.severity}" data-step="${b.step}" title="${escapeHtml(b.title)}"
      style="left:${(100 * b.step) / max}%;height:${18 + Math.min(lane, 4) * 17}px">
      <span ${lane > 4 ? "hidden" : ""}>${escapeHtml(text)}</span></button>`).join("");
}

// ---- map: the screens as the agent found them, left to right by how many moves away they are ----------
function drawMap(s) {
  if (document.body.dataset.layout !== "map" || !s.map.screens.length) return;
  const { screens, edges } = s.map, depth = { [screens[0].id]: 0 }, cols = [];
  for (const id of Object.keys(depth)) walk(id);
  function walk(start) {
    for (let q = [start]; q.length;) {
      const id = q.shift();
      for (const [a, b] of edges) if (a === id && !(b in depth)) { depth[b] = depth[id] + 1; q.push(b); }
    }
  }
  for (const n of screens) {  // reached only through a restart: next to the first screen
    if (!(n.id in depth)) { depth[n.id] = 1; walk(n.id); }
    (cols[depth[n.id]] ||= []).push(n);
  }
  const W = 104, H = 172, GX = 176, GY = 196, rows = Math.max(...cols.map((c) => c.length)), pos = {};
  const w = (cols.length - 1) * GX + W, h = (rows - 1) * GY + H;
  cols.forEach((c, i) => c.forEach((n, j) => { pos[n.id] = [i * GX, (h - ((c.length - 1) * GY + H)) / 2 + j * GY]; }));
  const seen = new Set();
  let lines = "";
  for (const [a, b] of edges) {
    const key = [a, b].sort().join();
    if (seen.has(key)) continue;
    seen.add(key);
    const [p, q] = depth[a] <= depth[b] ? [pos[a], pos[b]] : [pos[b], pos[a]];
    const on = a === s.map.at || b === s.map.at ? ' class="on"' : "";
    if (q[0] - p[0] <= GX && q[0] > p[0]) {  // to the next column: side to side
      const x1 = p[0] + W, x2 = q[0], y1 = p[1] + 66, y2 = q[1] + 66, m = (x1 + x2) / 2;
      lines += `<path${on} d="M${x1} ${y1}C${m} ${y1} ${m} ${y2} ${x2} ${y2}"/>`;
    } else if (q[0] === p[0]) {  // in the same column: a bow beside the pictures
      const x = p[0] + W, y1 = p[1] + 66, y2 = q[1] + 66;
      lines += `<path${on} d="M${x} ${y1}C${x + 52} ${y1} ${x + 52} ${y2} ${x} ${y2}"/>`;
    } else {  // further than one column: an arc under the pictures
      const x1 = p[0] + W / 2, x2 = q[0] + W / 2, y1 = p[1] + H - 18, y2 = q[1] + H - 18, low = Math.max(y1, y2) + 46;
      lines += `<path${on} d="M${x1} ${y1}C${x1} ${low} ${x2} ${low} ${x2} ${y2}"/>`;
    }
  }
  const box = $("map").parentElement, z = Math.min(1.35, (box.clientWidth - 48) / w, (box.clientHeight - 90) / h);
  $("map").style.cssText = `width:${w}px;height:${h}px;transform:translate(-50%,-50%) scale(${Math.max(z, .3)})`;
  $("map").innerHTML = `<svg width="${w}" height="${h}" aria-hidden="true">${lines}</svg>` + screens.map((n) => `
    <button class="node ${n.id === s.map.at ? "at" : ""} ${n.bugs ? "bad" : ""}" data-step="${n.step}"
      style="left:${pos[n.id][0]}px;top:${pos[n.id][1]}px" title="${escapeHtml(n.name)}, ${count(n.visits, "visit")}">
      <img src="${framePath(s.run, n.step)}" alt="">${n.bugs ? `<em>${count(n.bugs, "bug")}</em>` : ""}
      <b>${escapeHtml(n.name)}</b></button>`).join("");
}
addEventListener("resize", () => { if (now && now.frame_id) { drawFilm(now); drawMap(now); } });

function drawOverlay(ev) {
  const svg = $("overlay");
  const layer = ev.action ? ev.action.layer : "";
  let html = "";
  for (const el of ev.elements || []) {
    const [x1, y1, x2, y2] = el.box;
    html += `<rect x="${x1}" y="${y1}" width="${x2 - x1}" height="${y2 - y1}" rx=".01"
      class="${el.target ? "target " + layer : ""}"><title>${escapeHtml(el.label)}</title></rect>`;
  }
  if (ev.action && ev.action.point) {
    const [x, y] = ev.action.point;
    html += `<circle class="tap" cx="${x}" cy="${y}" r=".01" stroke="var(--${layer === "slow" ? "slow" : "fast"})"></circle>`;
  }
  svg.innerHTML = html;
}

function drawNow(ev) {
  const a = ev.action;
  const box = document.querySelector(".now");
  box.className = "now " + (a ? a.layer : "system");
  $("n-step").textContent = `${ev.step} / ${ev.max_steps}`;
  $("n-screens").textContent = ev.screens;
  $("n-esc").textContent = `${Math.round(ev.escalation_rate * 100)}%`;
  $("n-cost").textContent = ev.cost > 0 ? `$${ev.cost.toFixed(4)}` : "$0";
  document.querySelector(".progress-fill").style.width = `${Math.min(100, (100 * ev.step) / ev.max_steps)}%`;
  const tally = Object.entries(ev.layers || {}).map(([k, n]) => `${LAYER[k] || k} ${n}`).join(", ");
  $("layers").textContent = tally;  // beside the tabs: "Jev 41, Qwen-VL 3"
  const checks = ev.checks || [];  // what the oracles looked at after this step: a failed one is a bug
  $("checked").hidden = !checks.length;
  $("checks").innerHTML = checks.map((c) => `<li class="${c.ok ? "ok" : "bad"}${c.rule ? " rule" : ""}">${
    c.ok ? "\u2713" : "\u2715"} ${escapeHtml(c.label)}</li>`).join("");
  if (!a) {
    $("now-label").textContent = `Step ${ev.step}`;
    $("now-action").textContent = ev.note || "Looking at the screen";
    $("now-why").textContent = "";
    $("confidence").hidden = true;
    return;
  }
  $("now-label").textContent = `Step ${ev.step}, ${ev.mode} test, decided by ${a.layer === "heuristic" ? "our code" : LAYER[a.layer]}`;
  $("now-action").textContent = plain(a.text);
  $("now-why").textContent = whyText(a);
  const p = a.layer === "fast" ? a.confidence : a.fast_confidence;
  $("confidence").hidden = p == null;
  if (p != null) {
    $("conf-fill").style.width = `${p * 100}%`;
    $("conf-fill").style.background = p >= THRESHOLD ? "var(--fast)" : "var(--slow)";
    $("conf-threshold").style.left = `${THRESHOLD * 100}%`;
    $("conf-text").textContent = p >= THRESHOLD
      ? `Jev is ${Math.round(p * 100)}% sure, above the ${Math.round(THRESHOLD * 100)}% bar, so no big model was needed.`
      : `Jev was only ${Math.round(p * 100)}% sure, below the ${Math.round(THRESHOLD * 100)}% bar, so Qwen-VL looked at the screen.`;
  }
}

// ---- inside the game (PixelMind Bridge) ---------------------------------------------------------
function tileColor(kind) {
  const k = kind.toLowerCase();
  for (const name in TILE) if (k.includes(name)) return TILE[name];
  let h = 0;
  for (const ch of k) h = (h * 31 + ch.charCodeAt(0)) % 360;
  return `hsl(${h} 55% 55%)`;
}

function drawInside(ev) {
  const b = ev.bridge;
  $("tab-inside").hidden = !b;
  if (!b) {
    if (activePane() === "pane-inside") showPane("pane-log");
    return;
  }
  const screens = b.screens.slice(0, 4).join(", ");
  $("in-where").textContent = [b.scene ? `Scene ${b.scene}` : "", screens ? `open now: ${screens}` : ""]
    .filter(Boolean).join(", ");
  drawBoard(b.board);
  const counters = ev.counters || [];
  $("counters").innerHTML = counters.slice(0, MAX_COUNTERS_SHOWN).map((c) => `
    <div class="${c.moved ? "moved" : ""}"><dt title="${escapeHtml(c.name)}">${escapeHtml(c.name.replace(/_/g, " "))}</dt>
    <dd>${Number.isInteger(c.value) ? c.value : c.value.toFixed(2)}</dd></div>`).join("");
  const rest = counters.length - MAX_COUNTERS_SHOWN;
  $("counters-more").textContent = rest > 0 ? `${rest} more that changed less recently are not shown.` : "";
  $("elements").innerHTML = b.elements.map((e) => {
    // The Bridge says "nothing (not raycastable)" when no part of the button takes a tap: not covered, just dead.
    const dead = e.covered_by && /^nothing\b/.test(e.covered_by);
    const state = dead ? "off" : e.covered_by ? "covered" : e.interactable ? "ready" : "off";
    const says = dead ? "takes no taps" : e.covered_by ? `covered by ${e.covered_by}` : e.interactable ? "ready" : "disabled";
    return `<li class="${state}"><span title="${escapeHtml(e.path)}">${escapeHtml(e.label || e.path)}</span>
      <span class="el-state">${escapeHtml(says)}</span></li>`;
  }).join("") || "<li><span>No buttons on this screen</span></li>";
}

function drawBoard(board) {
  $("board-wrap").hidden = !board;
  if (!board) return;
  const swap = (board.swap || []).map(([r, c]) => `${r},${c}`);
  let html = "";
  for (let r = 0; r < board.rows; r++) {
    for (let c = 0; c < board.cols; c++) {
      const kind = board.cells[r][c];
      let cls = "cell", style = "", text = "", what = "empty";
      if (kind == null) cls += " empty";
      else if (kind.startsWith("special:")) {
        const sp = SPECIAL[kind.slice(8)] || ["\u2605", kind.slice(8)];
        cls += " special"; text = sp[0]; what = sp[1];
      } else if (kind.startsWith("blocker:")) { cls += " blocker"; what = `blocker (${kind.slice(8)})`; }
      else { style = `background:${tileColor(kind)}`; what = kind; }
      if (swap.includes(`${r},${c}`)) cls += " swap";
      html += `<div class="${cls}" style="${style}" title="Row ${r + 1}, column ${c + 1}: ${escapeHtml(what)}">${text}</div>`;
    }
  }
  $("board").style.gridTemplateColumns = `repeat(${board.cols}, 1fr)`;
  $("board").innerHTML = html;
  const parts = [];
  if (board.moves_left >= 0) parts.push(`${board.moves_left} moves left.`);
  parts.push(board.accepts_input ? "The board accepts input." : "The board is busy, so the agent waits.");
  if (board.swap) parts.push("The outlined cells are the swap the agent chose.");
  $("board-note").textContent = parts.join(" ");
}

function whyText(a) {
  // The server says in plain words what the step is for. A model also shows how long it took and what it cost.
  const what = a.intent || a.reason || "";
  if (a.layer === "slow") return `${what} (${a.latency.toFixed(1)} s, $${a.cost.toFixed(5)})`;
  if (a.layer === "fast") return `${what} (${a.latency.toFixed(2)} s, $${a.cost.toFixed(6)})`;
  return what;
}

function drawLog(lines, run) {
  if (!lines.length) return;
  const last = lines[lines.length - 1].step;
  if (last === lastLog) return;
  lastLog = last;
  $("log").innerHTML = lines.slice().reverse().map((l) => `
    <li class="${l.layer}"><span>${l.step}</span>
    <button class="thumb" data-step="${l.step}" aria-label="Show step ${l.step}"><img src="${run ? framePath(run, l.step) : ""}" alt="" loading="lazy"></button>
    <span class="who">${LAYER[l.layer] || l.layer}${l.p != null ? " " + Math.round(l.p * 100) + "%" : ""}</span>
    <span>${escapeHtml(plain(l.text))}${l.new_screen ? '<span class="tag">new screen</span>' : ""}</span>
    <span class="why">${escapeHtml(plain(l.why || ""))}</span></li>`).join("");
}

// A bug that happens again gets no second card: its card counts how often it was seen.
function drawSeen(bugs) {
  // On top of the panel: the bugs that came up again, the latest first, with the step of the last time.
  const again = bugs.filter((b) => b.seen > 1 && b.last != null).sort((a, b) => b.last - a.last);
  $("again-box").hidden = !again.length;
  $("again-list").innerHTML = again.map((b) => `<li class="${b.severity}${now && b.last === now.event.step ? " hot" : ""}">
    <b>${ORACLE[b.oracle] || b.oracle}</b><span class="what">${escapeHtml(b.short)}</span>
    <span class="when">step ${b.last}, ${b.seen} times</span></li>`).join("");
  const cards = {};
  for (const node of document.querySelectorAll(".bug[data-key]")) (cards[node.dataset.key] ||= []).push(node);
  for (const b of bugs) {
    for (const node of cards[`${b.step}|${b.title}`] || []) {
      const text = b.seen > 1 ? `seen ${b.seen} times` : "";
      const span = node.querySelector(".seen");
      if (span.textContent !== text) {
        span.textContent = text;
        if (text) { node.classList.remove("again"); void node.offsetWidth; node.classList.add("again"); }
      }
    }
  }
}

function drawBugs(list, bugs, runId, fresh) {
  for (const b of bugs) {
    const node = $("bug-tpl").content.firstElementChild.cloneNode(true);
    node.classList.add(b.severity);
    if (fresh) node.classList.add("fresh");
    if (b.clip && runId) {  // the moment of the bug; the clip of the steps before it plays when the card is opened
      const img = node.querySelector(".clip"), clip = `/runs/${runId}/${b.clip}`;
      img.onerror = () => { img.onerror = null; img.src = clip; };
      img.src = clip.replace(/\.gif$/, ".png");
      node.querySelector("details").addEventListener("toggle", (e) => {
        img.src = e.target.open ? clip : clip.replace(/\.gif$/, ".png");
      });
    }
    else node.querySelector(".clip").remove();
    node.querySelector(".bug-sev").textContent = `${ORACLE[b.oracle] || b.oracle}, step ${b.step}${
      b.needs_review ? ", needs review" : ""}`;
    node.querySelector(".bug-title").textContent = b.short;
    node.querySelector(".bug-title").title = b.title;
    if (b.origin) {  // "We added this bug" or "The game's own bug", next to the kind of bug
      const tag = document.createElement("span");
      tag.className = `origin ${b.origin.kind}`;
      tag.textContent = b.origin.text;
      node.querySelector(".bug-sev").append(tag);
    }
    node.querySelector(".bug-why").textContent = b.why || "";
    node.dataset.key = `${b.step}|${b.title}`;
    const seen = document.createElement("span");
    seen.className = "seen";
    node.querySelector(".bug-sev").append(seen);
    node.querySelector(".bug-detail").textContent = b.detail;
    node.querySelector(".repro").innerHTML = b.repro.map((r) => `<li>${escapeHtml(r)}</li>`).join("");
    list.prepend(node);
  }
}

function finished(s) {
  document.querySelector(".now").className = "now system";
  $("confidence").hidden = true;
  if (s.error) {
    $("now-label").textContent = "The test stopped with an error";
    $("now-action").textContent = s.error;
    $("now-why").textContent = "";
    $("sum-title").textContent = "The test stopped with an error";
    $("sum-text").textContent = s.error;
    return;
  }
  document.querySelector(".now").className = "now done";
  $("now-label").textContent = "Test finished";
  $("now-action").textContent = `${count(s.findings.length, "bug")} found`;
  $("now-why").textContent = "Click a picture or a flag to see that moment. This test stays under Past tests.";
}

// ---- past tests ----------------------------------------------------------------------------------
async function loadRuns() {
  const runs = await api("/api/runs");
  $("runs").innerHTML = runs.map((r) => `
    <tr><td><a href="${runLink(r)}"><img src="${runPicture(r)}" alt="" loading="lazy">${when(r.when)}</a></td>
    <td>${escapeHtml(r.profile)}</td><td>${STRATEGY[r.strategy] || r.strategy}</td><td>${r.bugs}</td><td>${r.steps}</td>
    <td>${r.screens}</td><td>${Math.round(r.escalation_rate * 100)}%</td>
    <td>${r.cost > 0 ? `$${r.cost.toFixed(4)}` : "$0"}</td></tr>`).join("")
    || `<tr><td colspan="8">No tests yet. Start one from the test bench.</td></tr>`;
}
$("runs").addEventListener("click", (e) => {  // the whole row opens the test, not only its link
  const a = e.target.closest("tr")?.querySelector("a");
  if (a && !e.target.closest("a")) a.click();
});

// unlabeled detector regions are named "region@x,y" internally; say it in words on screen
const plain = (t) => String(t).replace(/'region@\d+,\d+'/g, "unlabeled element");

function escapeHtml(s) {
  return String(s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);
}

let saved = null;
try { saved = localStorage.getItem("pixelmind-layout"); } catch { /* private window */ }
setLayout(["film", "report", "map"].includes(saved) ? saved : "film");
showRecent();
loadOptions().then(() => { route(); setInterval(tick, 350); });
