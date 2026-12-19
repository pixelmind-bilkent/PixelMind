"""report.html: a visual, self-explaining view of one run (open it in any browser, no server needed)."""

from __future__ import annotations

from html import escape

from .types import Finding

CSS = """
:root{--fg:#1f2328;--muted:#59636e;--line:#d0d7de;--card:#f6f8fa;--bg:#fff;--red:#cf222e;--amber:#9a6700;
--blue:#0969da;--green:#1a7f37;--violet:#8250df}
@media (prefers-color-scheme:dark){:root{--fg:#e6edf3;--muted:#9198a1;--line:#30363d;--card:#161b22;--bg:#0d1117;
--red:#ff7b72;--amber:#d29922;--blue:#58a6ff;--green:#3fb950;--violet:#bc8cff}}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--fg);
font:15px/1.5 -apple-system,"Segoe UI",Roboto,Arial,sans-serif}
main{max-width:1120px;margin:0 auto;padding:32px 20px 64px}
h1{margin:0;font-size:1.7rem}h2{font-size:1.15rem;margin:36px 0 12px;padding-bottom:6px;border-bottom:1px solid var(--line)}
.muted{color:var(--muted)}.verdict{display:inline-block;padding:2px 10px;border-radius:6px;font-weight:700;color:#fff}
.FAIL{background:var(--red)}.PASS{background:var(--green)}
.stats{display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:10px;margin-top:18px}
.stat{background:var(--card);border:1px solid var(--line);border-radius:8px;padding:10px 14px}
.stat b{display:block;font-size:1.4rem}.stat span{color:var(--muted);font-size:.85rem}
.finding{display:grid;grid-template-columns:200px 1fr;gap:18px;background:var(--card);border:1px solid var(--line);
border-radius:8px;padding:14px;margin-bottom:12px}
.finding img{width:200px;border-radius:6px;border:1px solid var(--line)}
.sev{font-size:.75rem;font-weight:700;text-transform:uppercase;padding:1px 7px;border-radius:4px;color:#fff}
.critical{background:var(--red)}.major{background:var(--amber)}.minor{background:var(--muted)}
ol{margin:6px 0;padding-left:20px}pre{background:var(--bg);border:1px solid var(--line);border-radius:6px;padding:8px;
overflow-x:auto;font-size:.8rem;margin:6px 0 0}
.screens{display:flex;flex-wrap:wrap;gap:10px}.screen{width:120px;font-size:.75rem;color:var(--muted)}
.screen img{width:120px;border-radius:6px;border:1px solid var(--line)}
.timeline{display:flex;gap:8px;overflow-x:auto;padding-bottom:10px}
.step{flex:0 0 96px;font-size:.7rem;color:var(--muted)}.step img{width:96px;border-radius:5px;border:2px solid var(--line)}
.step.new img{border-color:var(--green)}.step.bug img{border-color:var(--red)}
.layer{display:inline-block;width:8px;height:8px;border-radius:50%;margin-right:4px}
.fast{background:var(--blue)}.slow{background:var(--violet)}.heuristic{background:var(--muted)}
.random{background:var(--amber)}.none{background:transparent;border:1px solid var(--muted)}
.legend span{margin-right:14px}
"""


def _stat(value: str, label: str) -> str:
    return f'<div class="stat"><b>{escape(value)}</b><span>{escape(label)}</span></div>'


def render_html(summary: dict, findings: list[Finding], rows: list[dict], screens: dict[str, dict]) -> str:
    verdict = "FAIL" if any(not f.needs_review for f in findings) else "PASS"
    cost = summary["cost_usd"]
    bug_steps = {f.step for f in findings}
    out = [
        (f"<!doctype html><html lang='en'><head><meta charset='utf-8'><title>PixelMind run: "
        f"{escape(summary['profile'])}</title><meta name='viewport' content='width=device-width,initial-scale=1'>"
        f"<style>{CSS}</style></head><body><main>"),
        (f"<p class='muted'>PixelMind · autonomous game QA run</p><h1>{escape(summary['profile'])} "
        f"<span class='verdict {verdict}'>{verdict}</span></h1>"),
        (f"<p class='muted'>Modes: {escape(', '.join(summary['modes']))} · strategy: {escape(summary['strategy'])}"
        f" · stop reason: {escape(summary['stop_reason'])} · seed {summary['seed']}</p>"),
        "<div class='stats'>",
        _stat(str(len(findings)), "bugs found"),
        _stat(str(summary["steps"]), "actions taken"),
        _stat(str(summary["screens"]), "screens discovered"),
        _stat(f"{summary['escalation_rate']:.0%}", "steps escalated to VLM"),
        _stat(f"${cost['total']:.4f}", f"model cost (fast ${cost['fast']:.4f} · slow ${cost['slow']:.4f})"),
        _stat(f"{summary['duration_s']:.0f}s", "duration"),
        "</div>",
        "<h2>Findings</h2>",
    ]
    if not findings:
        out.append("<p class='muted'>No bugs found.</p>")
    for i, f in enumerate(findings, 1):
        review = " <span class='muted'>(proposed by the VLM, needs human review)</span>" if f.needs_review else ""
        clip = f"<img src='{escape(f.video)}' alt='clip of the steps before the bug'>" if f.video else "<div></div>"
        steps = "".join(f"<li>{escape(s)}</li>" for s in f.repro_steps)
        logs = f"<pre>{escape(chr(10).join(f.log_excerpt[:8]))}</pre>" if f.log_excerpt else ""
        out.append(
            f"<div class='finding'>{clip}<div><span class='sev {f.severity}'>{f.severity}</span> "
            f"<b>{i}. {escape(f.title)}</b>{review}<p>{escape(f.detail)}</p>"
            f"<p class='muted'>Oracle <code>{escape(f.oracle)}</code> · step {f.step} · seen {f.occurrences}×</p>"
            f"<b>Steps to reproduce</b><ol>{steps}</ol>{logs}</div></div>"
        )
    out.append(f"<h2>Screens discovered ({len(screens)})</h2><div class='screens'>")
    for sig, sc in screens.items():
        label = escape(" · ".join(sc["texts"][:3]) or sig)
        out.append(f"<div class='screen'><img src='{escape(sc['thumb'])}' alt=''><br>{label}</div>")
    out.append("</div>")
    out.append(
        "<h2>Step timeline</h2><p class='legend muted'><span><i class='layer fast'></i>fast layer (Jev)</span>"
        "<span><i class='layer slow'></i>slow layer (VLM)</span><span><i class='layer heuristic'></i>heuristic</span>"
        "<span>green frame = new screen</span><span>red frame = bug found</span></p><div class='timeline'>"
    )
    for r in rows:
        cls = "step" + (" new" if r.get("new_screen") else "") + (" bug" if r["step"] in bug_steps else "")
        layer = r.get("layer", "none")
        what = r.get("action") or r.get("note", "")
        conf = f" · p={r['confidence']:.2f}" if "confidence" in r and layer == "fast" else ""
        out.append(f"<div class='{cls}'><img src='{escape(r['thumb'])}' alt=''><br><i class='layer {layer}'></i>"
                   f"#{r['step']}{conf}<br>{escape(what)}</div>")
    out.append("</div></main></body></html>")
    return "\n".join(out)
