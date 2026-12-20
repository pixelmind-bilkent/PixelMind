// PixelMind Bridge: lets the PixelMind QA agent see and play a Unity game without screenshots or OCR.
//
// The game opens a TCP port on localhost (8790, or PIXELMIND_BRIDGE_PORT). The agent sends one command per line
// and gets one JSON object per line back:
//
//   ping                  frame counter and `stalled_ms`, the longest time the main thread stood still since the
//                         last ping. Answered even while the main thread hangs (freeze detection)
//   info                  screen size, product name, which input path is used
//   ui                    every visible button and text: label, screen box, interactable, covered or not
//   state                 numbers, flags and short strings of the game's own components, read by reflection.
//                         A save object held by a component is opened one level (SaveManager._userData.coinAmount)
//   board                 the tile board, if a component implements IPixelMindBoard
//   tap X Y               a tap at a screen point (top-left origin): uGUI pointer events by default, a fake finger
//                         through the Input System with PIXELMIND_INPUT=input_system (experimental)
//   swipe X1 Y1 X2 Y2     a drag; one that starts on a board cell calls IPixelMindSwipe if the adapter has it
//                         (the game's own move code), otherwise pointer drag events
//   tap_path PATH         tap the centre of an element from `ui`, refused if something covers it
//   back                  the Escape / Android Back key
//   call Type.Method      call a method by name (reflection); for setup and debugging, not for playing
//   logs                  errors and exceptions since the last call ("CRASH: ..." for unhandled exceptions,
//                         with the first stack frame that is in the game's own code)
//   shot                  the current frame as a base64 JPEG
//   restart               reload the first scene
//
// Nothing here runs unless the package is in the build; set PIXELMIND_BRIDGE=0 to switch it off at run time.
// The game is muted while the Bridge runs (PIXELMIND_SOUND=1 keeps the sound) and keeps running unfocused.

using System;
using System.Collections;
using System.Collections.Concurrent;
using System.Collections.Generic;
using System.Globalization;
using System.IO;
using System.Linq;
using System.Net;
using System.Net.Sockets;
using System.Reflection;
using System.Text;
using System.Threading;
using UnityEngine;
using UnityEngine.EventSystems;
using UnityEngine.SceneManagement;
using UnityEngine.UIElements;
#if PIXELMIND_UGUI
using UnityEngine.UI;
#endif
#if PIXELMIND_INPUT_SYSTEM && ENABLE_INPUT_SYSTEM
using UnityEngine.InputSystem;
using UnityEngine.InputSystem.LowLevel;
#endif

namespace PixelMind.Bridge
{
    [DefaultExecutionOrder(-10000)]
    public sealed class PixelMindBridge : MonoBehaviour
    {
        public const int DefaultPort = 8790;
        const int MainThreadTimeoutMs = 5000;

        static PixelMindBridge instance;

        sealed class Job
        {
            public string Cmd, Arg, Reply;
            public volatile bool Cancelled;
            public readonly ManualResetEventSlim Done = new ManualResetEventSlim(false);

            public void Finish(string reply)
            {
                Reply = reply;
                Done.Set();
            }
        }

        readonly ConcurrentQueue<Job> jobs = new ConcurrentQueue<Job>();
        readonly ConcurrentQueue<string> logs = new ConcurrentQueue<string>();
        TcpListener listener;
        Thread server;
        volatile bool running;
        volatile int frame;
        long lastUpdateTicks;   // stopwatch time when the main thread last ran Update
        long longestGapTicks;   // the longest time between two Updates since the last ping
        volatile string scene = "";
        readonly Dictionary<string, Rect> lastUi = new Dictionary<string, Rect>(); // path -> top-left screen rect

        [RuntimeInitializeOnLoadMethod(RuntimeInitializeLoadType.BeforeSceneLoad)]
        static void AutoStart()
        {
            if (instance != null || Environment.GetEnvironmentVariable("PIXELMIND_BRIDGE") == "0") return;
            var go = new GameObject("PixelMindBridge") { hideFlags = HideFlags.HideInHierarchy };
            DontDestroyOnLoad(go);
            instance = go.AddComponent<PixelMindBridge>();
        }

        // ---- lifecycle ----------------------------------------------------------------------------------------

        void Awake()
        {
            Application.logMessageReceivedThreaded += OnLog;
            // The agent drives the game while another window (or nobody) has focus; a paused player answers nothing.
            Application.runInBackground = true;
            // Test runs are silent unless PIXELMIND_SOUND=1: an agent tapping for minutes is noise for whoever sits nearby.
            if (Environment.GetEnvironmentVariable("PIXELMIND_SOUND") != "1") AudioListener.volume = 0f;
#if PIXELMIND_INPUT_SYSTEM && ENABLE_INPUT_SYSTEM
            // Unfocused windows get their devices reset and disabled by default, which swallows the agent's virtual
            // mouse; game input must keep flowing while the agent drives it from outside.
            UnityEngine.InputSystem.InputSystem.settings.backgroundBehavior = UnityEngine.InputSystem.InputSettings.BackgroundBehavior.IgnoreFocus;
#endif
            running = true;
            server = new Thread(Serve) { IsBackground = true, Name = "PixelMindBridge" };
            server.Start();
        }

        void OnDestroy()
        {
            running = false;
            Application.logMessageReceivedThreaded -= OnLog;
            try { listener?.Stop(); } catch (Exception) { /* already closed */ }
            if (instance == this) instance = null;
        }

        void Update()
        {
            var now = System.Diagnostics.Stopwatch.GetTimestamp();
            var last = Interlocked.Exchange(ref lastUpdateTicks, now);
            if (last != 0 && now - last > Interlocked.Read(ref longestGapTicks))
                Interlocked.Exchange(ref longestGapTicks, now - last);
            frame = Time.frameCount;
            scene = SceneManager.GetActiveScene().name;
            while (jobs.TryDequeue(out var job))
            {
                if (job.Cancelled) continue; // the agent gave up waiting (the game was frozen): do not act late
                try
                {
                    var routine = RunAsync(job);
                    if (routine != null) StartCoroutine(routine);
                    else job.Finish(Run(job.Cmd, job.Arg));
                }
                catch (Exception e)
                {
                    job.Finish(Error(e.GetType().Name + ": " + e.Message));
                }
            }
        }

        void OnLog(string message, string stack, LogType type)
        {
            if (type == LogType.Exception)
                logs.Enqueue("CRASH: unhandled exception: " + message + " | " + FirstLine(stack));
            else if (type == LogType.Error || type == LogType.Assert)
                logs.Enqueue("ERROR: " + message);
            while (logs.Count > 500) logs.TryDequeue(out _);
        }

        // ---- network (background threads) ---------------------------------------------------------------------

        void Serve()
        {
            var port = int.TryParse(Environment.GetEnvironmentVariable("PIXELMIND_BRIDGE_PORT"), out var p) ? p : DefaultPort;
            try
            {
                listener = new TcpListener(IPAddress.Loopback, port); // localhost only: never reachable from outside
                listener.Start();
                Debug.Log("PixelMind Bridge listening on 127.0.0.1:" + port);
            }
            catch (Exception e)
            {
                Debug.LogWarning("PixelMind Bridge could not open port " + port + ": " + e.Message);
                return;
            }
            while (running)
            {
                TcpClient client;
                try { client = listener.AcceptTcpClient(); }
                catch (Exception) { break; }
                new Thread(() => Handle(client)) { IsBackground = true, Name = "PixelMindBridge client" }.Start();
            }
        }

        void Handle(TcpClient client)
        {
            var utf8 = new UTF8Encoding(false);
            using (client)
            using (var stream = client.GetStream())
            using (var reader = new StreamReader(stream, utf8))
            using (var writer = new StreamWriter(stream, utf8) { AutoFlush = true, NewLine = "\n" })
            {
                try
                {
                    string line;
                    while (running && (line = reader.ReadLine()) != null)
                    {
                        line = line.Trim();
                        if (line.Length == 0) continue;
                        var space = line.IndexOf(' ');
                        var cmd = space < 0 ? line : line.Substring(0, space);
                        var arg = space < 0 ? "" : line.Substring(space + 1).Trim();
                        writer.WriteLine(Answer(cmd, arg));
                    }
                }
                catch (IOException) { /* agent disconnected */ }
                catch (ObjectDisposedException) { /* shutting down */ }
            }
        }

        string Answer(string cmd, string arg)
        {
            if (cmd == "ping")
                return "{\"ok\":true,\"frame\":" + frame + ",\"stalled_ms\":" + StalledMilliseconds() +
                       ",\"scene\":" + Json.Str(scene) + "}";
            if (cmd == "logs")
            {
                var lines = new List<string>();
                while (logs.TryDequeue(out var l)) lines.Add(l);
                return "{\"ok\":true,\"logs\":" + Json.Strs(lines) + "}";
            }
            var job = new Job { Cmd = cmd, Arg = arg };
            jobs.Enqueue(job);
            if (job.Done.Wait(MainThreadTimeoutMs)) return job.Reply;
            job.Cancelled = true;
            return Error("the game's main thread did not answer in " + MainThreadTimeoutMs / 1000 + " s (frozen)", "frozen");
        }

        // ---- commands (main thread) ---------------------------------------------------------------------------

        IEnumerator RunAsync(Job job)
        {
            switch (job.Cmd)
            {
                case "shot": return Shot(job);
                case "tap":
                {
                    var a = Floats(job.Arg);
                    var pos = FromTopLeft(a[0], a[1]);
                    if (job.Arg.EndsWith("events") || !UseInputSystem()) return null; // handled in Run
                    return InjectPointer(job, pos, pos, 0);
                }
                case "swipe":
                {
                    if (!UseInputSystem()) return null;
                    var a = Floats(job.Arg);
                    return InjectPointer(job, FromTopLeft(a[0], a[1]), FromTopLeft(a[2], a[3]), 6);
                }
                case "tap_path":
                {
                    if (!lastUi.TryGetValue(job.Arg, out var r)) return null; // Run reports the error
                    var pos = FromTopLeft(r.center.x, r.center.y);
                    var covered = CoveredBy(job.Arg, pos);
                    if (covered != null || !UseInputSystem()) return null;
                    return InjectPointer(job, pos, pos, 0);
                }
                case "back":
                    return UseInputSystem() ? InjectEscape(job) : null;
                default:
                    return null;
            }
        }

        string Run(string cmd, string arg)
        {
            switch (cmd)
            {
                case "info": return Info();
                case "ui": return Ui();
                case "state": return State();
                case "board": return Board();
                case "tap":
                {
                    var a = Floats(arg);
                    return EventTap(FromTopLeft(a[0], a[1]));
                }
                case "swipe":
                {
                    var a = Floats(arg);
                    var from = FromTopLeft(a[0], a[1]);
                    var to = FromTopLeft(a[2], a[3]);
                    return BoardSwipe(from, to) ?? EventSwipe(from, to);
                }
                case "tap_path": return TapPathFallback(arg);
                case "back": return BackByReflection();
                case "call": return Call(arg);
                case "restart":
                    SceneManager.LoadScene(0);
                    return "{\"ok\":true}";
                default:
                    return Error("unknown command '" + cmd + "'");
            }
        }

        string Info()
        {
            return "{\"ok\":true,\"width\":" + Screen.width + ",\"height\":" + Screen.height +
                   ",\"product\":" + Json.Str(Application.productName) + ",\"version\":" + Json.Str(Application.version) +
                   ",\"unity\":" + Json.Str(Application.unityVersion) + ",\"scene\":" + Json.Str(scene) +
                   ",\"input\":" + Json.Str(UseInputSystem() ? "input_system" : "event_system") + "}";
        }

        // ---- ui: what is on screen ------------------------------------------------------------------------------

        string Ui()
        {
            lastUi.Clear();
            var items = new List<string>();
            var texts = new List<string>();
            var screens = new SortedSet<string>();
            var screenRect = new Rect(0, 0, Screen.width, Screen.height);

#if PIXELMIND_UGUI
            var inButton = new HashSet<Graphic>();
            foreach (var s in FindObjectsByType<Selectable>(FindObjectsInactive.Exclude, FindObjectsSortMode.None))
            {
                if (!s.isActiveAndEnabled || !Drawn(s)) continue;
                var rect = ScreenRect((RectTransform)s.transform);
                if (rect.width < 2 || rect.height < 2 || !rect.Overlaps(screenRect)) continue;
                var label = "";
                foreach (var g in s.GetComponentsInChildren<Graphic>())
                {
                    var t = TextOf(g);
                    if (t == null) continue;
                    inButton.Add(g);
                    // The label is the first text the player can see. A text hidden behind an image (a toggle that
                    // slides over "On" to show "Off") still counts: alpha cannot tell, the ui has no depth test.
                    if (label.Length == 0 && t.Trim().Length > 0 && Shows(g)) label = t.Trim();
                }
                var path = PathOf(s.transform);
                lastUi[path] = rect;
                var covered = CoveredBy(path, FromTopLeft(rect.center.x, rect.center.y));
                items.Add(Element(path, "button", label.Length > 0 ? label : s.name, rect, s.IsInteractable(), covered));
            }
            foreach (var g in FindObjectsByType<Graphic>(FindObjectsInactive.Exclude, FindObjectsSortMode.None))
            {
                var t = TextOf(g);
                if (t == null || !g.isActiveAndEnabled || !Shows(g)) continue;
                t = t.Trim();
                if (t.Length == 0) continue;
                var rect = ScreenRect(g.rectTransform);
                // A closed panel scaled to zero has a box of no size, which Rect.Overlaps still lets through.
                if (rect.width < 1 || rect.height < 1 || !rect.Overlaps(screenRect)) continue;
                texts.Add(t);
                if (inButton.Contains(g)) continue;
                var path = PathOf(g.transform);
                lastUi[path] = rect;
                items.Add(Element(path, "text", t, rect, false, null));
            }
            foreach (var c in FindObjectsByType<Canvas>(FindObjectsInactive.Exclude, FindObjectsSortMode.None))
            {
                if (!c.isRootCanvas || !c.enabled) continue;
                foreach (Transform child in c.transform)
                    if (child.gameObject.activeInHierarchy) screens.Add(c.name + "/" + child.name);
            }
#endif

            foreach (var doc in FindObjectsByType<UIDocument>(FindObjectsInactive.Exclude, FindObjectsSortMode.None))
            {
                var root = doc.rootVisualElement;
                if (root == null || root.panel == null) continue;
                var scale = PanelScale(root);
                var index = 0;
                root.Query<VisualElement>().ForEach(ve =>
                {
                    index++;
                    if (!Shown(ve)) return;
                    var b = ve.worldBound;
                    var rect = new Rect(b.x * scale.x, b.y * scale.y, b.width * scale.x, b.height * scale.y);
                    if (rect.width < 2 || rect.height < 2 || !rect.Overlaps(screenRect)) return;
                    var path = "uitk:" + doc.name + "/" + (string.IsNullOrEmpty(ve.name) ? ve.GetType().Name + "#" + index : ve.name);
                    if (ve is UnityEngine.UIElements.Button button)
                    {
                        lastUi[path] = rect;
                        var picked = root.panel.Pick(b.center);
                        var covered = picked == null || picked == ve || ve.Contains(picked) ? null : NameOf(picked);
                        items.Add(Element(path, "button", button.text?.Trim().Length > 0 ? button.text.Trim() : ve.name,
                                          rect, ve.enabledInHierarchy, covered));
                        if (!string.IsNullOrWhiteSpace(button.text)) texts.Add(button.text.Trim());
                    }
                    else if (ve is TextElement te && !(ve.parent is UnityEngine.UIElements.Button) && !string.IsNullOrWhiteSpace(te.text))
                    {
                        lastUi[path] = rect;
                        texts.Add(te.text.Trim());
                        items.Add(Element(path, "text", te.text.Trim(), rect, false, null));
                    }
                    else if (!string.IsNullOrEmpty(ve.name) && ve.parent == root)
                    {
                        screens.Add("uitk:" + doc.name + "/" + ve.name);
                    }
                });
            }

            return "{\"ok\":true,\"width\":" + Screen.width + ",\"height\":" + Screen.height + ",\"scene\":" + Json.Str(scene) +
                   ",\"screens\":" + Json.Strs(screens) + ",\"texts\":" + Json.Strs(texts) +
                   ",\"elements\":[" + string.Join(",", items) + "]}";
        }

#if PIXELMIND_UGUI
        /// <summary>Visible to the player: its own alpha and the alpha it inherits from CanvasGroups above it
        /// (a panel faded out with a CanvasGroup keeps its texts active and opaque on their own).</summary>
        static bool Shows(Graphic g)
        {
            return Drawn(g) && g.canvasRenderer.GetInheritedAlpha() * g.color.a >= 0.05f;
        }

        /// <summary>Every Canvas above it is enabled. Games close a screen with Canvas.enabled = false
        /// (Gem-Match3's CanvasChangerButton): its objects stay active, but nothing of it is drawn or tapped.</summary>
        static bool Drawn(Component c)
        {
            foreach (var canvas in c.GetComponentsInParent<Canvas>())
                if (!canvas.enabled) return false;
            return true;
        }
#endif

        static string Element(string path, string kind, string label, Rect r, bool interactable, string coveredBy)
        {
            return "{\"path\":" + Json.Str(path) + ",\"kind\":" + Json.Str(kind) + ",\"label\":" + Json.Str(label) +
                   ",\"box\":[" + (int)r.xMin + "," + (int)r.yMin + "," + (int)r.xMax + "," + (int)r.yMax + "]" +
                   ",\"interactable\":" + Json.Bool(interactable) + ",\"covered_by\":" + (coveredBy == null ? "null" : Json.Str(coveredBy)) + "}";
        }

        /// <summary>Who would get a tap at this point instead of the element (null = the element itself).</summary>
        string CoveredBy(string path, Vector2 unityPos)
        {
#if PIXELMIND_UGUI
            if (path.StartsWith("uitk:")) return null;
            var hit = TopHit(unityPos);
            if (hit == null) return "nothing (not raycastable)";
            var hitPath = PathOf(hit.transform);
            return hitPath == path || hitPath.StartsWith(path + "/") ? null : hitPath;
#else
            return null;
#endif
        }

        // ---- state: the game's own numbers, by reflection -----------------------------------------------------

        // Engine and library components are not game state; the game's own scripts are (any namespace, any assembly).
        static readonly string[] EngineNamespaces = { "UnityEngine", "UnityEditor", "Unity.", "TMPro", "PixelMind", "Cinemachine", "DG.Tweening", "System", "Newtonsoft" };

        string State()
        {
            var seen = new HashSet<string>();
            var parts = new List<string>();
            const BindingFlags flags = BindingFlags.Instance | BindingFlags.Public | BindingFlags.NonPublic | BindingFlags.DeclaredOnly;
            foreach (var mb in FindObjectsByType<MonoBehaviour>(FindObjectsInactive.Exclude, FindObjectsSortMode.None))
            {
                if (mb == null || !mb.isActiveAndEnabled) continue;
                var type = mb.GetType();
                var ns = type.Namespace ?? "";
                if (EngineNamespaces.Any(x => ns.StartsWith(x)) || !seen.Add(type.Name)) continue;
                for (var t = type; t != null && t != typeof(MonoBehaviour); t = t.BaseType)
                {
                    foreach (var f in t.GetFields(flags))
                    {
                        if (f.Name.Contains("<")) continue; // compiler-made backing fields: the property is listed instead
                        if (IsDataObject(f.FieldType))
                        {
                            // Games keep the wallet in a plain save object (SaveManager._userData.coinAmount):
                            // open it one level deep, public fields only.
                            object data;
                            try { data = f.GetValue(mb); }
                            catch (Exception) { continue; }
                            if (data == null) continue;
                            foreach (var inner in f.FieldType.GetFields(BindingFlags.Instance | BindingFlags.Public))
                                Add(parts, type.Name + "." + f.Name + "." + inner.Name, () => inner.GetValue(data));
                            continue;
                        }
                        if (!f.IsPublic && f.GetCustomAttribute<SerializeField>() == null && !LooksLikeState(f.Name)) continue;
                        Add(parts, type.Name + "." + f.Name, () => f.GetValue(mb));
                    }
                    foreach (var pr in t.GetProperties(flags))
                    {
                        if (!pr.CanRead || pr.GetIndexParameters().Length > 0 || pr.GetMethod == null || !pr.GetMethod.IsPublic) continue;
                        Add(parts, type.Name + "." + pr.Name, () => pr.GetValue(mb));
                    }
                }
                if (parts.Count > 600) break;
            }
            return "{\"ok\":true,\"values\":{" + string.Join(",", parts) + "}}";
        }

        // A [Serializable] class or struct of the game itself: save data, not a component, a list or an engine type.
        static bool IsDataObject(Type t)
        {
            if (t.IsPrimitive || t.IsEnum || t.IsArray || t.IsGenericType || t == typeof(string)) return false;
            if (typeof(UnityEngine.Object).IsAssignableFrom(t) || !t.IsSerializable) return false;
            var ns = t.Namespace ?? "";
            return !EngineNamespaces.Any(x => ns.StartsWith(x));
        }

        static bool LooksLikeState(string name)
        {
            var n = name.TrimStart('_', 'm').ToLowerInvariant();
            return n.Contains("coin") || n.Contains("gold") || n.Contains("gem") || n.Contains("score") || n.Contains("move") ||
                   n.Contains("level") || n.Contains("life") || n.Contains("lives") || n.Contains("star") || n.Contains("count");
        }

        static void Add(List<string> parts, string key, Func<object> read)
        {
            object v;
            try { v = read(); }
            catch (Exception) { return; } // a getter that throws outside play is not state
            switch (v)
            {
                case null: return;
                case bool b: parts.Add(Json.Str(key) + ":" + Json.Bool(b)); return;
                case int _: case long _: case short _: case byte _: case uint _:
                    parts.Add(Json.Str(key) + ":" + Convert.ToInt64(v).ToString(CultureInfo.InvariantCulture)); return;
                case float f: if (!float.IsNaN(f) && !float.IsInfinity(f)) parts.Add(Json.Str(key) + ":" + Json.Num(f)); return;
                case double d: if (!double.IsNaN(d) && !double.IsInfinity(d)) parts.Add(Json.Str(key) + ":" + Json.Num((float)d)); return;
                case string s: if (s.Length <= 80) parts.Add(Json.Str(key) + ":" + Json.Str(s)); return;
                case Enum e: parts.Add(Json.Str(key) + ":" + Json.Str(e.ToString())); return;
            }
        }

        // ---- board ----------------------------------------------------------------------------------------------

        static IPixelMindBoard FindBoard()
        {
            foreach (var mb in FindObjectsByType<MonoBehaviour>(FindObjectsInactive.Exclude, FindObjectsSortMode.None))
                if (mb is IPixelMindBoard b && mb.isActiveAndEnabled) return b;
            return null;
        }

        // A swipe that starts on a board cell becomes a call to the game's move code, if the adapter offers one.
        static string BoardSwipe(Vector2 from, Vector2 to)
        {
            var board = FindBoard();
            if (!(board is IPixelMindSwipe swiper) || board.Rows == 0 || board.Cols == 0) return null;
            int best = -1;
            var bestD = float.MaxValue;
            for (var r = 0; r < board.Rows; r++)
            for (var c = 0; c < board.Cols; c++)
            {
                var d = (board.ScreenPosition(r, c) - from).sqrMagnitude;
                if (d < bestD) { bestD = d; best = r * board.Cols + c; }
            }
            var pitch = board.Cols > 1 ? (board.ScreenPosition(0, 1) - board.ScreenPosition(0, 0)).magnitude
                                       : (board.ScreenPosition(1, 0) - board.ScreenPosition(0, 0)).magnitude;
            if (best < 0 || bestD > pitch * pitch * 0.36f) return null; // not on the board
            var v = to - from;
            int dr = 0, dc = 0;
            if (Mathf.Abs(v.x) >= Mathf.Abs(v.y)) dc = v.x > 0 ? 1 : -1;
            else dr = v.y > 0 ? -1 : 1; // Unity y grows upward, rows grow downward
            var row = best / board.Cols;
            var col = best % board.Cols;
            var ok = swiper.Swipe(row, col, dr, dc);
            return "{\"ok\":" + Json.Bool(ok) + ",\"method\":\"board_api\",\"cell\":[" + row + "," + col + "],\"dir\":[" + dr + "," + dc + "]" +
                   (ok ? "" : ",\"error\":\"the game refused the move\"") + "}";
        }

        string Board()
        {
            var board = FindBoard();
            if (board == null) return "{\"ok\":true,\"board\":null}";
            var rows = new List<string>();
            var pos = new List<string>();
            for (var r = 0; r < board.Rows; r++)
            {
                var row = new List<string>();
                for (var c = 0; c < board.Cols; c++)
                {
                    var kind = board.KindAt(r, c);
                    row.Add(kind == null ? "null" : Json.Str(kind));
                    var p = board.ScreenPosition(r, c);
                    pos.Add("[" + (int)p.x + "," + (int)(Screen.height - p.y) + "]");
                }
                rows.Add("[" + string.Join(",", row) + "]");
            }
            return "{\"ok\":true,\"board\":{\"rows\":" + board.Rows + ",\"cols\":" + board.Cols +
                   ",\"accepts_input\":" + Json.Bool(board.AcceptsInput) + ",\"moves_left\":" + board.MovesLeft +
                   ",\"cells\":[" + string.Join(",", rows) + "],\"positions\":[" + string.Join(",", pos) + "]}}";
        }

        // ---- input: through the Input System, like a real finger -----------------------------------------------

        // PIXELMIND_INPUT=input_system fakes a finger through the Input System. It is opt-in: on the first real game
        // (Gem-Match3, 2026-12-19) injected touches froze the player and a second mouse lost to the real cursor.
        // The default sends uGUI pointer events and makes board moves through IPixelMindSwipe.
        static readonly bool InputSystemMode = Environment.GetEnvironmentVariable("PIXELMIND_INPUT") == "input_system";

        static bool UseInputSystem()
        {
#if PIXELMIND_INPUT_SYSTEM && ENABLE_INPUT_SYSTEM
            return InputSystemMode;
#else
            return false;
#endif
        }

#if PIXELMIND_INPUT_SYSTEM && ENABLE_INPUT_SYSTEM
        Keyboard virtualKeyboard;
        Touchscreen virtualTouch;
        int touchId;

        void QueueTouch(int id, UnityEngine.InputSystem.TouchPhase phase, Vector2 pos, Vector2 delta)
        {
            if (virtualTouch == null || !virtualTouch.added) virtualTouch = InputSystem.AddDevice<Touchscreen>("PixelMindTouch");
            InputSystem.QueueStateEvent(virtualTouch, new TouchState { touchId = id, phase = phase, position = pos, delta = delta, pressure = 1f });
        }
#endif

        // Many games process input in FixedUpdate (InputSettings.updateMode); one rendered frame between press and
        // release can fall inside a single physics step and the click is lost. Real time between events avoids that.
        static WaitForSecondsRealtime Gap() => new WaitForSecondsRealtime(0.04f);

        IEnumerator InjectPointer(Job job, Vector2 from, Vector2 to, int moveFrames)
        {
            var target = Describe(from);
#if PIXELMIND_INPUT_SYSTEM && ENABLE_INPUT_SYSTEM
            // A finger on a virtual touchscreen: mobile games bind touch, and a desktop has no real touchscreen to
            // fight with (a second mouse loses to the real cursor, which reports its own position every frame).
            var id = ++touchId;
            QueueTouch(id, UnityEngine.InputSystem.TouchPhase.Began, from, Vector2.zero);
            yield return Gap();
            yield return Gap();
            var last = from;
            for (var i = 1; i <= moveFrames; i++)
            {
                var p = Vector2.Lerp(from, to, i / (float)moveFrames);
                QueueTouch(id, UnityEngine.InputSystem.TouchPhase.Moved, p, p - last);
                last = p;
                yield return Gap();
            }
            QueueTouch(id, UnityEngine.InputSystem.TouchPhase.Ended, to, Vector2.zero);
            yield return Gap();
            yield return Gap();
#else
            yield return null;
#endif
            job.Finish("{\"ok\":true,\"method\":\"input_system\",\"hit\":" + target + "}");
        }

        IEnumerator InjectEscape(Job job)
        {
#if PIXELMIND_INPUT_SYSTEM && ENABLE_INPUT_SYSTEM
            if (virtualKeyboard == null || !virtualKeyboard.added) virtualKeyboard = InputSystem.AddDevice<Keyboard>("PixelMindKeys");
            InputSystem.QueueStateEvent(virtualKeyboard, new KeyboardState(Key.Escape));
            yield return null;
            yield return null;
            InputSystem.QueueStateEvent(virtualKeyboard, new KeyboardState());
            yield return Gap();
#else
            yield return Gap();
#endif
            job.Finish("{\"ok\":true,\"method\":\"input_system\"}");
        }

        // ---- input fallback: EventSystem events (games still on the old Input Manager) ------------------------

        string EventTap(Vector2 pos)
        {
#if PIXELMIND_UGUI
            var es = EventSystem.current;
            if (es == null) return Error("no EventSystem in the scene");
            var data = new PointerEventData(es) { position = pos, pressPosition = pos, button = PointerEventData.InputButton.Left, clickCount = 1 };
            var hits = Raycast(es, data);
            if (hits.Count == 0) return "{\"ok\":true,\"method\":\"event_system\",\"hit\":null}";
            var target = hits[0].gameObject;
            data.pointerCurrentRaycast = data.pointerPressRaycast = hits[0];
            var pressed = ExecuteEvents.ExecuteHierarchy(target, data, ExecuteEvents.pointerDownHandler);
            var clicker = ExecuteEvents.GetEventHandler<IPointerClickHandler>(target);
            data.pointerPress = pressed != null ? pressed : clicker;
            data.rawPointerPress = target;
            if (data.pointerPress != null) ExecuteEvents.Execute(data.pointerPress, data, ExecuteEvents.pointerUpHandler);
            if (clicker != null && (pressed == null || pressed == clicker)) ExecuteEvents.Execute(clicker, data, ExecuteEvents.pointerClickHandler);
            return "{\"ok\":true,\"method\":\"event_system\",\"hit\":" + Json.Str(PathOf(target.transform)) + "}";
#else
            return Error("no uGUI and no Input System: cannot send input");
#endif
        }

        string EventSwipe(Vector2 from, Vector2 to)
        {
#if PIXELMIND_UGUI
            var es = EventSystem.current;
            if (es == null) return Error("no EventSystem in the scene");
            var data = new PointerEventData(es) { position = from, pressPosition = from, button = PointerEventData.InputButton.Left };
            var hits = Raycast(es, data);
            if (hits.Count == 0) return "{\"ok\":true,\"method\":\"event_system\",\"hit\":null}";
            var target = hits[0].gameObject;
            data.pointerCurrentRaycast = data.pointerPressRaycast = hits[0];
            var pressed = ExecuteEvents.ExecuteHierarchy(target, data, ExecuteEvents.pointerDownHandler);
            var drag = ExecuteEvents.GetEventHandler<IDragHandler>(target);
            data.pointerPress = pressed;
            data.pointerDrag = drag;
            if (drag != null)
            {
                ExecuteEvents.Execute(drag, data, ExecuteEvents.initializePotentialDrag);
                ExecuteEvents.Execute(drag, data, ExecuteEvents.beginDragHandler);
            }
            data.position = to;
            data.delta = to - from;
            data.dragging = drag != null;
            if (drag != null) ExecuteEvents.Execute(drag, data, ExecuteEvents.dragHandler);
            if (pressed != null) ExecuteEvents.Execute(pressed, data, ExecuteEvents.pointerUpHandler);
            if (drag != null) ExecuteEvents.Execute(drag, data, ExecuteEvents.endDragHandler);
            return "{\"ok\":true,\"method\":\"event_system\",\"hit\":" + Json.Str(PathOf(target.transform)) + "}";
#else
            return Error("no uGUI and no Input System: cannot send input");
#endif
        }

        string TapPathFallback(string path)
        {
            if (!lastUi.TryGetValue(path, out var r)) return Error("no element '" + path + "' in the last ui reply", "unknown_path");
            var pos = FromTopLeft(r.center.x, r.center.y);
            var covered = CoveredBy(path, pos);
            if (covered != null) return "{\"ok\":false,\"error\":\"covered\",\"covered_by\":" + Json.Str(covered) + "}";
            return EventTap(pos);
        }

        string BackByReflection()
        {
            // No Input System: call a back handler by name, the way a studio's own test hook would.
            string[] names = { "OnBackPressed", "OnBack", "Back", "GoBack" };
            foreach (var mb in FindObjectsByType<MonoBehaviour>(FindObjectsInactive.Exclude, FindObjectsSortMode.None))
            {
                foreach (var n in names)
                {
                    var m = mb.GetType().GetMethod(n, BindingFlags.Instance | BindingFlags.Public | BindingFlags.NonPublic, null, Type.EmptyTypes, null);
                    if (m == null) continue;
                    m.Invoke(mb, null);
                    return "{\"ok\":true,\"method\":\"reflection\",\"called\":" + Json.Str(mb.GetType().Name + "." + n) + "}";
                }
            }
            return "{\"ok\":true,\"method\":\"none\",\"called\":null}";
        }

        string Call(string arg)
        {
            var dot = arg.LastIndexOf('.');
            if (dot <= 0) return Error("use: call Type.Method");
            var typeName = arg.Substring(0, dot);
            var method = arg.Substring(dot + 1);
            foreach (var mb in FindObjectsByType<MonoBehaviour>(FindObjectsInactive.Exclude, FindObjectsSortMode.None))
            {
                if (mb.GetType().Name != typeName) continue;
                var m = mb.GetType().GetMethod(method, BindingFlags.Instance | BindingFlags.Public | BindingFlags.NonPublic, null, Type.EmptyTypes, null);
                if (m == null) return Error(typeName + " has no method " + method + "() without parameters");
                var result = m.Invoke(mb, null);
                return "{\"ok\":true,\"method\":\"reflection\",\"result\":" + (result == null ? "null" : Json.Str(result.ToString())) + "}";
            }
            return Error("no active component of type " + typeName);
        }

        // ---- screenshot -----------------------------------------------------------------------------------------

        IEnumerator Shot(Job job)
        {
            yield return new WaitForEndOfFrame();
            if (job.Cancelled) yield break;
            Texture2D tex = null;
            try
            {
                tex = ScreenCapture.CaptureScreenshotAsTexture();
                var jpg = tex.EncodeToJPG(90); // 75 left blocks around small text, and the console shows this picture enlarged
                job.Finish("{\"ok\":true,\"width\":" + tex.width + ",\"height\":" + tex.height + ",\"jpg\":\"" + Convert.ToBase64String(jpg) + "\"}");
            }
            catch (Exception e)
            {
                job.Finish(Error("screenshot failed: " + e.Message));
            }
            finally
            {
                if (tex != null) Destroy(tex);
            }
        }

        // ---- helpers --------------------------------------------------------------------------------------------

        /// <summary>What a tap at this Unity screen point would land on, as JSON (for the agent's log).</summary>
        string Describe(Vector2 pos)
        {
#if PIXELMIND_UGUI
            var hit = TopHit(pos);
            if (hit != null) return Json.Str(PathOf(hit.transform));
#endif
            var cam = Camera.main;
            if (cam != null)
            {
                var col = Physics2D.OverlapPoint(cam.ScreenToWorldPoint(pos));
                if (col != null) return Json.Str(PathOf(col.transform));
            }
            return "null";
        }

#if PIXELMIND_UGUI
        static GameObject TopHit(Vector2 pos)
        {
            var es = EventSystem.current;
            if (es == null) return null;
            var hits = Raycast(es, new PointerEventData(es) { position = pos });
            return hits.Count > 0 ? hits[0].gameObject : null;
        }

        static List<RaycastResult> Raycast(EventSystem es, PointerEventData data)
        {
            var hits = new List<RaycastResult>();
            es.RaycastAll(data, hits);
            return hits;
        }

        static Rect ScreenRect(RectTransform rt)
        {
            var corners = new Vector3[4];
            rt.GetWorldCorners(corners);
            var canvas = rt.GetComponentInParent<Canvas>();
            var cam = canvas == null || canvas.renderMode == RenderMode.ScreenSpaceOverlay ? null : canvas.worldCamera;
            var min = new Vector2(float.MaxValue, float.MaxValue);
            var max = new Vector2(float.MinValue, float.MinValue);
            foreach (var c in corners)
            {
                var p = RectTransformUtility.WorldToScreenPoint(cam, c);
                min = Vector2.Min(min, p);
                max = Vector2.Max(max, p);
            }
            return Rect.MinMaxRect(min.x, Screen.height - max.y, max.x, Screen.height - min.y); // top-left origin
        }

        /// <summary>The text of uGUI Text or TextMeshProUGUI (read by reflection, so TMP is not a dependency).</summary>
        static string TextOf(Graphic g)
        {
            if (g is Text t) return t.text;
            var type = g.GetType();
            for (var tt = type; tt != null; tt = tt.BaseType)
                if (tt.Name == "TMP_Text") return type.GetProperty("text")?.GetValue(g) as string;
            return null;
        }
#endif

        static Vector2 PanelScale(VisualElement root)
        {
            var w = root.panel.visualTree.layout.width;
            var h = root.panel.visualTree.layout.height;
            return new Vector2(w > 0 ? Screen.width / w : 1f, h > 0 ? Screen.height / h : 1f);
        }

        static bool Shown(VisualElement ve)
        {
            for (var e = ve; e != null; e = e.parent)
            {
                var s = e.resolvedStyle;
                if (s.display == DisplayStyle.None || s.visibility == Visibility.Hidden || s.opacity < 0.05f) return false;
            }
            return true;
        }

        static string NameOf(VisualElement ve) => string.IsNullOrEmpty(ve.name) ? ve.GetType().Name : ve.name;

        static Vector2 FromTopLeft(float x, float y) => new Vector2(x, Screen.height - y);

        static string PathOf(Transform t)
        {
            var parts = new List<string>();
            for (; t != null; t = t.parent) parts.Add(t.name);
            parts.Reverse();
            return string.Join("/", parts);
        }

        static float[] Floats(string arg)
        {
            return arg.Split(new[] { ' ' }, StringSplitOptions.RemoveEmptyEntries)
                      .Where(s => s != "events")
                      .Select(s => float.Parse(s, CultureInfo.InvariantCulture)).ToArray();
        }

        // The longest time the main thread did not run since the last ping, in milliseconds. A stall that is
        // still going on counts up to now. `ping` is answered from the socket thread, so a hung game still tells.
        long StalledMilliseconds()
        {
            var last = Interlocked.Read(ref lastUpdateTicks);
            var current = last == 0 ? 0 : System.Diagnostics.Stopwatch.GetTimestamp() - last;
            var longest = Math.Max(Interlocked.Exchange(ref longestGapTicks, 0), current);
            return longest * 1000 / System.Diagnostics.Stopwatch.Frequency;
        }

        // The stack frame to show: the first one in the game's own code. An exception thrown from inside the
        // engine (a destroyed object) starts with engine frames that say nothing about the game.
        static string FirstLine(string s)
        {
            if (string.IsNullOrEmpty(s)) return "";
            var lines = s.Split('\n');
            foreach (var line in lines)
                if (line.Length > 0 && !line.StartsWith("UnityEngine.") && !line.StartsWith("System.")) return line;
            return lines[0];
        }

        static string Error(string message, string code = "error")
        {
            return "{\"ok\":false,\"code\":" + Json.Str(code) + ",\"error\":" + Json.Str(message) + "}";
        }
    }

    static class Json
    {
        public static string Str(string s)
        {
            if (s == null) return "null";
            var sb = new StringBuilder(s.Length + 2);
            sb.Append('"');
            foreach (var ch in s)
            {
                switch (ch)
                {
                    case '"': sb.Append("\\\""); break;
                    case '\\': sb.Append("\\\\"); break;
                    case '\n': sb.Append("\\n"); break;
                    case '\r': sb.Append("\\r"); break;
                    case '\t': sb.Append("\\t"); break;
                    default:
                        if (ch < ' ') sb.Append("\\u").Append(((int)ch).ToString("x4"));
                        else sb.Append(ch);
                        break;
                }
            }
            return sb.Append('"').ToString();
        }

        public static string Strs(IEnumerable<string> items) => "[" + string.Join(",", items.Select(Str)) + "]";
        public static string Bool(bool b) => b ? "true" : "false";
        public static string Num(float f) => f.ToString("0.####", CultureInfo.InvariantCulture);
    }
}
