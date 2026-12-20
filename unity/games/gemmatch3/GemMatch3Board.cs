// PixelMind board adapter for Gem-Match3. Lives in the game project (never in the public PixelMind repo):
// it reads the game's own Board so the agent sees exact tiles instead of guessing them from pixels.
using System.Reflection;
using _Scripts.Managers;
using PixelMind.Bridge;
using Rimaethon.Scripts.Managers;
using Scripts;
using UnityEngine;

public class GemMatch3Board : MonoBehaviour, IPixelMindBoard, IPixelMindSwipe
{
    static readonly FieldInfo BoardField = typeof(BoardManager).GetField("_board", BindingFlags.Instance | BindingFlags.NonPublic);
    static readonly FieldInfo MovesField = typeof(LevelManager).GetField("_moveCount", BindingFlags.Instance | BindingFlags.NonPublic);
    static readonly FieldInfo CompletedField = typeof(LevelManager).GetField("isLevelCompleted", BindingFlags.Instance | BindingFlags.NonPublic);

    // The game's InputManager drops every drag while this flag is set (level intro, boosters being placed,
    // a booster animation). Our swipe goes past the InputManager, so the adapter has to ask for the flag itself.
    static readonly FieldInfo LockedField = typeof(InputManager).GetField("_isBoardLocked", BindingFlags.Instance | BindingFlags.NonPublic);

    BoardManager manager;
    InputManager input;

    [RuntimeInitializeOnLoadMethod(RuntimeInitializeLoadType.AfterSceneLoad)]
    static void Install()
    {
        var go = new GameObject("PixelMind Board Adapter") { hideFlags = HideFlags.HideInHierarchy };
        DontDestroyOnLoad(go);
        go.AddComponent<GemMatch3Board>();
    }

    Board Board
    {
        get
        {
            if (manager == null) manager = FindFirstObjectByType<BoardManager>();
            return manager != null ? BoardField?.GetValue(manager) as Board : null;
        }
    }

    // The game stores cells as [x, y] with y = 0 at the bottom; the Bridge counts rows from the top.
    public int Rows => Board?.Height ?? 0;
    public int Cols => Board?.Width ?? 0;

    public string KindAt(int row, int col)
    {
        var b = Board;
        if (b == null) return null;
        var cell = b.Cells[col, b.Height - 1 - row];
        if (cell == null || cell.CellType == _Scripts.Data_Classes.CellType.BLANK) return null;
        if (cell.HasOverLayItem) return "blocker:" + Clean(cell.OverLayBoardItem.Transform.name);
        var item = cell.BoardItem;
        if (item == null) return null;
        var name = Clean(item.Transform.name);
        if (item.IsBooster) return "special:" + Special(name);
        if (!item.IsMatchable) return "blocker:" + name;
        return name;
    }

    public Vector2 ScreenPosition(int row, int col)
    {
        var b = Board;
        var cam = Camera.main;
        if (b == null || cam == null) return Vector2.zero;
        var world = LevelGrid.Instance.GetCellCenterWorld(new Vector2Int(col, b.Height - 1 - row));
        return cam.WorldToScreenPoint(world);
    }

    // After the level is won the Level Completed panel covers the board: a finger cannot reach the tiles any more.
    public bool AcceptsInput => Board != null && LevelManager.Instance != null && !LevelManager.Instance.DoesBoardHasThingsToDo
                                && !(CompletedField != null && (bool)CompletedField.GetValue(LevelManager.Instance))
                                && !BoardLocked;

    bool BoardLocked
    {
        get
        {
            if (input == null) input = FindFirstObjectByType<InputManager>();
            return input != null && LockedField != null && (bool)LockedField.GetValue(input);
        }
    }

    public int MovesLeft => LevelManager.Instance != null && MovesField != null ? (int)MovesField.GetValue(LevelManager.Instance) : -1;

    // The same event the game's InputManager sends after a drag: direction in board space (y up) and the touch
    // point in world space. Calling it skips only the finger, not the game's own checks (InputHandler.OnSwipe).
    public bool Swipe(int row, int col, int dRow, int dCol)
    {
        var b = Board;
        if (b == null || !AcceptsInput) return false;
        var cell = new Vector2Int(col, b.Height - 1 - row);
        Vector2 world = LevelGrid.Instance.GetCellCenterWorld(cell);
        EventManager.Instance.Broadcast(GameEvents.OnSwipe, new Vector2Int(dCol, -dRow), world);
        return true;
    }

    static string Clean(string name) => name.Replace("(Clone)", "").Trim();

    // Gem-Match3's boosters map onto the specials the PixelMind solver already simulates (Royal Match rules).
    static string Special(string name)
    {
        var n = name.ToLowerInvariant();
        if (n.Contains("horizontal")) return "rocket_h";
        if (n.Contains("vertical")) return "rocket_v";
        if (n.Contains("tnt")) return "tnt";
        if (n.Contains("light")) return "ball";
        if (n.Contains("missile")) return "propeller";
        return n.Replace(' ', '_');
    }
}
