// PixelMind injected bugs for Gem-Match3. Our own code: patch_game.py copies it into the local clone of the game.
// The game's files stay as they are. Every bug hooks from the outside (button listeners, the game's event bus,
// components found in the scene), so there is no Harmony and no change to a game method.
//
// Bugs are named in the environment variable PIXELMIND_BUGS (comma list). Without it this file does nothing,
// so the same build is also the clean build that we use to count false alarms.
//
//   crash_settings      the Settings button throws a NullReferenceException after the panel opens
//   freeze_fortune      the Spin button of the fortune wheel blocks the main thread for 12 s
//   softlock_level_end  when the Level Completed panel shows, every button stops working: there is no way out
//   missing_texture     one kind of tile is drawn as a solid magenta block
//   free_coins          using a booster gives 500 coins
//   wrong_moves         a swap does not use a move
//
// The next six only show up while a level is played. A tester that cannot make a match does not reach them.
//   double_move            a swap uses two moves
//   crash_booster          setting off a booster tile throws a NullReferenceException in the next frame
//   texture_after_booster  after the first booster goes off, one kind of tile is drawn as a solid magenta block
//   crash_goal_done        when a goal of the level is reached, a NullReferenceException is thrown in the next frame
//   freeze_level_won       winning a level blocks the main thread for 12 s
//   progress_lost          Continue after a won level puts the saved level back by one
using System;
using System.Collections.Generic;
using System.Reflection;
using System.Threading;
using _Scripts.UI.Events;
using _Scripts.UI.Panels;
using Rimaethon.Runtime.UI;
using Rimaethon.Scripts.Managers;
using Scripts;
using UnityEngine;
using UnityEngine.SceneManagement;
using UnityEngine.UI;

public class PixelMindBugs : MonoBehaviour
{
    const float ScanSeconds = 0.25f;
    const int FreezeMilliseconds = 12000;
    const int FreeCoins = 500;

    static readonly FieldInfo BoardField = typeof(BoardManager).GetField("_board", BindingFlags.Instance | BindingFlags.NonPublic);
    static readonly FieldInfo PanelButton = typeof(ProgressBarPanel).GetField("button", BindingFlags.Instance | BindingFlags.NonPublic);
    static readonly FieldInfo UserDataField = typeof(SaveManager).GetField("_userData", BindingFlags.Instance | BindingFlags.NonPublic);

    HashSet<string> bugs;
    readonly HashSet<int> hooked = new HashSet<int>();
    EventManager events;      // the event bus that our handlers are on (it is made again if the game makes a new one)
    bool addingMoveBack;
    float nextScan;
    Sprite magenta;
    string brokenKind;        // the tile kind that lost its texture, chosen once per level
    bool boosterWentOff;      // a booster tile was set off in this level
    string crashPending;      // what the next Update throws, outside the game's own call (crash_booster, crash_goal_done)
    bool levelWon;            // the level was won and Continue was not pressed yet

    [RuntimeInitializeOnLoadMethod(RuntimeInitializeLoadType.AfterSceneLoad)]
    static void Install()
    {
        var raw = Environment.GetEnvironmentVariable("PIXELMIND_BUGS");
        if (string.IsNullOrWhiteSpace(raw)) return;
        var names = new HashSet<string>();
        foreach (var part in raw.Split(','))
            if (part.Trim().Length > 0) names.Add(part.Trim());
        if (names.Count == 0) return;
        var go = new GameObject("PixelMind Bugs") { hideFlags = HideFlags.HideInHierarchy };
        DontDestroyOnLoad(go);
        go.AddComponent<PixelMindBugs>().bugs = names;
        Debug.Log("PixelMind injected bugs are on: " + string.Join(", ", names));
    }

    void OnEnable() => SceneManager.sceneLoaded += OnSceneLoaded;
    void OnDisable() => SceneManager.sceneLoaded -= OnSceneLoaded;

    void OnSceneLoaded(Scene scene, LoadSceneMode mode)
    {
        brokenKind = null;
        boosterWentOff = false;
        nextScan = 0;
    }

    // Buttons and panels come and go with scenes and pools, so we look again a few times per second.
    void Update()
    {
        if (crashPending != null)
        {
            var what = crashPending;
            crashPending = null;
            throw new NullReferenceException("PixelMind injected: " + what);
        }
        if (Time.unscaledTime < nextScan) return;
        nextScan = Time.unscaledTime + ScanSeconds;
        HookEvents();
        if (bugs.Contains("crash_settings")) HookSettings();
        if (bugs.Contains("freeze_fortune")) HookSpin();
        if (bugs.Contains("softlock_level_end")) LockLevelEnd();
        if (bugs.Contains("missing_texture")) BreakTexture();
        if (bugs.Contains("texture_after_booster") && boosterWentOff) BreakTexture();
    }

    void HookEvents()
    {
        var bus = EventManager.Instance;
        if (bus == null || bus == events) return;
        events = bus;
        if (bugs.Contains("free_coins"))
            bus.AddHandler<int>(GameEvents.OnBoosterUsed, _ => SaveManager.Instance.AdjustCoinAmount(FreeCoins));
        if (bugs.Contains("wrong_moves"))
            bus.AddHandler<int>(GameEvents.OnMoveCountChanged, change =>
            {
                // The game sends -1 for each swap. We send +1 right after it, so the counter stays where it was.
                if (change != -1 || addingMoveBack) return;
                addingMoveBack = true;
                try { bus.Broadcast<int>(GameEvents.OnMoveCountChanged, 1); }
                finally { addingMoveBack = false; }
            });
        if (bugs.Contains("double_move"))
            bus.AddHandler<int>(GameEvents.OnMoveCountChanged, change =>
            {
                // The game sends -1 for each swap. We send a second -1 right after it.
                if (change != -1 || addingMoveBack) return;
                addingMoveBack = true;
                try { bus.Broadcast<int>(GameEvents.OnMoveCountChanged, -1); }
                finally { addingMoveBack = false; }
            });
        if (bugs.Contains("crash_goal_done"))
            bus.AddHandler<int, int>(GameEvents.OnGoalUIUpdate, (id, left) =>
            {
                if (left == 0) crashPending = "goal";
            });
        if (bugs.Contains("crash_booster") || bugs.Contains("texture_after_booster"))
        {
            // Every item action goes over this event. We only look at the ones of a booster tile.
            bus.AddHandler<Vector2Int, int, int>(GameEvents.AddActionToHandle, (pos, id, extra) =>
            {
                if (IsBooster(pos)) BoosterWentOff();
            });
            bus.AddHandler<Vector2Int, Vector2Int>(GameEvents.AddMergeActionToHandle, (first, second) => BoosterWentOff());
        }
        if (bugs.Contains("freeze_level_won"))
            bus.AddHandler(GameEvents.OnLevelCompleted, () => Thread.Sleep(FreezeMilliseconds));
        if (bugs.Contains("progress_lost"))
        {
            bus.AddHandler(GameEvents.OnLevelCompleted, () => levelWon = true);
            bus.AddHandler(GameEvents.OnReturnToMainMenu, LoseProgress);
        }
    }

    bool IsBooster(Vector2Int pos)
    {
        var manager = FindFirstObjectByType<BoardManager>();
        var board = manager != null ? BoardField?.GetValue(manager) as Board : null;
        if (board == null || pos.x < 0 || pos.y < 0 || pos.x >= board.Width || pos.y >= board.Height) return false;
        var item = board.Cells[pos.x, pos.y]?.BoardItem;
        return item != null && item.IsBooster;
    }

    void BoosterWentOff()
    {
        boosterWentOff = true;
        if (bugs.Contains("crash_booster")) crashPending = "booster";
    }

    // The Level Completed panel has already saved the next level when Continue can be pressed. We take it back.
    void LoseProgress()
    {
        if (!levelWon) return;
        levelWon = false;
        var save = SaveManager.Instance;
        var data = save != null ? UserDataField?.GetValue(save) : null;
        var level = data?.GetType().GetField("currentLevel");
        if (level == null) return;
        level.SetValue(data, Math.Max(1, (int)level.GetValue(data) - 1));
        UserDataField.SetValue(save, data);
        save.AdjustCoinAmount(0);   // writes the save file
    }

    void HookSettings()
    {
        foreach (var button in FindObjectsByType<Button>(FindObjectsInactive.Include, FindObjectsSortMode.None))
            if (button.gameObject.name == "Settings Button" && hooked.Add(button.GetInstanceID()))
                button.onClick.AddListener(() => throw new NullReferenceException("PixelMind injected: settings"));
    }

    // The wheel keeps its Spin button in a field of its base class, so we do not depend on the object's name.
    void HookSpin()
    {
        foreach (var wheel in FindObjectsByType<FortuneWheelEvent>(FindObjectsInactive.Include, FindObjectsSortMode.None))
        {
            var button = PanelButton?.GetValue(wheel) as Button;
            if (button != null && hooked.Add(button.GetInstanceID()))
                button.onClick.AddListener(() => Thread.Sleep(FreezeMilliseconds));
        }
    }

    void LockLevelEnd()
    {
        if (FindFirstObjectByType<LevelCompletedPanel>() == null) return;
        // Continue alone is not a lock: the settings button of the level still leads to "Exit".
        foreach (var button in FindObjectsByType<Button>(FindObjectsInactive.Include, FindObjectsSortMode.None))
            button.interactable = false;
    }

    void BreakTexture()
    {
        var manager = FindFirstObjectByType<BoardManager>();
        var board = manager != null ? BoardField?.GetValue(manager) as Board : null;
        if (board == null) return;
        for (var x = 0; x < board.Width; x++)
        for (var y = 0; y < board.Height; y++)
        {
            var item = board.Cells[x, y]?.BoardItem;
            if (item == null || !item.IsMatchable || item.Transform == null) continue;
            var kind = item.Transform.name.Replace("(Clone)", "").Trim();
            if (brokenKind == null) brokenKind = kind;
            if (kind != brokenKind) continue;
            var renderer = item.Transform.GetComponentInChildren<SpriteRenderer>();
            if (renderer == null || renderer.sprite == null || renderer.sprite.name == "PixelMind magenta") continue;
            renderer.sprite = Magenta(renderer.sprite.bounds.size.x);
            renderer.color = Color.white;
        }
    }

    // A solid magenta square as wide as the sprite it replaces: what Unity shows when a shader or texture is lost.
    Sprite Magenta(float worldWidth)
    {
        if (magenta != null) return magenta;
        const int size = 64;
        var texture = new Texture2D(size, size, TextureFormat.RGBA32, false);
        var pixels = new Color32[size * size];
        for (var i = 0; i < pixels.Length; i++) pixels[i] = new Color32(255, 0, 255, 255);
        texture.SetPixels32(pixels);
        texture.Apply();
        magenta = Sprite.Create(texture, new Rect(0, 0, size, size), new Vector2(0.5f, 0.5f), size / Mathf.Max(worldWidth, 0.01f));
        magenta.name = "PixelMind magenta";
        return magenta;
    }
}
