"""OCR perception against the Bridge's ground truth (issue #29): scoring only, no OCR model and no game."""

import json

import numpy as np

from pixelmind.perception import compare
from pixelmind.types import Element, ScreenState

UI = {"width": 100, "height": 200, "elements": [
    {"kind": "button", "label": "Level 1", "path": "Canvas/Lower/Button", "box": [10, 150, 90, 180]},
    {"kind": "button", "label": "Settings Button", "path": "Canvas/Top/Settings Button", "box": [80, 0, 100, 20]},
    {"kind": "button", "label": "14100", "path": "Canvas/Top/Coins", "box": [0, 0, 40, 20],
     "covered_by": "Settings Panel"},
    {"kind": "text", "label": "Moves", "path": "Canvas/Hud/Moves", "box": [10, 40, 50, 60]},
    {"kind": "text", "label": "Music", "path": "Canvas/Settings/Music", "box": [50, 100, 50, 100]},  # closed panel
]}


def _state(elements):
    return ScreenState(step=0, width=100, height=200, elements=elements, texts=[e.label for e in elements],
                       counters={}, signature="s", change=0.0)


def test_truth_skips_closed_panels_covered_buttons_and_name_labels():
    truths, buttons, hidden = compare.truth_from_ui(UI, 200, 400)  # a Retina shot: twice the ui size
    assert [t.text for t in truths] == ["Level 1", "Moves"]
    assert truths[0].box == (20, 300, 180, 360)
    assert len(buttons) == 2 and hidden == 1


def test_char_accuracy_ignores_case_and_spaces():
    assert compare.char_accuracy("Level 1", "LEVEL1") == 1.0
    assert compare.char_accuracy("903d 9h", "9639h") < 0.75
    assert compare.char_accuracy("29", "") == 0.0


def test_score_frame_counts_reads_misses_and_noise():
    state = _state([
        Element("e0", "text", "Leve1 1", (12, 152, 60, 170)),   # one character wrong
        Element("e1", "text", "MOVES", (12, 42, 45, 58)),       # exact
        Element("e2", "text", "XX", (5, 100, 20, 120)),          # on nothing the game drew
        Element("e3", "region", "region@90,10", (82, 2, 98, 18)),  # the settings icon, found as a region
    ])
    s = compare.score_frame(state, UI, "00", "home", 0.2)
    assert (s.buttons, s.buttons_found) == (2, 2)
    assert (s.texts, s.texts_exact) == (2, 1)
    assert 1.5 < s.char_accuracy_sum < 2.0
    assert s.ocr_on_nothing == 1 and s.misses == ["'Level 1' read as 'Leve1 1'"]


def test_measure_writes_a_table_from_saved_frames(tmp_path):
    import cv2

    cv2.imwrite(str(tmp_path / "00.png"), np.zeros((200, 100, 3), np.uint8))
    (tmp_path / "00.json").write_text(json.dumps({"screen": "home", "ui": UI}))

    class FakePerception:
        def describe(self, rgb, step, previous):
            return _state([Element("e0", "text", "Level 1", (12, 152, 60, 170))])

    scores, rows = compare.measure(tmp_path, FakePerception())
    assert rows["all"]["text_recall"] == 0.5 and rows["home"]["buttons_found"] == 0.5
    assert "| home | 1 | 50% of 2 | 50% of 2 |" in (tmp_path / "table.md").read_text()
    assert len(scores) == 1
