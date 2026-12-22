"""report.html: a visual, self-explaining view of one run (open it in any browser, no server needed).

Same colours as the console (web/style.css). Top to bottom: the result, the run as a film strip with a flag where
each bug was caught, the bugs, the screens, and every step in a closed list at the end.
"""

from __future__ import annotations

import re
from html import escape
from itertools import groupby

from .types import Finding

KIND = {"crash": "Crash", "freeze": "Freeze", "soft_lock": "Soft lock", "rendering": "Rendering",
        "invariant": "Broken rule", "vlm": "Looks wrong"}
LAYER = {"fast": "Jev", "slow": "Qwen-VL", "heuristic": "Our code", "random": "Random"}
STRATEGY = {"hierarchical": "Jev, Qwen-VL when unsure", "fast_only": "Jev only", "vlm_every_step": "Qwen-VL every step",
            "heuristic": "our code, no models", "random": "random taps"}
FILM_PICTURES = 40
STEPS_SHOWN = 6  # a longer way to the bug starts closed, its last steps are the ones that matter

CSS = """
:root{--bg:#12173a;--card:#1c2352;--ink:#e9ecf6;--muted:#aab2d0;--line:rgba(255,255,255,.12);--violet:#7c5cff;
--cyan:#22d3ee;--critical:#ff5c7a;--major:#ff9f43;--minor:#aab2d0;color-scheme:dark}
*{box-sizing:border-box}html{scroll-behavior:smooth;scroll-padding-top:20px}
body{margin:0;background:radial-gradient(900px 480px at 10% -10%,rgba(124,92,255,.3),transparent 60%),var(--bg);
color:var(--ink);font:15px/1.5 "Avenir Next","Segoe UI",system-ui,sans-serif}
main{max-width:1120px;margin:0 auto;padding:30px 24px 72px}a{color:inherit}
:focus-visible{outline:2px solid var(--cyan);outline-offset:2px}
.brand{display:flex;align-items:center;gap:10px;font-weight:700}
.logo{display:grid;grid-template-columns:9px 9px;gap:2px}.logo i{height:9px;border-radius:2px;background:var(--cyan)}
.logo i:first-child{background:var(--violet)}.logo i:last-child{background:#ff5c8a}
h1{margin:26px 0 4px;font-size:2.7rem;line-height:1.1;letter-spacing:-.03em}
h2{margin:52px 0 16px;font-size:1.35rem;letter-spacing:-.01em}.lead{margin:0;color:var(--muted);max-width:75ch}
.facts{display:flex;flex-wrap:wrap;gap:14px 44px;margin:24px 0 0;padding:16px 0;border:solid var(--line);border-width:1px 0}
.facts dt{color:var(--muted);font-size:.84rem}.facts dd{margin:0;font-size:1.4rem;font-weight:700}
.film{position:relative;margin-top:26px}.flags{position:relative}
.flag{position:absolute;bottom:0;width:2px;background:var(--sev)}
.flag span{position:absolute;left:0;top:0;padding:0 6px;font-size:.71rem;font-weight:700;line-height:16px;white-space:nowrap;
color:#1a0d14;background:var(--sev);border-radius:0 4px 4px 0}
.strip{display:flex;gap:1px;height:92px;border-radius:8px;overflow:hidden}
.strip img{flex:1;min-width:0;width:0;height:100%;object-fit:cover}
.ticks{display:flex;justify-content:space-between;margin-top:5px;color:var(--muted);font-size:.78rem}
.critical{--sev:var(--critical)}.major{--sev:var(--major)}.minor{--sev:var(--minor)}
.bug{display:grid;grid-template-columns:190px minmax(0,1fr);gap:26px;padding:22px;margin-bottom:14px;background:var(--card);
border:1px solid var(--line);border-radius:14px}.bug:target{border-color:var(--violet)}
.shot img{display:block;width:100%;border-radius:10px}
.shot button{width:100%;margin-top:8px;padding:8px;border:1px solid var(--line);border-radius:8px;background:none;
color:var(--ink);font:600 .84rem/1.2 inherit;font-family:inherit;cursor:pointer}.shot button:hover{border-color:var(--violet)}
.kind{margin:0;color:var(--sev);font-weight:700;font-size:.9rem}.kind span{color:var(--muted);font-weight:400;margin-left:8px}
h3{margin:3px 0 8px;font-size:1.3rem;line-height:1.25;letter-spacing:-.01em;overflow-wrap:anywhere}
.what{margin:0;color:var(--muted);overflow-wrap:anywhere}.how{margin:18px 0 6px;font-weight:600}
ol{margin:0;padding-left:22px}li{padding:1px 0}li::marker{color:var(--muted)}
summary{cursor:pointer;color:var(--cyan);width:fit-content}details{margin-top:12px}details>ol{margin-top:8px}
pre{margin:8px 0 0;padding:12px;border-radius:8px;background:#0d1130;font:12.5px/1.5 ui-monospace,Menlo,Consolas,monospace;
white-space:pre-wrap;overflow-wrap:anywhere}
.screens{display:grid;grid-template-columns:repeat(auto-fill,minmax(104px,1fr));gap:18px 14px}
.screens figure{margin:0}.screens img{display:block;width:100%;border-radius:8px}
.screens figcaption{margin-top:6px;font-size:.84rem;line-height:1.3;overflow-wrap:anywhere}
.screens span{display:block;color:var(--muted)}
table{width:100%;border-collapse:collapse;margin-top:12px;font-size:.88rem}
th{text-align:left;color:var(--muted);font-weight:500}th,td{padding:6px 14px 6px 0;border-bottom:1px solid var(--line)}
td{overflow-wrap:anywhere}td img{display:block;width:26px;height:36px;object-fit:cover;border-radius:4px}
td:last-child{color:var(--muted)}tr.hit td:first-child{color:var(--critical);font-weight:700}
@media(max-width:680px){h1{font-size:2.1rem}.bug{grid-template-columns:minmax(0,1fr);padding:16px}.shot{max-width:190px}
.strip{height:64px}th:last-child,td:last-child{display:none}}
"""

JS = """
document.querySelectorAll('.shot button').forEach(b=>b.addEventListener('click',()=>{
const i=b.previousElementSibling,on=i.dataset.on!=='1';i.dataset.on=on?'1':'';i.src=on?i.dataset.clip:i.dataset.still;
b.textContent=on?'Show the moment':'Play the steps before'}));
"""


def _count(n: int, what: str) -> str:
    return f"{n} {what}{'' if n == 1 else 's'}"


def _duration(seconds: float) -> str:
    m, s = divmod(round(seconds), 60)
    return f"{m} min {s} s" if m else f"{s} s"


def short_title(title: str) -> str:
    """The title without the compiler's decoration: 'PixelMindBugs+<>c.<HookSettings>b__18_0' is 'PixelMindBugs.
    HookSettings', and the namespace, file and line stay in the technical details."""
    m = re.match(r"Unhandled exception: (\S+) in (.+?)(?: \([^()]*:\d+\))?$", title)
    if m:
        where = re.sub(r"\+?<>c(?:__DisplayClass\w*)?", "", m[2])
        where = re.sub(r"<(\w+)>\w*", r"\1", where)
        return f"{m[1]} in {'.'.join([p for p in where.split('.') if p][-2:])}"
    title = title.removeprefix("Invariant violated: ")
    return title[:1].upper() + title[1:]


def _what(f: Finding) -> str:
    """One line on what went wrong. Counter dumps and stack frames go to the technical details."""
    if f.oracle == "crash":
        return "The game threw an exception that nothing in it handles."
    if f.oracle == "invariant":
        return "This rule of the game did not hold after the last step."
    return f.detail


def _steps(steps: list[str]) -> str:
    items = []
    for text, same in groupby(steps):
        n = len(list(same))
        items.append(f"<li>{escape(text)}{f' ({n} times)' if n > 1 else ''}</li>")
    if len(items) <= STEPS_SHOWN:
        return f"<p class='how'>Steps to reproduce</p><ol>{''.join(items)}</ol>"
    first = len(items) - STEPS_SHOWN + 1
    return (f"<p class='how'>Last steps before the bug</p><ol start='{first + 1}'>{''.join(items[first:])}</ol>"
            f"<details><summary>All {len(items)} steps to reproduce</summary><ol>{''.join(items)}</ol></details>")


def _bug(i: int, f: Finding) -> str:
    shot = "<div></div>"
    if f.video:
        clip, still = escape(f.video), escape(re.sub(r"\.gif$", ".png", f.video))
        shot = (f"<div class='shot'><img src='{still}' data-still='{still}' data-clip='{clip}' "
                f"alt='The screen when the bug was caught'><button type='button'>Play the steps before</button></div>")
    seen = f", seen {f.occurrences} times" if f.occurrences > 1 else ""
    review = ". Proposed by the vision model, a person has to check it" if f.needs_review else ""
    tech = "\n".join([f.title, "", f.detail, *([""] + f.log_excerpt[:8] if f.log_excerpt else [])])
    return (f"<article class='bug {escape(f.severity)}' id='bug-{i}'>{shot}<div>"
            f"<p class='kind'>{escape(KIND.get(f.oracle, f.oracle))}<span>{escape(f.severity)}, step {f.step}{seen}{review}"
            f"</span></p><h3>{escape(short_title(f.title))}</h3><p class='what'>{escape(_what(f))}</p>"
            f"{_steps(f.repro_steps)}<details><summary>Technical details</summary><pre>{escape(tech)}</pre></details>"
            f"</div></article>")


def _film(findings: list[Finding], rows: list[dict]) -> str:
    if not rows:
        return ""
    last = max(rows[-1]["step"], 1)
    n = min(FILM_PICTURES, len(rows))
    strip = "".join(f"<img src='{escape(rows[i * len(rows) // n]['thumb'])}' alt=''>" for i in range(n))
    # As in the console: of two labels that overlap the earlier one stands higher, so no pole crosses a label.
    placed: list[tuple[float, int]] = []
    flags = []
    for i, f in sorted(enumerate(findings, 1), key=lambda x: -x[1].step):
        x, text = 1072 * f.step / last, KIND.get(f.oracle, f.oracle)
        lane = max((ln + 1 for px, ln in placed if px < x + 6.8 * len(text) + 14), default=0)
        placed.append((x, lane))
        flags.append(f"<a class='flag {escape(f.severity)}' href='#bug-{i}' title='{escape(short_title(f.title))}' "
                     f"style='left:{100 * f.step / last:.2f}%;height:{18 + 17 * lane}px'><span>{escape(text)}</span></a>")
    high = 18 + 17 * max((ln for _, ln in placed), default=0)
    ticks = "".join(f"<span>{round(last * k / 4)}</span>" for k in range(5))
    return (f"<div class='film'><div class='flags' style='height:{high}px'>{''.join(reversed(flags))}</div>"
            f"<div class='strip'>{strip}</div><div class='ticks'>{ticks}</div></div>")


def render_html(summary: dict, findings: list[Finding], rows: list[dict], screens: dict[str, dict]) -> str:
    cost, n = summary["cost_usd"]["total"], len(findings)
    title = f"{_count(n, 'bug')} found" if n else "No bugs found"
    ended = "" if summary["stop_reason"] == "all modes finished" else f" It ended early: {summary['stop_reason']}."
    facts = [("Steps", str(summary["steps"])), ("Time", _duration(summary["duration_s"])),
             ("Screens found", str(summary["screens"])), ("Sent to Qwen-VL", f"{summary['escalation_rate']:.0%}"),
             ("Model cost", f"${cost:.4f}" if cost else "$0")]
    hits = {f.step for f in findings}
    visits: dict[str, int] = {}
    for r in rows:
        visits[r.get("screen", "")] = visits.get(r.get("screen", ""), 0) + 1
    out = [
        (f"<!doctype html><html lang='en'><head><meta charset='utf-8'><title>{escape(title)}: "
         f"{escape(summary['profile'])}</title><meta name='viewport' content='width=device-width,initial-scale=1'>"
         f"<style>{CSS}</style></head><body><main>"),
        "<div class='brand'><span class='logo' aria-hidden='true'><i></i><i></i><i></i><i></i></span>PixelMind</div>",
        (f"<h1>{escape(title)}</h1><p class='lead'>Test of {escape(summary['profile'])}. Who decided: "
         f"{escape(STRATEGY.get(summary['strategy'], summary['strategy']))}.{escape(ended)}</p>"),
        "<dl class='facts'>", *(f"<div><dt>{escape(k)}</dt><dd>{escape(v)}</dd></div>" for k, v in facts), "</dl>",
        _film(findings, rows),
    ]
    if findings:
        out += ["<h2>Bugs</h2>", *(_bug(i, f) for i, f in enumerate(findings, 1))]
    out.append("<h2>Screens the agent found</h2><div class='screens'>")
    for sig, sc in screens.items():
        out.append(f"<figure><img src='{escape(sc['thumb'])}' alt='' loading='lazy'><figcaption>"
                   f"{escape(sc.get('name') or '')} <span>Found at step {sc['step']}</span><span>{_count(visits.get(sig, 0), 'step')} here</span></figcaption></figure>")
    out.append("</div><h2>Every step</h2><details><summary>Show all "
               f"{_count(len(rows), 'step')}</summary><table><thead><tr><th>Step</th><th></th><th>Decided by</th>"
               "<th>Action</th><th>Why</th></tr></thead><tbody>")
    for r in rows:
        who = LAYER.get(r.get("layer", ""), "System")
        if r.get("layer") == "fast" and "confidence" in r:
            who += f" {r['confidence']:.0%}"
        out.append(f"<tr{' class=hit' if r['step'] in hits else ''}><td>{r['step']}</td>"
                   f"<td><img src='{escape(r['thumb'])}' alt='' loading='lazy'></td><td>{escape(who)}</td>"
                   f"<td>{escape(r.get('action') or r.get('note', ''))}</td><td>{escape(r.get('reason') or '')}</td></tr>")
    out.append(f"</tbody></table></details></main><script>{JS}</script></body></html>")
    return "\n".join(out)
