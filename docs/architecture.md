# PixelMind architecture: plugins and a guard chain

## Why not full ports and adapters

Hexagonal architecture asks for a port (interface) and an adapter for every outside dependency. With a
small team and ~3k lines, that is mostly ceremony: interfaces with one implementation, wiring code, and a
core that is hard to read because every call goes through an indirection. What the project actually
needs is narrower:

1. **New games and genres without touching the loop.** → game plugins with a registry.
2. **Hard safety rules that cannot be bypassed** (no spending, no other apps, no lost lives). → one guard
   chain that only removes actions.
3. **Swappable "brains"** (solver, Jev, Qwen-VL, later a learned policy). → the existing decider layers.
4. **Outside knowledge** (Dream's help centers). → a knowledge source with adapters.

So the agent is a fixed loop plus four plugin points. Interfaces exist only where there are already two
or more implementations or a clear second one coming.

## The loop (`agent.py`)

```
screenshot → perception → oracles (bugs)
                       → game.look      : level? legal moves?
                       → guards.allow   : remove unsafe actions / guards.stop: end the run
                       → game.play      : the game's own solver (match-3 board), or
                       → decider        : Jev, escalating to Qwen-VL (+ help-center notes)
                       → device.act     → guards.after (learn from the result)
```

## Plugin points

| Point | Module | Built in | Add one by |
|---|---|---|---|
| Game | `game/` | `generic` (menus, `prefer` buttons), `match3` (board solver) | `@register("name")` class, or a `pixelmind.games` entry point in another package |
| Guard | `guards.py` | `OtherApps`, `TopStrip`, `LevelOnlyMoves`, `NoEffect`, `StopOn` (+ real-money list in perception) | subclass `Guard`, add in `make_guards` |
| Decider | `decision/` | solver, Jev, Qwen-VL, hierarchical, random | subclass `Decider` |
| Device | `device/` | Android, iOS (WebDriverAgent), Unity Bridge | subclass `Device` |
| Knowledge | `knowledge/` | Helpshift help center (cached), local Markdown files | class with `load() -> list[Doc]` |
| Oracle | `oracles/` | crash, freeze, soft lock, visual, VLM | subclass `Oracle` |

A profile (YAML) picks them: `game: match3`, `device.type: ios`, `knowledge: [...]`, `stop_on: [...]`.

Guards only ever take actions away, so a new guard can make the agent more careful, never less, and the
order of plugins cannot open a hole. Real devices always get the privacy and spending guards.
