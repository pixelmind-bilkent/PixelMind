from collections import deque

import cv2
import numpy as np
import pytest

from pixelmind.config import Invariant, OracleConfig, Profile
from pixelmind.decision import Decider, DecisionContext, HierarchicalDecider
from pixelmind.decision.base import ApiError
from pixelmind.decision.heuristic import HeuristicDecider
from pixelmind.decision.jev import JevDecider
from pixelmind.decision.vlm import parse_reply
from pixelmind.explore import MODES, ScreenGraph, candidate_actions
from pixelmind.oracles import (
    CrashOracle,
    FreezeOracle,
    InvariantOracle,
    Observation,
    RenderingOracle,
    SoftLockOracle,
)
from pixelmind.perception import frame_change, parse_counters, screen_signature
from pixelmind.types import Action, Decision, Element, ScreenState


def make_state(texts=("PLAY", "SHOP"), counters=None, sig="s1", change=0.5, step=0):
    els = [Element(f"e{i}", "text", t, (100, 100 + 100 * i, 300, 160 + 100 * i)) for i, t in enumerate(texts)]
    return ScreenState(step, 720, 1280, els, list(texts), counters or {}, sig, change)


def make_obs(state, frame=None, action=None, prev=None, logs=(), running=True, now=0.0, graph=None, recent=None):
    frame = frame if frame is not None else np.full((1280, 720, 3), 60, np.uint8)
    return Observation(state.step, state, frame, action, prev, list(logs), running, now, graph or ScreenGraph(),
                       recent or deque(maxlen=50))


# ---- perception ----------------------------------------------------------------------------------------
def test_parse_counters():
    assert parse_counters(["Coins: 120", "Gems 3", "Lives x2", "PLAY", "1,250 Score"]) == {
        "coins": 120.0, "gems": 3.0, "lives": 2.0}


def test_signature_ignores_numbers_and_order():
    img = np.zeros((10, 10, 3), np.uint8)
    assert screen_signature(["Shop", "Coins: 100"], img) == screen_signature(["Coins: 70", "Shop"], img)
    assert screen_signature(["Shop"], img) != screen_signature(["Settings"], img)


def test_frame_change():
    a = np.zeros((400, 400, 3), np.uint8)
    b = a.copy()
    assert frame_change(a, b) == 0.0
    b[:200] = 255
    assert frame_change(a, b) == pytest.approx(0.5, abs=0.02)
    assert frame_change(None, b) == 1.0


# ---- exploration ---------------------------------------------------------------------------------------
def test_graph_and_candidates():
    g = ScreenGraph()
    s = make_state()
    assert g.visit(s) and s.is_new
    cands = candidate_actions(s, MODES["exploratory"])
    assert set(cands) == {"e0", "e1", "back", "wait"}
    g.record("s1", cands["e0"], "s2")
    assert g.times_tried("s1", cands["e0"]) == 1
    assert "e0_x5" in candidate_actions(s, MODES["boundary"])


def test_heuristic_prefers_untried():
    g = ScreenGraph()
    s = make_state()
    cands = candidate_actions(s, MODES["exploratory"])
    g.record("s1", cands["e0"], "s2")
    d = HeuristicDecider().decide(s, cands, DecisionContext(MODES["exploratory"], [], g))
    assert d.action.label == "SHOP"


# ---- oracles -------------------------------------------------------------------------------------------
def test_crash_oracle_logs_and_process():
    o = CrashOracle()
    assert o.observe(make_obs(make_state())) == []
    f = o.observe(make_obs(make_state(), logs=["E/AndroidRuntime: FATAL EXCEPTION: main"]))
    assert f[0].title == "App crashed"
    assert o.observe(make_obs(make_state(), running=False))[0].severity == "critical"
    assert "ANR" in o.observe(make_obs(make_state(), logs=["E/ActivityManager: ANR in com.x"]))[0].title


def test_crash_finding_names_the_exception_and_where_it_was_thrown():
    """T1.5: the Bridge sends "CRASH: unhandled exception: <message> | <first stack frame>"."""
    o = CrashOracle()
    coin = ("CRASH: unhandled exception: NullReferenceException: Object reference not set to an instance of an "
            "object | Game.UI.CoinBar.DoOnClick () (at Assets/Scripts/UI/CoinBar.cs:42)")
    shop = "CRASH: unhandled exception: ArgumentException: bundle 3 | Shop.BuyBundle (System.Int32 id)"
    found = o.observe(make_obs(make_state(sig="home"), logs=["ERROR: something else", coin, coin, shop]))
    assert [f.title for f in found] == [
        "Unhandled exception: NullReferenceException in Game.UI.CoinBar.DoOnClick (CoinBar.cs:42)",
        "Unhandled exception: ArgumentException in Shop.BuyBundle",
    ]
    assert found[0].severity == "critical" and found[0].log_excerpt == [coin]
    assert "Object reference not set" in found[0].detail and "CoinBar.cs:42" in found[0].detail
    # the same exception on another screen is the same finding: the report counts it, it does not list it twice
    again = o.observe(make_obs(make_state(sig="shop"), logs=[coin]))
    assert again[0].key == found[0].key and again[0].signature == "home"
    # a line without a stack frame and a process that died still work
    bare = o.observe(make_obs(make_state(), logs=["CRASH: unhandled exception: NullReferenceException"]))
    assert bare[0].title == "Unhandled exception: NullReferenceException"
    assert [f.title for f in o.observe(make_obs(make_state(), running=False))] == ["App crashed"]


def test_freeze_needs_dead_inputs_and_time():
    o = FreezeOracle(OracleConfig(freeze_seconds=5, freeze_min_inputs=3))
    tap = Action("tap", target="e0", x=1, y=1, label="PLAY")
    static = make_state(change=0.0)
    assert o.observe(make_obs(static, now=0)) == []  # static screen, no inputs: player may be thinking
    g = ScreenGraph()
    labels = [Action("tap", target=f"e{t}", x=t * 50, y=1, label=f"label{t}") for t in range(1, 12)]
    out = []
    for t, a in enumerate(labels, 1):  # taps on decorative labels never changed anything: not a freeze
        out += o.observe(make_obs(make_state(change=0.0), action=a, now=t, graph=g))
    assert out == []
    g.record("s1", tap, "s2", changed=True)  # PLAY is known to work on this screen...
    for t in range(12, 16):  # ...and now it does nothing
        out += o.observe(make_obs(make_state(change=0.0), action=tap, now=t, graph=g))
    assert len(out) == 1 and out[0].oracle == "freeze"
    # a screen that reacts resets everything
    assert o.observe(make_obs(make_state(change=0.3), action=tap, now=20)) == []


def test_freeze_counts_changed_words_as_a_response():
    """A purchase changes a few digits and almost no pixels. It is still a response (false alarm on 19 Dec)."""
    o = FreezeOracle(OracleConfig(freeze_seconds=5, freeze_min_inputs=3))
    buy = Action("tap", target="e0", x=1, y=1, label="BUY GEM")
    g = ScreenGraph()
    g.record("s1", buy, "s1", changed=True)
    out, prev = [], make_state(counters={"coins": 140}, change=0.0)
    for t in range(1, 12):  # every tap takes 30 coins: the screen barely changes, the counter does
        state = make_state(counters={"coins": 140 - 30 * t}, change=0.0)
        out += o.observe(make_obs(state, action=buy, prev=prev, now=t, graph=g))
        prev = state
    assert out == []
    for t in range(12, 20):  # now the same tap does nothing at all
        out += o.observe(make_obs(prev, action=buy, prev=prev, now=t, graph=g))
    assert [f.oracle for f in out] == ["freeze"]


def test_freeze_from_the_frame_counter():
    o = FreezeOracle(OracleConfig(freeze_seconds=5, freeze_min_inputs=3))
    tap = Action("tap", target="e0", x=1, y=1, label="SPIN")
    static = make_state(change=0.0)

    def see(counter, now, action=tap):
        obs = make_obs(static, action=action, now=now)
        obs.frame_counter = counter
        return o.observe(obs)

    # the picture does not change for a long time, but the game keeps drawing frames: not a freeze
    assert [see(100 + 60 * t, t) for t in range(20)] == [[]] * 20
    assert see(1300, 20) == []  # first time this number is seen
    assert see(1300, 22) == [] and see(1300, 24) == []  # two inputs, 4 s: too early
    assert see(1300, 30, action=Action("wait")) == []  # waiting is not an input
    found = see(1300, 31)
    assert len(found) == 1 and "frame counter stays at 1300" in found[0].detail
    assert see(1300, 40) == []  # reported once
    assert see(3, 41) == [] and see(3, 42) == []  # the game was restarted and counts from zero again


def test_soft_lock_and_rendering():
    cfg = OracleConfig(soft_lock_steps=5, blank_steps=2)
    sl = SoftLockOracle(cfg)
    recent = deque(["a", "b", "a", "b", "a"], maxlen=50)
    locked = make_state(sig="a")
    g = ScreenGraph()
    assert sl.observe(make_obs(locked, recent=recent, graph=g)) == []  # exits not tried yet: not a lock
    for a in [Action("back"), *candidate_actions(locked, MODES["exploratory"]).values()]:
        g.record("a", a, "a")
    assert sl.observe(make_obs(locked, recent=recent, graph=g))[0].oracle == "soft_lock"
    recent = deque(["a", "b", "c", "a", "b"], maxlen=50)
    assert SoftLockOracle(cfg).observe(make_obs(make_state(sig="b"), recent=recent)) == []

    r = RenderingOracle(cfg)
    frame = np.full((100, 100, 3), 80, np.uint8)
    frame[:20, :20] = (255, 0, 255)
    assert r.observe(make_obs(make_state(), frame=frame))[0].title.startswith("Missing texture")
    blank = np.zeros((100, 100, 3), np.uint8)
    r.observe(make_obs(make_state(), frame=blank))
    assert r.observe(make_obs(make_state(), frame=blank))[0].title == "Blank screen"


def test_invariants():
    inv = InvariantOracle([
        Invariant(name="nonneg", expr="coins >= 0"),
        Invariant(name="buy", after_action="buy", expr="after.coins < before.coins"),
    ])
    before = make_state(counters={"coins": 100})
    assert inv.observe(make_obs(make_state(counters={"coins": -1}))) [0].title.endswith("nonneg")
    buy = Action("tap", label="BUY GEM")
    bad = inv.observe(make_obs(make_state(counters={"coins": 100}), action=buy, prev=before))
    assert [f.title for f in bad] == ["Invariant violated: buy"]
    assert inv.observe(make_obs(make_state(counters={"coins": 70}), action=buy, prev=before)) == []
    assert inv.observe(make_obs(make_state(counters={}), action=buy, prev=before)) == []  # counter not visible


# ---- decision ------------------------------------------------------------------------------------------
def test_jev_request_and_response(monkeypatch):
    s = make_state()
    g = ScreenGraph()
    cands = candidate_actions(s, MODES["exploratory"])
    jev = JevDecider(api_key="test")
    body = jev.build_request(s, cands, DecisionContext(MODES["exploratory"], [], g))
    q = body["questions"]["next"]
    assert q["type"] == "choice" and set(q["criteria"]) == set(cands)
    assert "image" not in str(body["state"]).lower()  # never send pixels to the fast layer

    fake = {"answers": {"next": {"type": "choice", "choice": "e1", "confidence": 0.7,
                                 "probabilities": {"e1": 0.82, "e0": 0.18}}}, "usage": {"input_tokens": 1000}}
    monkeypatch.setattr("pixelmind.decision.jev.post_json", lambda *a, **k: fake)
    d = jev.decide(s, cands, DecisionContext(MODES["exploratory"], [], g))
    assert d.action.label == "SHOP" and d.confidence == 0.82 and d.layer == "fast"
    assert d.cost_usd == pytest.approx(1000 * 0.042e-6)


class _Fixed(Decider):
    def __init__(self, layer, conf, fail=False):
        self.layer, self.conf, self.fail, self.calls = layer, conf, fail, 0
        self.name = layer

    def decide(self, state, candidates, ctx):
        self.calls += 1
        if self.fail:
            raise ApiError("down")
        return Decision(next(iter(candidates.values())), self.conf, self.layer, cost_usd=0.01)


def test_hierarchical_escalation_and_fallback():
    s = make_state()
    cands = candidate_actions(s, MODES["exploratory"])
    ctx = DecisionContext(MODES["exploratory"], [], ScreenGraph())

    fast, slow = _Fixed("fast", 0.9), _Fixed("slow", 1.0)
    h = HierarchicalDecider(fast, slow, 0.6, HeuristicDecider())
    assert h.decide(s, cands, ctx).layer == "fast" and slow.calls == 0

    fast.conf = 0.3
    assert h.decide(s, cands, ctx).layer == "slow"
    assert h.stats.escalations == 1 and h.stats.cost_fast == pytest.approx(0.02)

    ctx.stuck = True
    fast.calls = 0
    assert h.decide(s, cands, ctx).layer == "slow" and fast.calls == 0  # stuck skips the fast layer

    h2 = HierarchicalDecider(_Fixed("fast", 0.9, fail=True), _Fixed("slow", 1, fail=True), 0.6, HeuristicDecider())
    assert h2.decide(s, cands, DecisionContext(MODES["exploratory"], [], ScreenGraph())).layer == "heuristic"
    assert h2.stats.degraded_steps == 1


def test_parse_vlm_reply():
    assert parse_reply('Sure! {"action": "e3", "reason": "new", "suspected_bug": null}')["action"] == "e3"
    assert parse_reply("no json here") == {}


def test_real_money_buttons_are_never_candidates():
    from pixelmind.config import REAL_MONEY
    from pixelmind.types import Element

    s = make_state(texts=("PLAY", "₺129,99", "Buy now", "Coins: 120", "Watch ad"))
    button = Element("r0", "region", "region@100,100", (0, 0, 400, 400))  # the button around the price text
    s.elements = [*s.elements, button]
    for e in s.elements:  # put the price text inside the button
        if e.label == "₺129,99":
            e.box = (50, 50, 150, 90)
    labels = {a.label for a in candidate_actions(s, MODES["exploratory"], REAL_MONEY).values()}
    assert {"PLAY", "Coins: 120", "Watch ad"} <= labels
    assert not labels & {"₺129,99", "Buy now", "region@100,100"}
    assert "Buy now" in {a.label for a in candidate_actions(s, MODES["exploratory"]).values()}  # a game on this computer: off


def test_rendering_reports_solid_magenta_blocks_only():
    """Pink gem art has pure magenta pixels too (a false alarm on Gem-Match3): only a solid block is a bug."""
    r = RenderingOracle(OracleConfig())
    rng = np.random.default_rng(0)
    base = np.full((960, 540, 3), (40, 90, 60), np.uint8)

    speckles = base.copy()  # highlights and particles: 2% of the screen, but scattered
    ys, xs = rng.integers(0, 960, 10000), rng.integers(0, 540, 10000)
    speckles[ys, xs] = (255, 0, 255)
    assert r.observe(make_obs(make_state(), frame=speckles)) == []

    gems = base.copy()  # thin pink outlines and diagonal shines on a row of gems
    for i in range(6):
        cv2.circle(gems, (60 + i * 80, 400), 30, (255, 0, 255), 3)
        cv2.line(gems, (40 + i * 80, 500), (80 + i * 80, 540), (255, 0, 255), 4)
    assert r.observe(make_obs(make_state(), frame=gems)) == []

    small = base.copy()  # one solid block, but smaller than a tile could be
    small[100:108, 100:108] = (255, 0, 255)
    assert r.observe(make_obs(make_state(), frame=small)) == []

    missing = base.copy()  # a tile drawn with Unity's error material
    missing[300:360, 200:260] = (255, 0, 255)
    found = r.observe(make_obs(make_state(), frame=missing))
    assert [f.oracle for f in found] == ["rendering"] and "60x60 px at (200, 300)" in found[0].detail

    ok, jpg = cv2.imencode(".jpg", cv2.cvtColor(missing, cv2.COLOR_RGB2BGR))  # the Bridge sends JPEG frames
    decoded = cv2.cvtColor(cv2.imdecode(jpg, cv2.IMREAD_COLOR), cv2.COLOR_BGR2RGB)
    assert ok and len(r.observe(make_obs(make_state(), frame=decoded))) == 1


def test_profile_extends_another_profile(tmp_path):
    (tmp_path / "base.yaml").write_text(
        "name: base\ngame: generic\nprefer: ['^Play$']\ndevice: {type: unity, bridge_port: 8790}\n")
    (tmp_path / "bugs.yaml").write_text(
        "extends: base.yaml\nname: bugs\ndevice: {bugs: [crash_settings]}\n"
        "ground_truth: {crash_settings: [crash]}\n")
    p = Profile.load(tmp_path / "bugs.yaml")
    assert (p.name, p.prefer, p.device.type, p.device.bridge_port) == ("bugs", ["^Play$"], "unity", 8790)
    assert p.device.bugs == ["crash_settings"] and p.ground_truth == {"crash_settings": ["crash"]}
    assert Profile.load(tmp_path / "base.yaml").device.bugs == []


def test_invariant_action_filter_is_a_pattern():
    oracle = InvariantOracle([Invariant(name="a booster keeps the coins", after_action="(TNT|Rocket)Button",
                                        expr="after.coins == before.coins")])
    before, after = make_state(counters={"coins": 100.0}), make_state(counters={"coins": 600.0}, step=1)

    def tap(label):
        return make_obs(after, action=Action("tap", x=1, y=1, label=label), prev=before)

    assert len(oracle.observe(tap("TNTButton"))) == 1 and len(oracle.observe(tap("HorizontalRocketButton"))) == 1
    assert oracle.observe(tap("Play")) == []


def test_crash_detail_has_no_path_of_the_build_computer():
    line = ("CRASH: unhandled exception: NullReferenceException: Object reference not set | "
            "Game.UI.CoinBar.DoOnClick () (at /Users/someone/Developer/Game/Assets/_Scripts/UI/CoinBar.cs:46)")
    [f] = CrashOracle().observe(make_obs(make_state(), logs=[line]))
    assert "someone" not in f.detail and "(at Assets/_Scripts/UI/CoinBar.cs:46)" in f.detail
    assert f.title.endswith("in Game.UI.CoinBar.DoOnClick (CoinBar.cs:46)")


def test_a_swipe_can_wait_longer_than_a_tap():
    """A demo slows the moves on the board down and keeps the menus fast."""
    from types import SimpleNamespace

    from pixelmind.agent import Agent
    from pixelmind.config import DeviceConfig
    from pixelmind.types import Action

    waits = []
    device = SimpleNamespace(tap=lambda x, y: None, swipe=lambda *a: None, wait=waits.append,
                             is_app_running=lambda: True, in_app=lambda: True)
    agent = SimpleNamespace(device=device, p=SimpleNamespace(
        device=DeviceConfig(type="unity", settle_seconds=0.4, swipe_settle_seconds=1.2)))
    Agent._execute(agent, Action("tap", x=1, y=1))
    Agent._execute(agent, Action("swipe", x=1, y=1, x2=2, y2=1))
    assert waits == [0.4, 1.2]
    agent.p.device.swipe_settle_seconds = None
    Agent._execute(agent, Action("swipe", x=1, y=1, x2=2, y2=1))
    assert waits[-1] == 0.4


def test_the_console_says_what_was_checked_and_why_a_finding_is_a_bug():
    from types import SimpleNamespace

    from pixelmind import explain
    from pixelmind.config import Invariant
    from pixelmind.types import Action, Finding

    rules = [Invariant(name="a swap that moves tiles uses one move", after_action="tile at row", expr="True"),
             Invariant(name="selecting a booster does not change the coins", after_action="TNTButton", expr="True")]
    oracles = ["crash", "freeze", "soft_lock", "rendering", "invariant"]
    swap = Action("swipe", label="Blue Item tile at row 7, col 2")
    broken = Finding("invariant", "major", "Invariant violated: a swap that moves tiles uses one move", "", 5, "s",
                     repro_steps=["Launch the app", "Swap Blue Item tile at row 7, col 2 up"])
    after_swap = explain.checks(oracles, [broken], rules, swap)
    assert [c["label"] for c in after_swap] == ["No crash", "No freeze", "Not stuck", "Textures drawn",
                                                "A swap that moves tiles uses one move"]
    assert [c["ok"] for c in after_swap] == [True, True, True, True, False]
    in_a_menu = explain.checks(oracles, [], rules, Action("tap", label="Settings Button"))
    assert len(in_a_menu) == 4 and all(c["ok"] for c in in_a_menu)  # no rule is about this tap

    freeze = Finding("freeze", "critical", "Interface freeze", "The game's main thread stood still for 12s after "
                     "Tap 'Spin' at (269, 873)", 3, "s", repro_steps=["Launch the app", "Tap 'Spin' at (269, 873)"])
    assert explain.reason(freeze) == ("The game stopped for 12 seconds right after Tap 'Spin'. "
                                      "A player sees a frozen screen.")
    assert explain.reason(broken).endswith("The rule says that a swap that moves tiles uses one move.")
    stuck = Finding("soft_lock", "major", "Soft lock", "No way out of this screen after 25 actions", 66, "s",
                    repro_steps=["Swap Blue Item tile at row 4, col 6 right", "Wait", "Tap 'dismiss overlay' at (270, 288)",
                                 "Wait", "Tap 'dismiss overlay' at (270, 288)", "Press Back"])
    assert explain.reason(stuck).startswith("The agent tapped the screen 2 times and pressed the Back key 1 time and")
    assert explain.headline(stuck) == "No way out of this screen"
    assert explain.headline(freeze) == "The game freezes after Tap 'Spin'"
    crash = {"oracle": "crash", "title": "Unhandled exception: NullReferenceException in CoinResourceBar.DoOnClick",
             "detail": "NullReferenceException: Object reference not set", "repro_steps": ["Tap 'Coin Resource Bar' at (93, 45)"]}
    assert explain.headline(crash) == "The game crashes after Tap 'Coin Resource Bar'"
    assert "used an object that does not exist (NullReferenceException)" in explain.reason(crash)

    profile = SimpleNamespace(ground_truth={"freeze_fortune": ["freeze"], "crash_settings": ["crash: injected"]},
                              known_findings=["crash: CoinResourceBar.DoOnClick"],
                              device=SimpleNamespace(bugs=["freeze_fortune"]))
    own = {"oracle": "crash", "title": "Unhandled exception: NullReferenceException in CoinResourceBar.DoOnClick",
           "detail": "NullReferenceException: Object reference not set", "repro_steps": ["Tap 'Coin Resource Bar'"]}
    assert explain.origin(freeze, profile)["kind"] == "added"
    assert explain.origin(own, profile)["kind"] == "game"
    assert explain.origin(broken, profile) is None and explain.origin(freeze, None) is None


def test_a_step_says_in_plain_words_what_it_is_for():
    from pixelmind import explain

    assert explain.intent("heuristic", "best swap for the level goals and moves left").startswith("Playing the level")
    assert explain.intent("heuristic", "heading back to play (2 steps)").startswith("Going back to a level")
    assert explain.intent("heuristic", "something new") == "something new"  # an unknown reason is shown as it is
    assert "Only one action" in explain.intent("fast", "jev p=1.00", choices=1)
    assert "from the 7 actions" in explain.intent("fast", "jev p=0.46", choices=7)
    asked = explain.intent("slow", "escalated (fast p=0.25 -> Tap 'Main Menu' at (269, 874)): Tapping Level 2.")
    assert asked == 'Jev was not sure, so Qwen-VL looked at the picture and said "Tapping Level 2".'
