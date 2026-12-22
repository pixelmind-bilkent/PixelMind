"""report.html: readable titles, nothing from the game breaks the page, long ways to a bug start closed."""

from pixelmind.report_html import render_html, short_title
from pixelmind.types import Finding

SUMMARY = {"profile": "game", "modes": ["smoke"], "strategy": "heuristic", "stop_reason": "all modes finished",
           "seed": 0, "steps": 20, "screens": 1, "escalation_rate": 0.0, "duration_s": 280.0,
           "cost_usd": {"fast": 0.0, "slow": 0.0, "total": 0.0}}


def _rows(n):
    return [{"step": i, "screen": "a", "texts": [], "layer": "heuristic", "action": "Wait", "reason": "",
             "thumb": f"frames/{i:04d}.jpg"} for i in range(n)]


def test_short_title_drops_the_compiler_names():
    assert short_title("Unhandled exception: NullReferenceException in PixelMindBugs+<>c.<HookSettings>b__18_0 "
                       "(PixelMindBugs.cs:102)") == "NullReferenceException in PixelMindBugs.HookSettings"
    assert short_title("Unhandled exception: KeyNotFoundException in _Scripts.UI.Panels.CoinResourceBar.DoOnClick "
                       "(CoinResourceBar.cs:46)") == "KeyNotFoundException in CoinResourceBar.DoOnClick"
    assert short_title("Invariant violated: a swap uses one move") == "A swap uses one move"
    assert short_title("Soft lock") == "Soft lock"


def test_report_shows_each_bug_and_keeps_the_raw_text_in_the_details():
    f = Finding("crash", "critical", "Unhandled exception: Err in A.B<T> (A.cs:1)", "<script>alert(1)</script>", 7, "sig")
    f.repro_steps = ["Launch the app"] + [f"Tap {i}" for i in range(9)] + ["Wait"] * 3
    f.video = "findings/01-crash.gif"
    html = render_html(SUMMARY, [f], _rows(20), {"a": {"thumb": "frames/0000.jpg", "texts": [], "step": 0}})
    assert "1 bug found" in html and "4 min 40 s" in html
    assert "<script>alert" not in html and "&lt;script&gt;alert" in html
    assert "href='#bug-1'" in html and "id='bug-1'" in html  # the flag on the film leads to the bug
    assert "findings/01-crash.png" in html and "data-clip='findings/01-crash.gif'" in html
    assert "All 11 steps to reproduce" in html and "Wait (3 times)" in html


def test_report_of_a_run_without_bugs_or_steps():
    html = render_html(SUMMARY | {"stop_reason": "time budget reached"}, [], [], {})
    assert "No bugs found" in html and "It ended early: time budget reached." in html
