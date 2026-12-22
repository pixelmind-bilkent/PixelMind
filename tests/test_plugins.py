"""Game plugins, the guard chain and the knowledge port: the pieces the agent loop is assembled from."""

import numpy as np
import pytest

from pixelmind.config import Profile
from pixelmind.game import GAMES, Game, GameView, make_game, register
from pixelmind.guards import (
    Chain,
    LevelOnlyMoves,
    NoEffect,
    OtherApps,
    PriceNextToIt,
    Stalled,
    StopOn,
    TopStrip,
    make_guards,
)
from pixelmind.knowledge import Doc, KnowledgeBase, words
from pixelmind.knowledge.helpshift import HelpshiftSource, parse_article
from pixelmind.types import Action, Element, ScreenState

FRAME = np.zeros((1000, 500, 3), np.uint8)


def state(texts=("PLAY",), sig="s", change=0.5, step=0):
    els = [Element(f"e{i}", "text", t, (10, 300 + 40 * i, 200, 330 + 40 * i)) for i, t in enumerate(texts)]
    return ScreenState(step, 500, 1000, els, list(texts), {}, sig, change)


def profile(**kw):
    return Profile.model_validate({"name": "t", **kw})


CANDS = {
    "e0": Action("tap", x=100, y=50, label="Banner"),  # in the top strip
    "e1": Action("tap", x=100, y=500, label="Boost"),
    "m0": Action("swipe", x=10, y=600, x2=60, y2=600, label="swap red"),
}


# ---- game plugins ----------------------------------------------------------------------------------------------


def test_game_is_chosen_by_profile():
    assert type(make_game(profile())).name == "generic"
    assert type(make_game(profile(match3=True))).name == "match3"
    assert type(make_game(profile(game="match3"))).name == "match3"
    with pytest.raises(ValueError, match="unknown game plugin"):
        make_game(profile(game="chess"))


def test_new_game_registers_without_touching_the_agent():
    @register("tap-blast")
    class TapBlast(Game):
        def look(self, frame, state):
            return GameView(in_level=True)

    try:
        assert isinstance(make_game(profile(game="tap-blast")), TapBlast)
    finally:
        GAMES.pop("tap-blast")


def test_level_is_remembered_for_a_few_frames():
    g = make_game(profile(level_text="Hamle"))
    assert g.in_level(state(("Hedef", "Hamle 21"), step=10))
    assert g.in_level(state(("WhatsApp: hi",), step=12))  # a banner hid the HUD for a moment
    assert not g.in_level(state(("Map",), step=20))


def test_prefer_buttons_in_order_and_at_most_twice_per_screen():
    g = make_game(profile(prefer=["^oyna$", r"^b[öo]l[üu]m\s*\d+$"]))
    popup = {"e0": Action("tap", x=1, y=1, label="Bölüm 10"), "e1": Action("tap", x=2, y=2, label="Oyna")}
    assert g.play(popup, GameView(), state(sig="popup")).action.label == "Oyna"  # play beats the title
    title = {"e0": popup["e0"]}
    assert g.play(title, GameView(), state(sig="home")).action.label == "Bölüm 10"
    assert g.play(title, GameView(), state(sig="home")).action.label == "Bölüm 10"
    assert g.play(title, GameView(), state(sig="home")) is None  # twice did nothing: let the deciders look
    g.play({}, GameView(in_level=True), state(sig="level"))  # a level was played: buttons are fresh again
    assert g.play(title, GameView(), state(sig="home")).action.label == "Bölüm 10"
    assert g.play(title, GameView(), state(sig="home")).action.label == "Bölüm 10"
    assert g.play(title, GameView(), state(sig="home")) is None
    g.restarted()  # the agent opened the game again after a bug: the same holds
    assert g.play(title, GameView(), state(sig="home")).action.label == "Bölüm 10"


def test_look_once_does_not_press_a_button_again_on_another_screen():
    """The top bar is on the main menu and on the level panel. With look_once the agent presses "Settings"
    on the menu only, so a crash behind it does not throw the agent out of the level panel again."""
    bar = {"e0": Action("tap", x=1, y=1, label="Settings"), "e1": Action("tap", x=2, y=2, label="Play")}
    for once, on_panel in ((False, "Settings"), (True, "Play")):
        g = make_game(profile(prefer=["^play$"], look_around=6, look_once=once))
        assert g.play(bar, GameView(), state(sig="menu")).action.label == "Settings"
        assert g.play(bar, GameView(), state(sig="panel")).action.label == on_panel


# ---- guards ----------------------------------------------------------------------------------------------------


def test_top_strip_text_is_never_tapped_but_a_settled_close_icon_is():
    g = TopStrip(settled=3)
    close = Action("tap", x=450, y=40, label="region@450,40")
    cands = {**CANDS, "x": close}
    s = state()
    s.elements.append(Element("x", "region", "region@450,40", (430, 20, 470, 60)))
    assert set(g.allow(cands, GameView(), s, FRAME)) == {"e1", "m0"}  # first sight: could be a banner icon
    g.allow(cands, GameView(), s, FRAME)
    assert set(g.allow(cands, GameView(), s, FRAME)) == {"e1", "m0", "x"}  # same place 3 screens: allowed


def test_inside_a_level_only_moves():
    out = LevelOnlyMoves().allow(CANDS, GameView(in_level=True), state(), FRAME)
    assert list(out) == ["m0"]
    assert LevelOnlyMoves().allow({"e1": CANDS["e1"]}, GameView(in_level=True), state(), FRAME) == \
        {"wait": Action("wait")}


def test_an_action_that_opened_another_app_is_never_repeated():
    g = OtherApps()
    g.after(CANDS["e1"], state(), None, left_game=True)
    assert "e1" not in g.allow(CANDS, GameView(), state(), FRAME)


def test_taps_without_effect_are_dropped_on_that_screen():
    g, s = NoEffect(limit=2), state(sig="locked-stage")
    for _ in range(2):
        g.after(CANDS["e1"], s, state(change=0.0), left_game=False)
    assert "e1" not in g.allow(CANDS, GameView(), s, FRAME)
    assert "e1" in g.allow(CANDS, GameView(), state(sig="other"), FRAME)


def test_stop_before_losing_a_life():
    g = StopOn([r"devam et\s*\d"])
    assert g.stop(state(("Devam Et 900",))).startswith("stopped before losing a life")
    assert g.stop(state(("Devam",))) is None


def test_stops_when_it_can_only_wait():
    g = Stalled(limit=3)
    for _ in range(2):
        g.after(Action("wait"), state(), state(change=0.0), left_game=False)
    assert g.stop(state()) is None
    g.after(Action("wait"), state(), state(change=0.0), left_game=False)
    assert g.stop(state()).startswith("stopped: only waiting")
    g.after(Action("wait"), state(), state(change=0.5), left_game=False)  # the board moved again
    assert g.stop(state()) is None


def test_real_phones_get_the_privacy_guards():
    real = [type(g).__name__ for g in make_guards(profile(device={"type": "ios"})).guards]
    local = [type(g).__name__ for g in make_guards(profile(device={"type": "unity"})).guards]
    assert "TopStrip" in real and "TopStrip" not in local
    assert Chain([LevelOnlyMoves()]).allow({}, GameView(in_level=True), state(), FRAME) == {"wait": Action("wait")}


# ---- knowledge -------------------------------------------------------------------------------------------------

PAGE = """<html><head><title>Ivy Vines — Royal Kingdom Help Center</title></head><body>
<a class="link faq-breadcrumb-link" href=/hc/en/6-rk/>Home</a>
<a class="link faq-breadcrumb-link" href=/hc/en/6-rk/section/48-items/>🎳 Items</a>
<div class="article-body js-faq-details-article-body"><p>The Ivy can be cleared by making a match next to it.</p>
</div><div class="faq-feedback js-faq-feedback">Was this helpful?</div></body></html>"""


def test_parses_a_help_article():
    assert parse_article(PAGE) == ("Ivy Vines", "🎳 Items", "The Ivy can be cleared by making a match next to it.")


def test_search_finds_the_right_article():
    kb = KnowledgeBase([
        Doc("Ivy Vines", "The Ivy can be cleared by making a match next to it."),
        Doc("Lives", "You lose one life every time you fail to beat a level. One life replenishes every 30 minutes."),
        Doc("Coins", "You can use coins to continue to play when you run out of moves."),
    ], min_score=0.1)  # a three-doc corpus scores low; real help centers use the default cut-off
    assert kb.search("how do I clear ivy")[0].doc.title == "Ivy Vines"
    assert kb.search("out of moves")[0].doc.title == "Coins"
    assert "Lives" in kb.notes("lives")
    assert kb.notes("zzz") == ""


def test_turkish_suffixes_share_a_stem():
    assert words("Hamleler")[0] == words("hamleniz")[0] == "hamle"


def test_helpshift_is_cached_and_works_offline(tmp_path):
    import httpx

    pages = {
        "/hc/en/6-rk/": '<a href="/hc/en/6-rk/section/48-items/">Items</a>'
                        '<a href="/hc/en/6-rk/section/43-terms/">Terms</a>',
        "/hc/en/6-rk/section/48-items/": '<a href="/hc/en/6-rk/faq/198-ivy-vines/">Ivy</a>',
        "/hc/en/6-rk/faq/198-ivy-vines/": PAGE,
    }
    seen = []

    def handler(req):
        seen.append(req.url.path)
        return httpx.Response(200, text=pages[req.url.path])

    client = httpx.Client(transport=httpx.MockTransport(handler))
    src = HelpshiftSource("https://x.test/hc/en/6-rk/", ["items"], tmp_path, client=client, pause=0)
    docs = src.load()
    assert [d.title for d in docs] == ["Ivy Vines"]
    assert "/hc/en/6-rk/section/43-terms/" not in seen  # only the sections asked for
    offline = HelpshiftSource("https://x.test/hc/en/6-rk/", ["items"], tmp_path, offline=True)
    assert [d.title for d in offline.load()] == ["Ivy Vines"]  # from the cache, no network


def test_match3_does_not_repeat_a_swap_until_the_tiles_change():
    g = make_game(profile(game="match3"))
    swap = {"m0": Action("swipe", x=100, y=500, x2=190, y2=500, label="swap red"),
            "m1": Action("swipe", x=300, y=500, x2=300, y2=590, label="swap blue")}
    board = (((0, 0), "red"), ((0, 1), "red"), ((0, 2), "blue"))
    same = GameView(in_level=True, moves=[1], info={"layout": board})
    assert g.play(swap, same, state(change=0.5)).action.kind == "wait"  # new board: let it settle first
    assert g.play(swap, same, state(change=0.5)).action.label == "swap red"
    assert g.play(swap, same, state(change=0.5)).action.label == "swap blue"  # pixels moved, tiles did not
    assert g.play(swap, same, state(change=0.5)).action.kind == "wait"
    moved = GameView(in_level=True, moves=[1], info={"layout": (((0, 0), "blue"), ((0, 1), "green"),
                                                                ((0, 2), "red"))})
    assert g.play(swap, moved, state(change=0.5)).action.kind == "wait"  # tiles fell: look once more
    assert g.play(swap, moved, state(change=0.5)).action.label == "swap red"


def test_a_flickering_tile_does_not_count_as_a_moving_board():
    from pixelmind.game.match3 import _same

    a = (((0, 0), "red"), ((0, 1), "red"), ((0, 2), "blue"))
    assert _same(a, (((0, 0), "red"), ((0, 1), "red")))  # one tile hidden by a sparkle
    assert not _same(a, (((0, 0), "blue"), ((0, 1), "green"), ((0, 2), "blue")))


def test_heads_back_to_the_level_button_by_a_known_route():
    from pixelmind.explore import ScreenGraph

    graph = ScreenGraph()
    home, kingdom = state(("Bölüm 10", "Shop"), sig="home"), state(("Çeşme", "Dünya"), sig="kingdom")
    graph.visit(home)
    graph.visit(kingdom)
    close = Action("tap", x=760, y=1480, label="region@760,1480")
    graph.record("kingdom", close, "home")
    g = make_game(profile(prefer=[r"^b[öo]l[üu]m\s*\d+$"]))
    g.graph = graph
    d = g.play({"x": close, "e0": Action("tap", x=400, y=700, label="Çeşme")}, GameView(), kingdom)
    assert d.action is close and d.reason.startswith("heading back to play")


def test_reopens_the_game_after_wandering_but_never_inside_a_level():
    g = make_game(profile(prefer=["^Bölüm"], wander_limit=3))
    menu = {"e0": Action("tap", x=400, y=700, label="Dünya")}
    assert g.play(menu, GameView(), state(("Dünya",), step=1)) is None
    assert g.play(menu, GameView(in_level=True), state(("Hamle",), step=5)) is None  # playing: progress
    assert g.play(menu, GameView(), state(("Dünya",), step=7)) is None
    assert g.play(menu, GameView(), state(("Dünya",), step=8)).action.kind == "restart"


def test_closes_an_overlay_that_hides_the_board():
    g = make_game(profile(game="match3"))
    hidden = GameView(in_level=True, moves=[])
    assert g.play({}, hidden, state(change=0.0)) is None
    assert g.play({}, hidden, state(change=0.0)) is None
    d = g.play({}, hidden, state(change=0.0))
    assert d.action.kind == "tap" and d.action.y == 300  # the sky above the board, never the HUD or boosters


def test_out_of_moves_is_caught_even_when_ocr_splits_the_button():
    from pixelmind.config import Profile as P

    g = StopOn(P.load("profiles/royalkingdom-ios.yaml").give_up_on)
    screen = ["Hedef", "Hamle", "2529", "Devam Et?", "+5", "Devam etmek için 5 hamle daha ekle!", "DevamEt", "900"]
    assert g.stop(state(tuple(screen))) is not None
    assert g.stop(state(("DevamEt", "900"))) is not None
    assert g.stop(state(("Hedef", "Hamle 25"))) is None


def test_a_button_with_a_price_next_to_it_is_never_tapped():
    s = ScreenState(0, 828, 1792, [
        Element("e0", "text", "Devam Et", (190, 1045, 450, 1110)),
        Element("e1", "text", "900", (540, 1045, 640, 1110)),
        Element("e2", "text", "Oyna", (330, 1190, 500, 1250)),
    ], ["Devam Et", "900", "Oyna"], {}, "s", 0.5)
    cands = {"e0": Action("tap", x=320, y=1077, label="Devam Et"), "e2": Action("tap", x=415, y=1220, label="Oyna")}
    assert set(PriceNextToIt().allow(cands, GameView(), s, FRAME)) == {"e2"}


def test_out_of_moves_offer_is_declined_never_paid():
    from pixelmind.config import Profile as P

    g = make_game(P.load("profiles/royalkingdom-ios.yaml"))
    s = ScreenState(0, 828, 1792, [], ["Devam Et?", "+5", "Devam etmek için 5 hamle daha ekle!", "DevamEt", "900"],
                    {}, "oom", 0.0)
    d = g.play({"e0": Action("tap", x=320, y=1077, label="DevamEt")}, GameView(in_level=True), s)
    assert d.action.label == "decline: close the offer" and (d.action.x, d.action.y) == (750, 455)


def test_a_lost_level_popup_is_retried_not_dismissed():
    g = make_game(profile(game="match3", prefer=["^tekrar dene$"]))
    retry = {"e0": Action("tap", x=415, y=1280, label="Tekrar Dene")}
    allowed = LevelOnlyMoves(["^tekrar dene$"]).allow({**retry, "e1": Action("tap", x=5, y=5, label="Bedava")},
                                                      GameView(in_level=True), state(), FRAME)
    assert set(allowed) == {"e0"}  # retry survives the level-only rule, a free booster does not
    assert g.play(allowed, GameView(in_level=True, moves=[]), state(change=0.0)).action.label == "Tekrar Dene"


def test_a_lost_level_is_remembered_and_its_leftover_goals_get_priority(tmp_path):
    from pixelmind.game.match3 import Notebook

    nb = Notebook(tmp_path / "rk.json")
    nb.lost(13, [(700, 1300), (740, 1300)])
    again = Notebook(tmp_path / "rk.json")  # a later run reads it back
    assert again.focus(13) == [(700, 1300), (740, 1300)] and again.focus(14) == []
    again.won(13)
    assert again.levels["13"] == {"tries": 2, "wins": 1, "left": [[[700, 1300], [740, 1300]]]}


def test_goals_left_over_last_time_count_double():
    from pixelmind.perception.match3_sim import Board, apply

    tiles = {(0, 0): "red", (0, 1): "red", (0, 2): "green", (0, 3): "red", (1, 2): "blue"}
    plain = Board(dict(tiles), floor={(0, 1)})
    focused = Board(dict(tiles), floor={(0, 1)}, focus={(0, 1)})
    assert apply(plain, (0, 2), (0, 3)).hits == 1
    assert apply(focused, (0, 2), (0, 3)).hits == 2


def test_iphone_session_replaced_by_another_client_is_reopened():
    import httpx

    from pixelmind.device.ios import IOSDevice

    sessions = iter(["s1", "s2"])

    def handler(req: httpx.Request) -> httpx.Response:
        path = req.url.path
        if path == "/status":
            return httpx.Response(200, json={"value": {}})
        if path == "/session":
            return httpx.Response(200, json={"sessionId": next(sessions), "value": {}})
        if path.startswith("/session/s1/") and "window" not in path:
            return httpx.Response(404, json={"value": {"error": "invalid session id"}})
        if path.endswith("/window/size"):
            return httpx.Response(200, json={"value": {"width": 414, "height": 896}})
        return httpx.Response(200, json={"value": {"state": 4}})

    dev = IOSDevice("app", transport=httpx.MockTransport(handler))
    dev._get("/wda/apps/state")  # 404 on s1, reopened as s2
    assert dev.sid == "s2"


def test_a_swap_that_changes_nothing_twice_is_never_tried_again_in_that_level():
    g = make_game(profile(game="match3"))
    g.level = 15
    scenery = Action("swipe", x=400, y=470, x2=400, y2=560, label="swap special (castle tower)")
    real = Action("swipe", x=100, y=1000, x2=190, y2=1000, label="swap red")
    board = (((0, 0), "red"), ((0, 1), "red"), ((0, 2), "blue"))
    other = (((0, 0), "blue"), ((0, 1), "green"), ((0, 2), "red"))
    view = GameView(in_level=True, moves=[1], info={"layout": board})
    g.play({"m0": scenery, "m1": real}, view, state(change=0.5))  # settle
    assert g.play({"m0": scenery, "m1": real}, view, state(change=0.5)).action is scenery
    assert g.play({"m0": scenery, "m1": real}, view, state(change=0.5)).action is real  # scenery was a dud
    moved = GameView(in_level=True, moves=[1], info={"layout": other})
    g.play({"m0": scenery, "m1": real}, moved, state(change=0.5))  # settle on the new board
    assert g.play({"m0": scenery, "m1": real}, moved, state(change=0.5)).action is scenery  # tried once more
    g.play({"m0": scenery, "m1": real}, moved, state(change=0.5))  # dud again: banned now
    view3 = GameView(in_level=True, moves=[1], info={"layout": board})
    g.play({"m0": scenery, "m1": real}, view3, state(change=0.5))
    assert g.play({"m0": scenery, "m1": real}, view3, state(change=0.5)).action is real


def test_going_round_in_circles_on_menus_drops_the_repeated_tap():
    from pixelmind.guards import Cycle

    c = Cycle(limit=3)
    s = state()
    tap = Action("tap", x=10, y=10, label="Ayarlar")
    for _ in range(3):
        c.after(tap, s, state(change=0.5), False)
    assert c.allow({"e0": tap, "wait": Action("wait")}, GameView(), s, FRAME) == {"wait": Action("wait")}


def test_a_special_that_never_goes_off_is_learnt_as_an_obstacle(tmp_path):
    from pixelmind.game.match3 import Notebook

    g = make_game(profile(game="match3"))
    g._notebook = Notebook(tmp_path / "nb.json")
    g.level = 19
    house = Action("swipe", x=40, y=500, x2=130, y2=500, label="swap special tile at row 3, col 1 right")
    board = (((0, 0), "red"), ((0, 1), "red"), ((0, 2), "blue"))
    other = (((0, 0), "blue"), ((0, 1), "green"), ((0, 2), "red"))
    for layout in (board, other):
        view = GameView(in_level=True, moves=[1], info={"layout": layout})
        g.play({"m0": house}, view, state(change=0.5))  # settle
        g.play({"m0": house}, view, state(change=0.5))  # swap the "special"
        g.play({"m0": house}, view, state(change=0.5))  # nothing changed
    assert Notebook(tmp_path / "nb.json").obstacles(19) == [(40, 500)]


def test_a_tutorial_arrow_is_followed_outside_levels():
    import numpy as np

    g = make_game(profile(game="match3"))
    frame = np.zeros((800, 400, 3), np.uint8)
    frame[:] = (40, 60, 90)
    # a solid yellow down arrow: shaft 300-400, head 400-470 narrowing to a tip
    frame[300:400, 190:210] = (255, 210, 0)
    for i, y in enumerate(range(400, 470)):
        half = max(1, 40 - i * 40 // 70)
        frame[y, 200 - half:200 + half] = (255, 210, 0)
    g.see_arrow(frame, False)
    d = g.play({}, GameView(), state(change=0.5))
    assert d is not None and d.action.label == "tutorial arrow"
    assert abs(d.action.x - 200) < 10 and d.action.y > 470
