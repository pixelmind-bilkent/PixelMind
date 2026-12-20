"""Command line entry point.

    pixelmind ui                                    # web console: start tests, watch live, past runs
    pixelmind demo                                  # presentation demo: runs and opens report.html
    pixelmind run profiles/fakegame.yaml            # one test run
    pixelmind run profiles/fakegame.yaml --strategy random
    pixelmind bench-fake --strategies heuristic random   # mini RQ1: bug recall on the fake game
    pixelmind bench-unity profiles/gemmatch3-bugs.yaml   # recall and false alarms on the Unity test game
    pixelmind testgen generate ~/Developer/GemMatch3 --out testcases.json   # WP2: cases from the C# code
    pixelmind testgen run testcases.json --profile profiles/gemmatch3.yaml
    pixelmind bench-perception profiles/gemmatch3.yaml   # OCR perception against the Bridge's ground truth
"""

from __future__ import annotations

import argparse
import logging
import os
import sys
from pathlib import Path

from .config import Invariant, Profile

# bug -> oracles that count as catching it (ground truth for the fake game)
FAKE_GROUND_TRUTH = {
    "crash_level2": {"crash"},
    "freeze_shop": {"freeze", "crash"},  # an ANR is also a correct catch
    "softlock_settings": {"soft_lock"},
    "missing_texture": {"rendering"},
    "free_purchase": {"invariant"},
}


def _load_dotenv() -> None:
    env = Path(".env")
    if env.exists():
        for line in env.read_text().splitlines():
            if "=" in line and not line.lstrip().startswith("#"):
                k, v = line.split("=", 1)
                os.environ.setdefault(k.strip(), v.strip())


def cmd_run(args: argparse.Namespace) -> int:
    from .agent import Agent

    profile = Profile.load(args.profile)
    if args.strategy:
        profile.decision.strategy = args.strategy
    if args.steps:
        profile.budget.max_steps = args.steps
    result = Agent(profile).run()
    s = result.summary
    print(f"\nRun folder: {result.dir}")
    print(f"steps={s['steps']} screens={s['screens']} findings={s['findings']} "
          f"escalation={s['escalation_rate']:.1%} cost=${s['cost_usd']['total']:.4f} stop='{s['stop_reason']}'")
    for f in result.findings:
        print(f"  [{f.severity}] {f.oracle}: {f.title} (step {f.step})")
    return 1 if any(not f.needs_review for f in result.findings) else 0


def cmd_demo(args: argparse.Namespace) -> int:
    """One command for the presentation: run the demo profile and open the visual report."""
    import webbrowser

    from .agent import Agent

    profile = Profile.load(args.profile)
    if not os.environ.get("OPENROUTER_API_KEY") and profile.decision.strategy != "random":
        print("No OPENROUTER_API_KEY: using the offline heuristic decision layer.", flush=True)
        profile.decision.strategy = "heuristic"
    logging.getLogger("pixelmind").setLevel(logging.INFO)  # show progress and findings while it runs
    print(f"Running '{profile.name}' ({profile.budget.max_steps} steps, ~2 min)...", flush=True)
    result = Agent(profile).run()
    report = Path(result.dir, "report.html").resolve()
    s = result.summary
    print(f"{s['findings']} bugs, {s['screens']} screens, {s['steps']} steps, ${s['cost_usd']['total']:.4f}")
    print(f"Report: {report}")
    if not args.no_open:
        webbrowser.open(report.as_uri())
    return 0


def cmd_ui(args: argparse.Namespace) -> int:
    """Web console: start tests and watch the agent play, in the browser."""
    import threading
    import webbrowser

    import uvicorn

    from .server import app

    url = f"http://127.0.0.1:{args.port}"
    print(f"PixelMind console: {url}  (Ctrl+C to quit)", flush=True)
    if not args.no_open:
        threading.Timer(1.0, webbrowser.open, [url]).start()
    uvicorn.run(app, host="127.0.0.1", port=args.port, log_level="warning")
    return 0


def cmd_bench_fake(args: argparse.Namespace) -> int:
    from .agent import Agent
    from .perception import Perception

    perception = Perception()  # load OCR once, share it (perception is stateless)
    invariants = [Invariant(name="purchase_costs_coins", after_action="BUY",
                            expr="after.coins < before.coins or before.coins < 30")]
    cases = [*FAKE_GROUND_TRUTH, None]  # None = clean build, measures false alarms
    print(f"{'strategy':<12} {'bug':<20} {'caught':<7} {'step':>5}  other findings")
    totals: dict[str, list[int]] = {}
    for strategy in args.strategies:
        hit = false_alarms = 0
        for bug in cases:
            profile = Profile(name=f"bench-{strategy}-{bug or 'clean'}", modes=["exploratory"],
                              invariants=invariants, output_dir=args.out)
            profile.device.type, profile.device.bugs, profile.device.settle_seconds = "fake", [bug] if bug else [], 0
            profile.decision.strategy, profile.decision.seed = strategy, args.seed
            profile.budget.max_steps = args.steps
            res = Agent(profile, perception=perception).run()
            expected = FAKE_GROUND_TRUTH.get(bug, set())
            caught = [f for f in res.findings if f.oracle in expected]
            others = [f"{f.oracle}:{f.title}" for f in res.findings if f.oracle not in expected and not f.needs_review]
            hit += bool(caught)
            false_alarms += len(others)
            first = min((f.step for f in caught), default=None)
            print(f"{strategy:<12} {bug or '(clean)':<20} {'yes' if caught else ('-' if bug is None else 'NO'):<7} "
                  f"{first if first is not None else '':>5}  {', '.join(others)}")
        totals[strategy] = [hit, false_alarms]
    print()
    table = ["| strategy | bugs caught | false alarms |", "|---|---|---|"]
    for strategy, (hit, fa) in totals.items():
        print(f"{strategy:<12} recall {hit}/{len(FAKE_GROUND_TRUTH)}  false alarms {fa}")
        table.append(f"| {strategy} | {hit}/{len(FAKE_GROUND_TRUTH)} | {fa} |")
    Path(args.out).mkdir(parents=True, exist_ok=True)
    Path(args.out, "benchmark.md").write_text(
        f"# Fake-game benchmark ({args.steps} steps per run, seed {args.seed})\n\n" + "\n".join(table) + "\n")
    return 0


def cmd_bench_unity(args: argparse.Namespace) -> int:
    """Each injected bug alone and the clean build, PixelMind next to a random tapper, several seeds."""
    from . import bench

    profile = Profile.load(args.profile)
    if profile.device.type != "unity":
        print("bench-unity needs a profile with device.type: unity.")
        return 2
    if not profile.device.app:
        print("bench-unity needs device.app (a desktop build): each run starts the game again with one bug "
              "switched on, which a game running in the Unity Editor cannot do.")
        return 2
    if not profile.ground_truth:
        print(f"{args.profile} has no ground_truth (bug id -> oracles that should catch it), so there is "
              "nothing to measure against.")
        return 2
    bugs = list(profile.ground_truth) if args.bugs == "all" else [b for b in args.bugs.split(",") if b]
    unknown = [b for b in bugs if b not in profile.ground_truth]
    if unknown:
        print(f"No ground truth for: {', '.join(unknown)}. Known bugs: {', '.join(profile.ground_truth)}.")
        return 2
    runs = bench.run_benchmark(profile, bugs, args.strategies, args.seeds, args.steps, args.out)
    path = bench.write_results(profile, runs, bugs, args.seeds, args.steps, args.out)
    print(f"\n{path.read_text()}\nTable: {path}")
    return 0


def cmd_bench_perception(args: argparse.Namespace) -> int:
    """Frames of a Unity game scored twice: what OCR reads, against what the Bridge says is there."""
    import time as _time

    from .perception import compare

    if args.frames:
        folder = Path(args.frames).expanduser()
    else:
        profile = Profile.load(args.profile)
        if profile.device.type != "unity" or not profile.device.app:
            print("bench-perception needs a Unity profile with device.app (a desktop build), or --frames.")
            return 2
        from .device import make_device

        folder = Path(args.out) / _time.strftime("perception-%Y%m%d-%H%M%S")
        device = make_device(profile.device)
        try:
            saved = compare.collect(device, folder)
        finally:
            device.close()
        print(f"{saved} frames -> {folder}")
    _, rows = compare.measure(folder)
    print(compare.table(rows))
    print(f"\nScores per frame: {folder / 'scores.json'}")
    return 0


def cmd_testgen(args: argparse.Namespace) -> int:
    """WP2: test cases from the game's C# code, run through the PixelMind Bridge."""
    import json

    from . import testgen

    if args.tg == "extract":
        summary = testgen.scan_project(args.project)
        text = json.dumps(summary.to_prompt() if args.compact else summary.to_dict(), indent=2)
        if args.out:
            Path(args.out).write_text(text + "\n")
            print(f"{summary.files} C# files, {len(summary.buttons)} buttons, {len(summary.counters)} counters, "
                  f"{len(summary.events)} events -> {args.out}")
        else:
            print(text)
        return 0
    if args.tg == "generate":
        summary = testgen.scan_project(args.project)
        level_path = [p.strip() for p in args.level_path.split(",") if p.strip()]
        if args.offline:
            cases = testgen.generate_offline(summary, args.n, level_path=level_path)
            info = {"model": "offline rules", "cost_usd": 0}
        else:
            cases, info = testgen.generate_llm(summary, args.n, model=args.model, level_path=level_path)
        Path(args.out).write_text(json.dumps(cases, indent=2, ensure_ascii=False) + "\n")
        print(f"{len(cases)} test cases -> {args.out} ({info['model']}, ${info['cost_usd']})")
        for err in info.get("dropped", [])[:10]:
            print(f"  dropped: {err}")
        return 0 if cases else 1
    # run
    from .device.unity import UnityBridgeDevice

    cases, errors = testgen.validate_cases(json.loads(Path(args.cases).read_text()))
    for err in errors:
        print(f"  skipped: {err}")
    port, app, bugs, settle = 8790, None, [], 0.4
    if args.profile:
        p = Profile.load(args.profile)
        port, app, bugs, settle = p.device.bridge_port, p.device.app, p.device.bugs, p.device.settle_seconds
    if args.port:
        port = args.port
    if args.bugs is not None:
        bugs = [b for b in args.bugs.split(",") if b]
    if args.only:
        cases = [c for c in cases if c["id"] in args.only]
    device = UnityBridgeDevice(port=port, app=app, bugs=bugs)
    logging.getLogger("pixelmind").setLevel(logging.INFO)
    try:
        device.start_app()
        out, results = testgen.run_cases(device, cases, out_root=args.out, settle_s=settle)
    finally:
        device.close()
    passed = sum(r.status == "pass" for r in results)
    blocked = sum(r.status == "blocked" for r in results)
    print(f"\n{passed}/{len(results)} passed, {blocked} blocked. Report: {out / 'report.md'}")
    for r in results:
        if r.status != "pass":
            print(f"  [{r.status}] {r.id}: {r.reason}")
    return 0 if passed + blocked == len(results) else 1


def main(argv: list[str] | None = None) -> int:
    _load_dotenv()
    parser = argparse.ArgumentParser(prog="pixelmind")
    parser.add_argument("-v", "--verbose", action="store_true")
    sub = parser.add_subparsers(dest="cmd", required=True)

    run = sub.add_parser("run", help="run a test profile")
    run.add_argument("profile")
    run.add_argument("--strategy", choices=["hierarchical", "fast_only", "vlm_every_step", "heuristic", "random"])
    run.add_argument("--steps", type=int)
    run.set_defaults(func=cmd_run)

    ui = sub.add_parser("ui", help="open the web console")
    ui.add_argument("--port", type=int, default=8765)
    ui.add_argument("--no-open", action="store_true")
    ui.set_defaults(func=cmd_ui)

    demo = sub.add_parser("demo", help="run the demo profile and open the visual report")
    demo.add_argument("profile", nargs="?", default="profiles/demo.yaml")
    demo.add_argument("--no-open", action="store_true")
    demo.set_defaults(func=cmd_demo)

    bench = sub.add_parser("bench-fake", help="bug recall on the fake game for some strategies")
    bench.add_argument("--strategies", nargs="+", default=["heuristic", "random"])
    bench.add_argument("--steps", type=int, default=120)
    bench.add_argument("--seed", type=int, default=0)
    bench.add_argument("--out", default="runs/bench")
    bench.set_defaults(func=cmd_bench_fake)

    bu = sub.add_parser("bench-unity", help="recall and false alarms on a Unity test game with injected bugs")
    bu.add_argument("profile", help="a Unity profile with ground_truth, e.g. profiles/gemmatch3-bugs.yaml")
    bu.add_argument("--bugs", default="all", help="'all' (every bug in ground_truth) or ids separated by commas")
    bu.add_argument("--seeds", type=int, default=3)
    bu.add_argument("--steps", type=int, default=200)
    bu.add_argument("--strategies", nargs="+", default=["heuristic", "random"],
                    choices=["hierarchical", "fast_only", "vlm_every_step", "heuristic", "random"])
    bu.add_argument("--out", default="runs/bench-unity")
    bu.set_defaults(func=cmd_bench_unity)

    bp = sub.add_parser("bench-perception", help="OCR perception against the Bridge's ground truth")
    bp.add_argument("profile", nargs="?", default="profiles/gemmatch3.yaml")
    bp.add_argument("--frames", help="score saved frames again (a folder from an earlier run), no game needed")
    bp.add_argument("--out", default="runs")
    bp.set_defaults(func=cmd_bench_perception)

    tg = sub.add_parser("testgen", help="test cases from the game's C# code (WP2)")
    tgs = tg.add_subparsers(dest="tg", required=True)
    ex = tgs.add_parser("extract", help="list buttons, handlers, events and counters found in the C# code")
    ex.add_argument("project", help="Unity project folder (the one with Assets/)")
    ex.add_argument("--out")
    ex.add_argument("--compact", action="store_true", help="only what the LLM sees")
    gen = tgs.add_parser("generate", help="write test cases (docs/testcase.schema.json)")
    gen.add_argument("project")
    gen.add_argument("--out", default="testcases.json")
    gen.add_argument("-n", type=int, default=10)
    gen.add_argument("--model", default="qwen/qwen3-vl-30b-a3b-instruct")
    gen.add_argument("--offline", action="store_true", help="rule-based, no OpenRouter key needed")
    gen.add_argument("--level-path", default="Play",
                     help="buttons that open a level from the first screen, comma-separated")
    tr = tgs.add_parser("run", help="run test cases through the PixelMind Bridge")
    tr.add_argument("cases")
    tr.add_argument("--profile", help="take port, app and bugs from a profile, e.g. profiles/gemmatch3.yaml")
    tr.add_argument("--port", type=int)
    tr.add_argument("--bugs", help="comma-separated injected bugs (PIXELMIND_BUGS); overrides the profile")
    tr.add_argument("--only", nargs="+", help="case ids to run")
    tr.add_argument("--out", default="runs")
    tg.set_defaults(func=cmd_testgen)

    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.WARNING, format="%(message)s")
    if args.verbose:
        logging.getLogger().setLevel(logging.INFO)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
