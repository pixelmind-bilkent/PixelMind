// PixelMind console: polls /api/live and draws the current moment.
const $ = (id) => document.getElementById(id);
const LAYER = { fast: "Jev", slow: "Qwen-VL", heuristic: "Solver", random: "Random", system: "System" };
const THRESHOLD = 0.3;
let firstTick = true, lastFrame = -1, lastLog = -1, shownBugs = 0, wasRunning = false, options = null;

async function api(path, opts) {
  const r = await fetch(path, opts);
  if (!r.ok) throw new Error((await r.json().catch(() => ({}))).detail || r.statusText);
  return r.json();
}

// ---- setup ---------------------------------------------------------------------------------------
async function loadOptions() {
  options = await api("/api/options");
  const sel = $("profile");
  sel.innerHTML = "";
  for (const p of options.profiles) {
    const o = new Option(`${p.target} (${p.name})`, p.file);
    o.dataset.strategy = p.strategy;
    sel.add(o);
  }
  const demo = options.profiles.find((p) => p.file === "demo.yaml");
  if (demo) sel.value = demo.file;
  const hint = options.devices.length
    ? `Android connected: ${options.devices.map((d) => d.model || d.serial).join(", ")}`
    : "No Android device connected. The built-in sample game runs without one.";
  $("device-hint").textContent = hint + (options.has_key ? "" : " No OpenRouter key: models are off.");
  if (!options.has_key) $("strategy").value = "heuristic";
}

$("start-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  $("start").disabled = true;
  try {
    await api("/api/runs", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ profile: $("profile").value, strategy: $("strategy").value }),
    });
    resetLive();
  } catch (err) {
    alert(err.message);
    $("start").disabled = false;
  }
});
$("stop").addEventListener("click", () => api("/api/stop", { method: "POST" }));

document.querySelectorAll(".view").forEach((b) => b.addEventListener("click", () => {
  document.querySelectorAll(".view").forEach((x) => x.classList.toggle("on", x === b));
  $("live").hidden = b.dataset.view !== "live";
  $("history").hidden = b.dataset.view !== "history";
  if (b.dataset.view === "history") loadRuns();
}));

function resetLive() {
  lastFrame = -1; lastLog = -1; shownBugs = 0;
  $("bug-list").innerHTML = ""; $("log").innerHTML = ""; $("bug-count").textContent = "0";
  $("bug-empty").hidden = false;
}

// ---- live view -----------------------------------------------------------------------------------
async function tick() {
  let s;
  try { s = await api("/api/live"); } catch { return; }
  $("start").disabled = s.running;
  if (s.running && s.strategy && document.activeElement !== $("strategy")) $("strategy").value = s.strategy;
  if (s.running && s.profile_file && document.activeElement !== $("profile")) $("profile").value = s.profile_file;
  $("stop").hidden = !s.running;
  $("idle").hidden = s.frame_id > 0;
  if (s.frame_id !== lastFrame && s.frame_id > 0) {
    lastFrame = s.frame_id;
    $("frame").src = `/api/live/frame.jpg?${s.frame_id}`;
    if (s.event.aspect) document.querySelector(".screen").style.aspectRatio = s.event.aspect;
    drawOverlay(s.event);
    drawNow(s.event);
  }
  drawLog(s.log);
  drawBugs($("bug-list"), s.findings.slice(shownBugs), s.run, lastFrame !== -1 && shownBugs > 0 || wasRunning);
  shownBugs = s.findings.length;
  $("bug-count").textContent = s.findings.length;
  $("bug-empty").hidden = s.findings.length > 0;
  if (!s.running && s.frame_id > 0 && (wasRunning || firstTick)) finished(s);
  wasRunning = s.running;
  firstTick = false;
}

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
  $("n-cost").textContent = `$${ev.cost.toFixed(4)}`;
  $("progress-fill").style.width = `${Math.min(100, (100 * ev.step) / ev.max_steps)}%`;
  if (!a) {
    $("now-label").textContent = `Step ${ev.step}`;
    $("now-action").textContent = ev.note || "Looking at the screen";
    $("now-why").textContent = "";
    $("confidence").hidden = true;
    return;
  }
  $("now-label").textContent = `Step ${ev.step}, ${ev.mode} test, decided by ${LAYER[a.layer]}`;
  $("now-action").textContent = plain(a.text);
  $("now-why").textContent = whyText(a);
  const p = a.layer === "fast" ? a.confidence : a.fast_confidence;
  $("confidence").hidden = p == null;
  if (p != null) {
    $("conf-fill").style.width = `${p * 100}%`;
    $("conf-fill").style.background = p >= THRESHOLD ? "var(--fast)" : "var(--slow)";
    $("conf-threshold").style.left = `${THRESHOLD * 100}%`;
    $("conf-text").textContent = p >= THRESHOLD
      ? `Jev is ${Math.round(p * 100)}% sure, above the ${THRESHOLD * 100}% bar, so no big model was needed.`
      : `Jev was only ${Math.round(p * 100)}% sure, below the ${THRESHOLD * 100}% bar, so Qwen-VL looked at the screen.`;
  }
}

function whyText(a) {
  if (a.layer === "slow") {
    const reason = a.reason.replace(/^escalated \([^)]*\):\s*/, "");
    return `Qwen-VL: "${reason}" (${a.latency.toFixed(1)} s, $${a.cost.toFixed(5)})`;
  }
  if (a.layer === "fast") return `${a.latency.toFixed(2)} s, $${a.cost.toFixed(6)}`;
  if (a.layer === "heuristic") return a.reason || "Least-tried action on this screen.";
  return "";
}

function drawLog(lines) {
  if (!lines.length) return;
  const last = lines[lines.length - 1].step;
  if (last === lastLog) return;
  lastLog = last;
  $("log").innerHTML = lines.slice().reverse().map((l) => `
    <li class="${l.layer}"><span>${l.step}</span>
    <span class="who">${LAYER[l.layer] || l.layer}${l.p != null ? " " + Math.round(l.p * 100) + "%" : ""}</span>
    <span>${escapeHtml(plain(l.text))}${l.new_screen ? '<span class="tag">new screen</span>' : ""}</span></li>`).join("");
}

function drawBugs(list, bugs, runId, fresh) {
  for (const b of bugs) {
    const node = $("bug-tpl").content.firstElementChild.cloneNode(true);
    node.classList.add(b.severity);
    if (fresh) node.classList.add("fresh");
    if (b.clip && runId) node.querySelector(".clip").src = `/runs/${runId}/${b.clip}`;
    else node.querySelector(".clip").remove();
    node.querySelector(".bug-title").textContent = b.title + (b.needs_review ? " (needs review)" : "");
    node.querySelector(".bug-detail").textContent = `Step ${b.step}. ${b.detail}`;
    node.querySelector(".repro").innerHTML = b.repro.map((r) => `<li>${escapeHtml(r)}</li>`).join("");
    list.prepend(node);
  }
}

function finished(s) {
  if (s.error) {
    $("now-label").textContent = "The test stopped with an error";
    $("now-action").textContent = s.error;
    document.querySelector(".now").className = "now system";
    return;
  }
  $("now-label").textContent = "Test finished";
  $("now-action").textContent = `${s.findings.length} bugs found`;
  $("now-why").textContent = "The full record is under Past tests.";
  $("confidence").hidden = true;
}

// ---- history -------------------------------------------------------------------------------------
async function loadRuns() {
  const runs = await api("/api/runs");
  const fmt = new Intl.DateTimeFormat(undefined, { dateStyle: "short", timeStyle: "short" });
  const names = { hierarchical: "Jev + Qwen-VL", fast_only: "Jev only", vlm_every_step: "Qwen-VL every step",
    heuristic: "Rule-based", random: "Random taps" };
  $("runs").innerHTML = runs.map((r) => `
    <tr data-id="${r.id}"><td>${fmt.format(new Date(r.when * 1000))}</td><td>${escapeHtml(r.profile)}</td>
    <td>${names[r.strategy] || r.strategy}</td><td>${r.bugs}</td><td>${r.steps}</td><td>${r.screens}</td>
    <td>${Math.round(r.escalation_rate * 100)}%</td><td>$${r.cost.toFixed(4)}</td></tr>`).join("")
    || `<tr><td colspan="8">No tests yet. Start one from the test bench.</td></tr>`;
  document.querySelectorAll("#runs tr[data-id]").forEach((tr) => tr.addEventListener("click", () => openRun(tr)));
}

async function openRun(tr) {
  document.querySelectorAll("#runs tr").forEach((x) => x.classList.toggle("on", x === tr));
  const d = await api(`/api/runs/${tr.dataset.id}`);
  $("run-detail").hidden = false;
  $("run-title").textContent = `${d.findings.length} bugs in ${d.summary.profile}, ${d.summary.steps} steps`;
  $("run-bugs").innerHTML = "";
  drawBugs($("run-bugs"), d.findings.slice().reverse(), tr.dataset.id, false);
}

// unlabeled detector regions are named "region@x,y" internally; say it in words on screen
const plain = (t) => String(t).replace(/'region@\d+,\d+'/g, "unlabeled element");

function escapeHtml(s) {
  return String(s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);
}

loadOptions().then(() => { tick(); setInterval(tick, 350); });
