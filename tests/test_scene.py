"""Reading button objects and scenes from Unity YAML (testgen/scene.py), on a tiny made-up project."""

from pixelmind.testgen import scan_project
from pixelmind.testgen.execute import find_button
from pixelmind.testgen.generate import generate_offline
from pixelmind.testgen.scene import Project

HEAD = "%YAML 1.1\n%TAG !u! tag:unity3d.com,2011:\n"

# Level Panel.prefab: Panel (LevelPanel script) > Play Button > Button (the Button component the field points at)
PANEL = HEAD + """--- !u!1 &100
GameObject:
  m_Name: Level Panel
--- !u!224 &101
RectTransform:
  m_GameObject: {fileID: 100}
  m_Father: {fileID: 0}
--- !u!114 &102
MonoBehaviour:
  m_GameObject: {fileID: 100}
  m_Script: {fileID: 11500000, guid: aaaa0000000000000000000000000001, type: 3}
  _startLevelButton: {fileID: 302}
  _openLevelPanelButton: {fileID: 0}
  _playHolder: {fileID: 200}
  _sprite: {fileID: 21300000, guid: ffff0000000000000000000000000009, type: 3}
--- !u!1 &200
GameObject:
  m_Name: Play Button
--- !u!224 &201
RectTransform:
  m_GameObject: {fileID: 200}
  m_Father: {fileID: 101}
--- !u!1 &300
GameObject:
  m_Name: Button
--- !u!224 &301
RectTransform:
  m_GameObject: {fileID: 300}
  m_Father: {fileID: 201}
--- !u!114 &302
MonoBehaviour:
  m_GameObject: {fileID: 300}
  m_Script: {fileID: 11500000, guid: bbbb0000000000000000000000000002, type: 3}
"""

# Opener.prefab: just a Button object, placed and renamed by the scene.
OPENER = HEAD + """--- !u!1 &500
GameObject:
  m_Name: Opener
--- !u!224 &501
RectTransform:
  m_GameObject: {fileID: 500}
  m_Father: {fileID: 0}
--- !u!114 &502
MonoBehaviour:
  m_GameObject: {fileID: 500}
  m_Script: {fileID: 11500000, guid: bbbb0000000000000000000000000002, type: 3}
"""

# MainMenu.unity: a Lower Bar object, the panel prefab (its empty field set here), and the opener prefab under
# Lower Bar, renamed "Level Panel Button". The field points at the opener's Button, which no file writes out:
# its id is (instance id XOR id in the prefab) = 900 ^ 502.
SCENE = HEAD + f"""--- !u!1 &700
GameObject:
  m_Name: Lower Bar
--- !u!224 &701
RectTransform:
  m_GameObject: {{fileID: 700}}
  m_Father: {{fileID: 0}}
--- !u!1001 &800
PrefabInstance:
  m_Modification:
    m_TransformParent: {{fileID: 0}}
    m_Modifications:
    - target: {{fileID: 102, guid: cccc0000000000000000000000000003, type: 3}}
      propertyPath: _openLevelPanelButton
      value:
      objectReference: {{fileID: {900 ^ 502}}}
  m_SourcePrefab: {{fileID: 100100000, guid: cccc0000000000000000000000000003, type: 3}}
--- !u!1001 &900
PrefabInstance:
  m_Modification:
    m_TransformParent: {{fileID: 701}}
    m_Modifications:
    - target: {{fileID: 500, guid: dddd0000000000000000000000000004, type: 3}}
      propertyPath: m_Name
      value: Level Panel Button
      objectReference: {{fileID: 0}}
  m_SourcePrefab: {{fileID: 100100000, guid: dddd0000000000000000000000000004, type: 3}}
"""

LEVEL_PANEL_CS = """using UnityEngine.UI;
public class LevelPanel : MonoBehaviour {
    [SerializeField] private Button _startLevelButton;
    [SerializeField] private Button _openLevelPanelButton;
    [SerializeField] private GameObject _playHolder;
    void Start() {
        _startLevelButton.onClick.AddListener(Begin);
        _openLevelPanelButton.onClick.AddListener(() => { _playHolder.SetActive(true); });
    }
}"""


def _project(tmp_path):
    a = tmp_path / "Assets"
    (a / "Scripts").mkdir(parents=True)
    files = {
        "Scripts/LevelPanel.cs": (LEVEL_PANEL_CS, "aaaa0000000000000000000000000001"),
        "Scripts/Button.cs": ("public class Button {}", "bbbb0000000000000000000000000002"),
        "Level Panel.prefab": (PANEL, "cccc0000000000000000000000000003"),
        "Opener.prefab": (OPENER, "dddd0000000000000000000000000004"),
        "MainMenu.unity": (SCENE, "eeee0000000000000000000000000005"),
    }
    for name, (text, guid) in files.items():
        (a / name).write_text(text)
        (a / f"{name}.meta").write_text(f"fileFormatVersion: 2\nguid: {guid}\n")
    return tmp_path


def test_button_fields_become_the_objects_on_screen(tmp_path):
    p = Project.load(_project(tmp_path))
    found = p.bindings()
    assert found["LevelPanel._startLevelButton"] == "Play Button/Button"  # a field set in the prefab itself
    # set by the scene on a prefab instance, pointing into another prefab that the scene renamed and placed
    assert found["LevelPanel._openLevelPanelButton"] == "Lower Bar/Level Panel Button"
    assert "LevelPanel._sprite" not in found  # a guid reference is an asset, not an object
    assert p.scenes_of()["LevelPanel"] == ["MainMenu"]


def test_summary_carries_the_objects_and_cases_tap_them(tmp_path):
    summary = scan_project(_project(tmp_path))
    start = next(b for b in summary.buttons if b["field"] == "_startLevelButton")
    assert start["label"] == "Start Level" and start["on_screen"] == "Play Button/Button"
    assert start["scenes"] == ["MainMenu"]
    taps = [s["arg"] for c in generate_offline(summary, n=5) for s in c["steps"] if s["action"] == "tap_label"]
    assert "Play Button/Button" in taps and "Start Level" not in taps


def test_a_label_with_a_slash_is_the_end_of_the_path():
    ui = {"elements": [
        {"kind": "button", "label": "Play", "path": "Canvas/Home/Play", "box": [0, 0, 10, 10]},
        {"kind": "button", "label": "Play", "path": "Canvas/Level Panel(Clone)/Play Button/Button",
         "box": [20, 20, 30, 30]},
    ]}
    assert find_button(ui, "Play Button/Button")["box"] == [20, 20, 30, 30]
    assert find_button(ui, "Level Panel/Play Button/Button")["box"] == [20, 20, 30, 30]  # "(Clone)" ignored
    assert find_button(ui, "Missing/Button") is None


def test_llm_cases_are_repaired_with_what_the_scene_files_say():
    from pixelmind.testgen.extract import ClassInfo, CodeSummary
    from pixelmind.testgen.generate import check_cases

    summary = CodeSummary(
        root="x", files=2,
        classes=[ClassInfo("LevelManager", "a.cs", counters=["LevelManager._moveCount"]),
                 ClassInfo("InGameSettingsButton", "b.cs", buttons=["_sfxButton"]),
                 ClassInfo("LevelPanel", "c.cs", buttons=["_startLevelButton"])],
        objects={"InGameSettingsButton._sfxButton": "SFX Setting/Button",
                 "LevelPanel._startLevelButton": "Play Button/Button"},
        scenes={"LevelManager": ["Gameplay"], "InGameSettingsButton": ["Gameplay"], "LevelPanel": ["MainMenu"]})
    cases = [
        {"id": "sfx", "title": "t", "steps": [{"action": "tap_label", "arg": "Sfx"}], "expect": []},
        {"id": "start", "title": "t", "steps": [{"action": "tap_label", "arg": "Start Level"}], "expect": []},
        {"id": "text", "title": "t", "steps": [{"action": "wait", "arg": 1}],
         "expect": [{"text": "Play Button/Button", "op": "visible"}]},
    ]
    cases.append({"id": "opened", "title": "t", "expect": [],  # the level opened through a code label
                  "steps": [{"action": "tap_label", "arg": "Level 1"}, {"action": "tap_label", "arg": "Start Level"},
                            {"action": "wait", "arg": 3}, {"action": "tap_label", "arg": "Sfx"}]})
    kept, errors = check_cases(cases, summary, ["Level 1", "Start Level"])
    steps = {c["id"]: [s.get("arg") for s in c["steps"]] for c in kept}
    # the code label becomes the object, and an in-level button gets the level opened first
    assert steps["sfx"] == ["Level 1", "Play Button/Button", 3, "SFX Setting/Button"]
    assert steps["opened"] == ["Level 1", "Play Button/Button", 3, "SFX Setting/Button"]  # no second level path
    assert steps["start"] == ["Play Button/Button"]  # on the main menu: no level path
    assert "text" not in steps and any("not a text the player reads" in e for e in errors)


def test_a_button_shown_by_another_buttons_click_gets_that_button_first(tmp_path):
    """Play Button sits inside the object that the opener's click shows (SetActive(true)), so a case presses
    the opener first. Read from the handler in the C# code and from the objects in the scene files."""
    summary = scan_project(_project(tmp_path))
    assert summary.routes == {"LevelPanel._startLevelButton": ["LevelPanel._openLevelPanelButton"]}
    case = next(c for c in generate_offline(summary, n=5) if c["id"] == "open-start-level")
    taps = [s["arg"] for s in case["steps"] if s["action"] == "tap_label"]
    assert taps == ["Lower Bar/Level Panel Button", "Play Button/Button"]


def test_what_a_click_shows_is_read_from_lambdas_and_methods():
    from pixelmind.testgen.extract import scan_source

    code = """public class Menu : MonoBehaviour {
        [SerializeField] private Button _exitButton, _settingsButton, _closeButton;
        [SerializeField] private GameObject _quitPanel, _settings, _fade;
        void OnEnable() {
            _exitButton.onClick.AddListener(() => { _quitPanel.SetActive(true); _fade.SetActive(false); });
            _settingsButton.onClick.AddListener(OpenSettings);
            _closeButton.onClick.AddListener(() => _settings.SetActive(false));
        }
        private void OpenSettings() { _settings.gameObject.SetActive(true); gameObject.SetActive(true); }
    }"""
    c = scan_source(code)[0]
    assert c.opens == {"_exitButton": ["_quitPanel"], "_settingsButton": ["_settings"]}  # hiding is not showing


def test_llm_cases_get_the_opener_tapped_first(tmp_path):
    from pixelmind.testgen.generate import check_cases

    summary = scan_project(_project(tmp_path))
    cases = [{"id": "start", "title": "t", "expect": [], "steps": [{"action": "tap_label", "arg": "Start Level"}]},
             {"id": "both", "title": "t", "expect": [],
              "steps": [{"action": "tap_label", "arg": "Lower Bar/Level Panel Button"},
                        {"action": "tap_label", "arg": "Play Button/Button"}]}]
    kept, _ = check_cases(cases, summary)
    steps = {c["id"]: [s.get("arg") for s in c["steps"]] for c in kept}
    assert steps["start"] == ["Lower Bar/Level Panel Button", 1, "Play Button/Button"]
    assert steps["both"] == ["Lower Bar/Level Panel Button", "Play Button/Button"]  # already there: unchanged


def _go(ident, name, father, script=None):
    """A GameObject, its RectTransform (ident+1) and, with `script`, a MonoBehaviour (ident+2)."""
    text = (f"--- !u!1 &{ident}\nGameObject:\n  m_Name: {name}\n"
            f"--- !u!224 &{ident + 1}\nRectTransform:\n  m_GameObject: {{fileID: {ident}}}\n"
            f"  m_Father: {{fileID: {father}}}\n")
    if script:
        text += (f"--- !u!114 &{ident + 2}\nMonoBehaviour:\n  m_GameObject: {{fileID: {ident}}}\n"
                 f"  m_Script: {{fileID: 11500000, guid: {script}, type: 3}}\n")
    return text


def test_with_nested_panels_the_closest_panels_button_comes_last(tmp_path):
    """Target sits in Inner, which sits in Outer. A shows Outer, B (inside Outer) shows Inner: press A, B, then
    Target. Taking the first button whose panel holds Target would give A alone."""
    menu, button = "aaaa0000000000000000000000000011", "bbbb0000000000000000000000000002"
    prefab = HEAD + _go(1, "Root", 0, menu) + """  _a: {fileID: 52}
  _b: {fileID: 62}
  _target: {fileID: 72}
  _outer: {fileID: 10}
  _inner: {fileID: 20}
""" + _go(50, "A", 2, button) + _go(10, "Outer", 2) + _go(60, "B", 11, button) + _go(20, "Inner", 11) \
        + _go(70, "Target", 21, button)
    a = tmp_path / "Assets"
    a.mkdir()
    for name, text, guid in [("Menu.cs", "public class Menu {}", menu), ("Button.cs", "public class Button {}", button),
                             ("Menu.prefab", prefab, "cccc0000000000000000000000000013")]:
        (a / name).write_text(text)
        (a / f"{name}.meta").write_text(f"fileFormatVersion: 2\nguid: {guid}\n")
    routes = Project.load(tmp_path).routes({"Menu._a": ["_outer"], "Menu._b": ["_inner"]},
                                           {"Menu._a", "Menu._b", "Menu._target"})
    assert routes == {"Menu._b": ["Menu._a"], "Menu._target": ["Menu._a", "Menu._b"]}
