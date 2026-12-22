# Critical Grid

Critical Grid is a minimalist grid-based tower defense prototype built in Python.

The current goal is not to build a full commercial game. Instead, this project starts with a clear, runnable, object-oriented core so the game rules can be learned, tested, and expanded step by step.

## Developer Orientation

The runtime has one authoritative state object: `GameState`. The normal data
flow is:

```text
main.py / gui/gui.py
  -> LevelDefinition / demo wrappers   TOML map, waves and starting resources
  -> GameState
     -> GridMap / Position       map and coordinate rules
     -> Building / Enemy         mutable domain entities
     -> PowerGrid                 connection and efficiency calculation
     -> WaveRunner                enemy spawn schedule
     -> snapshot()                read-only presentation contract
  -> TextRenderer / GUI          presentation consumers
```

The demo level is defined by `levels/demo.toml`. `grid_td/levels.py` parses
and validates that document, and `GameState.from_level()` uses its map, wave
schedule, starting gold, and starting core health. The older
`create_demo_map()` and `create_demo_waves()` helpers remain as compatibility
wrappers around the same file.

`GameState.step(seconds)` is the simulation boundary. Public calls may use any
finite duration; the core splits them into fixed `0.05`-second logical slices
(plus an exact remainder) so large frames match repeated small frames. Each
slice spawns due enemies and assigns their paths, recalculates power, lets
connected towers attack, advances enemies, then resolves breach attacks and
saboteur attacks on power plants and nodes. Wave settlement is separate:
`end_wave()` applies
mine income, debt interest, and repair costs. Settlement clamps gold at zero and
capitalizes any unpaid mandatory costs as debt. `start_next_wave()` creates the
next spawn runner.

Presentation layers should read through `GameState.snapshot()` rather than
accessing mutable state lists and counters directly. The snapshot contains a
status object plus a row-major board of cell snapshots, so both text and GUI
frontends can render the same source of truth. `snapshot().events` (also
`GameState.events`) exposes immutable events for the latest `step()` call.

The current Python prototype is intentionally smaller than
`GAME_DESIGN.md`: the power grid propagates through the core, power plants and
power nodes using a six-world-unit coverage radius; ordinary buildings do not
relay power. Connected consumers now use per-building HIGH/MEDIUM/LOW power
priorities, with shortages allocated from high to low tiers. Every building has mutable health, condition-based efficiency,
and gold-funded repair. Saboteurs now seek power plants first, then nodes, and
switch to higher-priority facilities that enter attack range. Enemies use
per-enemy open-ground pathfinding with buildings as blockers, automatic breach
attacks, and conservative attacks on mines and towers. The GUI now draws
enemy route previews, entrance markers, and selected power links; structured
simulation events expose attacks, damage, defeats, core hits, building losses,
and power-connection changes for future GUI feedback. `BuildingSnapshot.power_source_id` exposes the
direct connected transmitter ID; the core and disconnected buildings report
`None`.
Treat the code as the behavioral source of truth when changing the prototype;
use the design document for planned features and unresolved rules.

Recommended reading order:

1. `main.py` for the runnable scenario.
2. `grid_td/levels.py` and `levels/demo.toml` for the level document and loader.
3. `grid_td/game_state.py` for orchestration and state transitions.
4. `GameState.snapshot()` and its snapshot dataclasses for the GUI/text read
   contract.
5. `grid_td/buildings.py`, `grid_td/enemies.py`, and `grid_td/waves.py` for
   domain behavior.
6. `grid_td/power_grid.py` for connectivity and efficiency side effects.
7. `grid_td/map.py`, `grid_td/position.py`, and `grid_td/renderer.py` for
   supporting rules and output.
8. `gui/gui.py` for the Pygame frontend and its use of public commands.
9. `tests/` for the currently protected behavior, with `test_core_loop.py` as
   the main end-to-end entry point.

## Level Configuration

A level document is a TOML file under `levels/`. It owns the fixed map, the
wave schedule, and the starting resources. The loader rejects unknown fields,
malformed values, unknown enemy kinds, out-of-bounds terrain, overlapping
terrain categories, and routes whose centerline is not walkable.
`intel_price` and per-wave `reward` must be non-negative integers, and an
authored wave `threat` must be `low`, `medium`, or `high`. The bundled demo
level starts with 220 gold to support its eight-night curve.

```toml
name = "Example Level"
starting_gold = 180
starting_core_hp = 30
intel_price = 8  # Optional detailed-intel cost; defaults to 8.

[map]
width = 36
height = 21
core_position = [30, 3]
core_footprint = [3, 3]
route = [[1, 13], [28, 13], [28, 4]]
entrances = [[1, 13], [35, 16]]

[map.terrain]
# Rectangles are [x, y, width, height] in small-cell coordinates.
road = [
  [0, 12, 30, 3],
  [27, 3, 3, 12],
  [30, 6, 3, 13],
  [30, 15, 6, 3],
]
mine = [[6, 3, 3, 3], [24, 15, 3, 3]]
high_ground = [[12, 6, 3, 3], [21, 6, 3, 3]]
illegal = [[0, 0, 3, 3], [3, 0, 3, 3]]
walk_only = []
build_only = []

[[waves]]
name = "Wave 1"
briefing = "Basic enemies."
reward = 25  # Paid at settlement, before interest and repairs.
# threat = "low"  # Optional low/medium/high override; omitted means derived.

[[waves.groups]]
enemy_kind = "basic"
count = 5
interval_seconds = 1.5
start_delay_seconds = 0.0
entrance = 0
```

Load a level explicitly and start a game from it:

```python
from grid_td.game_state import GameState
from grid_td.levels import load_level

game = GameState.from_level(load_level("levels/demo.toml"))
```

`load_demo_level()` resolves the bundled demo path without depending on the
current working directory. Terrain categories must not overlap each other or
the core footprint. Omit `road` to default to the route centerline; omit
`core_footprint` to use `3 x 3`. Wave `count` must be at least one,
`interval_seconds` must be positive, and `start_delay_seconds` must be
non-negative. `create_demo_map()` and `create_demo_waves()` still work and load
the same demo document.

`entrances` is optional. When omitted, the map has one implicit entrance at
`route[0]`. When present, it must be nonempty, the first entrance must equal
`route[0]`, and every entrance must be unique, walkable, reachable from the
core, and outside mine sites. Each spawn group selects an entrance by its
zero-based `entrance` index; omitting it uses `0`. Entrance cells are reserved
and cannot be built on, so players cannot block a spawn point. `route` remains
the primary path used for road validation and fallback geometry; enemies use a
per-enemy path computed from their assigned entrance.

## Wave Intel

Wave intel is derived from the level's existing wave schedule, so authors do
not repeat counts, order, entrances, or timing in TOML. The core exposes two
tiers:

- **Free intel** is always available through `snapshot().status.free_intel` or
  `game.wave_intel()`. It reports enemy kinds and names, derived traits such as
  `fast`, `armored`, `grid_saboteur`, and `mixed`, the threat tier, the spawn
  entrances in use, and the wave briefing. It never includes exact counts,
  timing, or route geometry.
- **Detailed intel** unlocks for one wave after `buy_wave_intel()` succeeds. It
  adds total enemy count, per-group counts and entrance assignments, a sorted
  spawn timeline, exact spawn windows, the primary route, and an approximate
  duration. Read it through `game.detailed_wave_intel()` or
  `snapshot().status.detailed_intel`.

`buy_wave_intel()` keeps its existing `str` return value and GUI/text contract:
it returns the wave `briefing`. Unlocks are permanent per wave, so purchasing
the same wave again returns the briefing without charging gold. The price comes
from the level's optional `intel_price` field (default `8`);
`snapshot().status.intel_price` lets frontends label the button dynamically.

Threat tiers are `low`, `medium`, and `high`. When a wave omits the optional
TOML `threat`, the core derives one from total count plus weighted armored and
grid-saboteur counts. The estimated duration uses the primary route length and
base enemy speed; it ignores towers, slowing, and live re-pathing, so treat it
as a planning hint.

```python
status = game.snapshot().status
preview = status.free_intel          # Always present while a wave remains.
detail = status.detailed_intel       # None until this wave is purchased.

game.buy_wave_intel()                # Charges intel_price once for this wave.
detail = game.detailed_wave_intel()  # Structured counts, order, and timing.
```

## Wave Lifecycle

New games start in `GamePhase.DAY` with no wave runner. The player can build
and buy intel while all simulation clocks remain frozen. The lifecycle is
`DAY -> NIGHT -> DAY`, followed by `VICTORY` after the final settlement or
`DEFEAT` when core health reaches zero. Pause remains a frontend time control,
not a replacement phase.

```python
from grid_td.game_state import GamePhase, GameState
from grid_td.map import create_demo_map

game = GameState(create_demo_map())  # Planning day; no enemies spawn.
# On the player's Start Night action (including the first night):
game.start_next_wave()
```

During combat, use the snapshot to check whether the night can be settled:

```python
if game.snapshot().status.waiting_for_next_wave:
    message = game.end_wave()
    # Return to planning. Wait for another Start Night action.
```

- `snapshot().status.phase` exposes `GamePhase.DAY`, `NIGHT`, `VICTORY`, or
  `DEFEAT`; their string values are `day`, `night`, `victory`, and `defeat`.
  `GameStatus` constructors now require this field. During DAY, `wave_index`
  and `current_wave_name` describe the upcoming night; NIGHT uses the same index.
- `waiting_for_next_wave` is true only during NIGHT while the game is
  unfinished, the core is alive, spawning is complete, and no enemies remain.
- `end_wave()` returns a settlement string. It pays the wave's base reward and
  mine income, charges interest and repairs, clears repair markers, advances
  the wave index, and removes the runner exactly once. Settlement enters DAY, except that the final
  wave records VICTORY directly without another planning day.
- `start_next_wave()` returns `None` and creates a runner only during DAY,
  including the first day. It enters NIGHT without advancing the wave index
  or clocks. It cannot restart an active or cleared-but-unsettled wave.
- Both commands raise `ValueError` for invalid transitions, including calls
  after victory or defeat, and leave state unchanged on rejection. Defeat is
  recorded by `step()` and is not followed by wave settlement.

The core, text demo, and `gui/` frontend follow this lifecycle. The GUI
initializes in DAY, exposes a separate Start Night action, and returns to
planning after each settled night. Run/Pause only controls simulation time and
does not start a night. Frontends should catch `ValueError` for rejected
commands.

Build and intel commands also reject a destroyed core or ended game without
changing state. `buy_wave_intel()` checks wave availability before charging:
when no waves remain in a non-terminal state it returns `"No incoming wave."`
for free.

## World Geometry and Placement

One small cell is **one world unit** on each axis. Each former demo tile is
subdivided into 3 by 3 small cells: the map is now **36 by 21**, with the
same physical layout. Coordinates use the top-left origin, with x pointing
right and y pointing down. `Position` accepts integer small-cell coordinates;
`WorldPosition` accepts finite continuous coordinates. A cell `(x, y)` covers
`[x, x + 1)` by `[y, y + 1)`, with center `(x + 0.5, y + 0.5)`.

- `Building.position` is the top-left occupied cell. All current building
  types occupy 3 by 3 cells, including the core. Anchors may move by one small
  cell; they do not have to align to multiples of three.
- Each concrete type declares an immutable `FOOTPRINT = Footprint(width,
  height)` in `buildings.py`. New instances capture that size; changing a
  type's configuration does not resize existing entities. Rectangular and
  even-sized footprints are supported. A custom map's `core_footprint` defines
  both the reserved core terrain and the runtime core's size.
- The whole footprint must fit inside the map and avoid blocked cells, the
  core, and other buildings. Roads, high ground and ordinary ground are
  buildable; walk-only cells are not. Mines must fit entirely inside mine
  terrain, and other buildings cannot overlap it. High-ground range bonuses
  require full footprint coverage.
- Power propagates from the core, power plants, and power nodes to every
  building whose center is within an inclusive six-world-unit Manhattan radius
  of a connected transmitter. Ordinary buildings cannot relay power, so a
  powered mine or tower never extends coverage to another building. Supply,
  demand and connected counts include each building once, regardless of its
  size.
- Base tower range is 6 units, or 9 on high ground. Basic enemy speed is 2.25
  units per logical second; other template speeds also scale by three. Spawn
  times, cooldowns, overload durations, costs and wave settlement do not scale.

`GameState.preview_build(kind, position)` returns an immutable `BuildPreview`
with `position`, `width`, `height`, `occupied_cells`, `is_valid` and `reason`.
It checks the same rules as `build()`, including gold and terminal state,
without changing gold, IDs, occupancy or power. Unknown kinds and malformed
arguments raise `ValueError`; ordinary placement failures return an invalid
preview with a reason. A valid preview has an empty reason. `build()` always
rechecks current rules and raises `ValueError` on rejection, without mutation.

```python
from grid_td.position import Position

# Former anchor (10, 2) becomes (30, 6), occupying x=30..32 and y=6..8.
preview = game.preview_build("gun_tower", Position(30, 6))
if preview.is_valid:
    game.build("gun_tower", preview.position)
```

`building_at(position)` and `cell_snapshot(position)` resolve any covered cell
to the same building ID and anchor. `CellSnapshot.is_buildable` remains a
single-cell hint: use `preview_build()` to validate an entire building.
Removing a tower releases all its occupied cells.

Road terrain and movement geometry are separate. `GridMap.road_cells` stores
the full road surface, while `route` stores orthogonal centerline waypoints in
small-cell coordinates. If road terrain is omitted, it defaults to a one-cell
wide line between waypoints. `GridMap.path` is an immutable `RoutePath` with
world-space points at waypoint cell centers. The demo path length is 36 units,
preserving the original travel time after scaling enemy speeds by three.
Progress and arrival use physical path distance, independent of waypoint
spacing; the legacy `GridMap.path` still provides fallback geometry.
`GridMap.spawn_entrances` lists the spawn points used by waves. If `entrances`
is omitted, it falls back to the primary route start. Runtime enemies spawn at
their assigned entrance and store a per-enemy `RoutePath` assigned by the
pathfinding module, so `EnemySnapshot.path` is the authoritative route preview
source. Entrance cells are not buildable.

Combat uses the building center and the enemy's continuous world position.
The `world_distance()` function in `position.py` is the shared combat-distance
interface and currently uses Manhattan distance, including the exact range
boundary. A future metric change belongs there; power adjacency and physical
path lengths are independent. Continuous targeting changes attack timing from
the previous discrete-cell checks, so identical final combat results are not
guaranteed. Dead enemies cannot absorb another tower's attack before cleanup.

### Snapshot and GUI Contract

The core, text demo, and `gui/` presentation layer all use the snapshot
contract:

- `GameSnapshot` provides required fields `cell_size` (currently `1.0` world
  unit) and `distance_metric` (`"manhattan"`). Map width/height are small-cell
  counts. `GameSnapshot.entrances` lists the level's spawn points.
- `BuildingSnapshot` provides required `width`, `height` and `center`. Draw and
  select the full footprint using its anchor, and deduplicate by ID when
  collecting buildings from board cells. Every covered cell exposes that
  building.
- `EnemySnapshot` provides required `world_position`. Use it for continuous
  drawing; `position` is the containing small cell. `speed` is in world units
  per second. Replanning starts a new route at the exact current position
  and resets `path_progress` to zero. It measures distance along that route.
  `distance_traveled` tracks total movement across all routes (default 0).
  Do not use `route[int(path_progress)]` or reconstruct positions from waypoint
  indices. `EnemySnapshot.armor`, `attack_range`, and `attack_damage` expose
  combat details for inspection. `EnemySnapshot.path` contains the current
  per-enemy route, `EnemySnapshot.breach_target_id` names the building the
  enemy plans to break, `EnemySnapshot.target_building_id` names the
  infrastructure target of a saboteur, and `EnemySnapshot.entrance_index`
  identifies the spawn point the enemy came from.
- `BuildingSnapshot` also exposes `repair_cost`, `health_efficiency`,
  `effective_power_supply`, `splash_radius`, `splash_damage_ratio`, and
  `target_enemy_id` for repair quotes, condition output, combat previews, and
  manual-target indicators.
- Entity-level `position_on_route()` and `has_reached_core()` take a `RoutePath`
  (`grid_map.path`), rather than a waypoint tuple. Presentation code should read
  snapshots instead of calling these domain methods.
- Convert mouse coordinates to small-cell anchors and preview full footprints
  through `preview_build()`. Pixel size per small cell is a GUI decision; the
  core does not depend on rendering scale. Use core geometry for targeting and
  range feedback instead of repeating the old discrete-cell range rules.
- Tools/tests that manually construct snapshot dataclasses must provide the
  required fields. Existing coordinates migrate by multiplying anchors by
  three; existing distance/speed values also multiply by three. Do not migrate
  seconds, damage, gold or power values.

## Simulation Clock

`GameState` owns the authoritative logical clock. Each call to
`game.step(seconds)` during NIGHT advances that finite, non-negative duration
through the wave scheduler, tower cooldowns, overload timers, enemy movement,
and `elapsed_seconds`. The planned tower projectile queue will use this same
logical clock. The core splits large calls into fixed
`GameState.FIXED_STEP_SECONDS` (`0.05`) slices, with a final exact remainder, so
`step(1.0)` and twenty `step(0.05)` calls produce the same sub-step sequence.
The core does not start its own timer or event loop.

DAY freezes elapsed time, spawning, cooldowns, overload timers, and movement;
valid steps do nothing. `elapsed_seconds` accumulates combat time across all
nights, while each new wave runner starts its local spawn clock at zero.

`elapsed_seconds` is a float so fractional steps accumulate without integer
rounding. During NIGHT, `step(0)` remains valid and processes events scheduled at
logical time zero. Invalid durations are rejected in every phase, including
DAY and terminal phases. Negative, non-finite, boolean, string, and
unrepresentably large values raise `ValueError` without changing state or the
previous step's event list.

### Simulation Events

`snapshot().events` contains immutable `GameEvent` records for the latest
public `step()` call. Event types include `ENEMY_SPAWNED`, `TOWER_ATTACK`,
`ENEMY_DAMAGED`, `ENEMY_DEFEATED`, `ENEMY_REACHED_CORE`, `CORE_DAMAGED`,
`BUILDING_DAMAGED`, `BUILDING_DESTROYED`, and `POWER_CONNECTION_CHANGED`.
`source_id` names the attacker or source, `target_id` the affected entity,
`amount` the applied damage or reward, and `position` the affected world
position. Power events set `connected` to the new connectivity state. Events
are read-only and do not change command interfaces.

The current prototype applies tower damage immediately when `TOWER_ATTACK` is
recorded. The planned combat timing change will split this into projectile
launch and impact. `TOWER_ATTACK` will represent launch, while `ENEMY_DAMAGED`
will be recorded only after a logical travel time. A launched projectile locks
its enemy ID, does not retarget if that enemy dies, and still hits if the enemy
leaves the original range. Tower cooldown starts at launch so projectiles can
overlap. Enemy attacks on buildings keep their current immediate-hit behavior.

### Construction Invariants

The constructor rejects negative resources, non-finite elapsed time, wrong
collection types, injected cores, and duplicate positive building or enemy IDs.
`buildings`, `enemies`, and `waves` use validated setters for same-type
list/tuple assignment; enemy fixtures may still use `id == 0` for unassigned
test entities. `validate_state()` is a test-only diagnostic for core identity,
ID uniqueness, wave bounds, and DAY/NIGHT runner consistency.

## Building Health and Repair

Every building, including the core, stores `max_hp` and `current_hp` and exposes
`hp`, `is_destroyed`, `take_damage(amount)`, `repair_cost`, and `repair()`.
`take_damage()` accepts positive integers (excluding booleans) and clamps HP
at zero. The entity-level `repair()` restores full health and returns the HP
restored; it does not charge gold. Presentation code must use the game command
below rather than calling entity methods or assigning health directly.

```python
building = game.cell_snapshot(selected_position).building
if building is not None:
    # Show building.hp, building.max_hp and building.repair_cost in the GUI.
    try:
        gold_spent = game.repair_building(building.id)
    except ValueError as error:
        print(error)
```

- `repair_building(building_id) -> int` repairs the entire building instantly
  and returns the gold spent. Each missing HP costs **5 gold for the core**
  and **1 gold for other buildings**. Partial repairs
  and repair timers are not implemented. DAY and NIGHT both allow repairs.
- The ID must be a positive integer, excluding booleans. Missing/demolished
  buildings, full-health buildings, insufficient gold, a destroyed core, and
  ended games raise `ValueError` without changing state. There is no partial
  payment or repair when gold is insufficient.
- Zero-HP non-core buildings remain on the map and can be repaired through the
  same command, preserving their IDs and footprints. Successful repairs
  immediately recalculate power: restoring a node can reconnect downstream
  buildings, and restoring a plant can restore its supply.
- Health condition uses ten-percent bands. `90%~100% HP` has condition
  efficiency `100%`; below 90%, each lower band reduces it by 10 percentage
  points (`80%~<90%` gives `90%`, `70%~<80%` gives `80%`, and so on); `0 HP`
  gives `0%`. The exact band table is centralized in `Building` for balance
  changes.
- `PowerReport.efficiency` remains the shared electrical efficiency. Each
  building's `Building.efficiency` is `PowerReport.efficiency ×
  Building.health_efficiency × Building.transmission_efficiency`, and
  mines/towers use this final value.
- The condition multiplier affects consumer work (mine income, tower damage,
  and tower attack speed) and power-plant supply. A damaged plant supplies
  `round(nominal supply × health_efficiency)`. The core keeps its nominal
  supply until it is destroyed.
- Power nodes keep their full coverage radius while alive, but an intact node
  multiplies the best upstream transmission quality by its own
  `health_efficiency`. Downstream buildings choose the highest-quality covering
  path, so damaged nodes attenuate consumers without immediately disconnecting
  them. Core and power-plant sources keep quality `1.0`.
- `BuildingSnapshot` adds optional `repair_cost`, `health_efficiency`, and
  `transmission_efficiency` fields (defaults `0`, `1.0`, and `1.0` for manually
  constructed snapshots). Runtime snapshots always quote the full HP repair
  cost, even when the command is unavailable due to game state or insufficient
  gold. Existing `hp` and `max_hp` fields show actual health.
- Core health now lives on the `Core` entity. `GameState(..., core_hp=30)` and
  existing `core_hp` reads/assignments remain supported as a property over that
  same value. Custom starting HP above 30 raises the core's maximum to that
  starting value. Enemy arrivals, repairs, the status HUD, and building
  snapshots all use the same health. Zero core HP prevents repair even before
  `step()` records DEFEAT.
- HP repair leaves tower cooldowns, overload duration, debt and `needs_repair`
  unchanged. That existing flag is an **overload service fee**: settlement
  still charges 5 gold per flagged building and clears the flag without
  restoring HP. Buying HP repair does not cancel that fee.

The current GUI exposes building sale, HP repair, manual tower targeting,
enemy inspection, speed controls, and automatic bullet time. It reads display
data from snapshots and sends gameplay changes through public commands. Enemy
building attacks currently target power plants and nodes; structured damage
events are available through `snapshot().events`, while additional attack
targets remain future work. Route previews, entrance
markers, and selected power links are already exposed in the GUI.

## Selling and Targeting

Two command families extend the GUI-facing surface beyond build and repair.

- `sell_building(building_id) -> int` removes any non-core building and refunds
  `round(cost * 0.7)` gold, then refreshes the power grid. The core cannot be
  sold. The ID must be a positive integer (booleans rejected). Missing
  buildings, the core, a destroyed core, and ended games raise `ValueError`
  without changing state. Overload service markers and debt are untouched.
  The older `demolish_tower(building_id)` still removes a tower with no refund
  and no terminal-phase guard.
- `set_tower_target(tower_id, enemy_id) -> None` forces one tower to prefer a
  specific living enemy. The manual target wins only while it stays alive and
  inside the tower's range; otherwise the tower clears it and falls back to the
  enemy expected to reach the core first. The estimate uses remaining route
  length, speed, slow expiry, and the time to break through blockers. The
  first blocker uses live HP, and the rest uses the latest path estimate.
  Stalled enemies and saboteurs pursuing power facilities rank after enemies
  with a known arrival time. Ties favor the nearest enemy to the tower, then
  the lowest enemy ID.
  `clear_tower_target(tower_id)` removes the manual target explicitly. Both validate positive-integer IDs (booleans
  rejected) and raise `ValueError` for missing towers, dead/missing enemies, a
  destroyed core, or an ended game, without changing state.

Every active enemy now carries a stable runtime `id`, assigned by `GameState`
when it spawns. `EnemySnapshot` exposes it as a required `id` field, and
`BuildingSnapshot` exposes `target_enemy_id` (default `None`) for towers. Tools
that construct these snapshots by hand must provide `EnemySnapshot.id`.

## Combat Effects

- Cannon towers deal full damage to their primary target and apply splash
  damage to other living enemies within **3.0 world units** of that target's
  continuous position. Splash uses **50%** of the cannon's final damage and is
  not clipped to the tower's attack range. The primary target is not hit twice,
  and splash still resolves if the primary target dies from the direct hit.
- Armored enemies have **flat armor 2**. Every positive hit routed through
  `Enemy.take_damage()` subtracts armor from the attack, applies a minimum of
  **1 damage**, and clamps at zero. This applies to cannon direct hits, cannon
  splash, and slow-tower damage; other enemy templates have armor 0.
  `EnemySnapshot.armor` exposes the value for presentation.
- Enemies pathfind independently to a core-adjacent cell. If the normal route
  takes more than 1.5 times the breach route, or no route exists, they target
  the first building on the breach path. All enemy types can breach with
  type-specific `breach_damage`; destroyed buildings become passable rubble and
  repairing them re-blocks the path.
- Saboteurs actively seek power plants first, then nodes. They path to a
  position within attack range, stop, and attack the target. A higher-priority
  facility entering attack range preempts the current target; same-priority
  targets are not thrashed. When a target is destroyed, the saboteur reselects
  the next grid facility and eventually continues to the core. Destroying a
  plant removes its supply, and destroying a node disconnects downstream
  coverage on the next power recalculation.
- Damaged power nodes keep full coverage radius but attenuate downstream
  transmission by `health_efficiency`. Chained nodes multiply along the best
  path; core and power-plant sources stay at quality `1.0`.
- Deterministic strength baselines live in
  `tests/test_combat_strength.py` (single tower vs enemy) and
  `tests/test_combat_group_strength.py` (cannon splash vs a small group).
  Update their expected time-to-kill and shot counts when balance changes.

## Emergency Commands

- `core_overdraft(gold_amount=40)` accepts a positive integer, excluding
  booleans and floats. It adds the amount to gold and `round(amount * 1.35)`
  to debt. Amounts that overflow the debt calculation are rejected.
- `repay_debt(amount)` is available during DAY. It accepts a positive integer
  no greater than the current gold or debt, then subtracts the same amount from
  both. A destroyed core, NIGHT, an ended game, and unaffordable repayments
  raise `ValueError` without changing state.
- `overload_tower(building_id, seconds=8.0)` requires a positive integer ID
  belonging to an existing tower and a finite positive `int` or `float`
  duration representable as a float. Booleans are rejected for both arguments.
  A destroyed or disconnected tower is rejected. A tower that is already
  overloaded is also rejected, so a successful call always starts one new
  overload window, adds 10 debt, and marks the tower for repair. No separate
  cooldown is applied after the window ends.
- All three commands return `None`. They raise `ValueError` for invalid arguments,
  a destroyed core, or an ended game, without changing gold, debt, repair
  markers, or overload timers. Frontends should catch and display this error.

At wave settlement, base rewards and mine income are added before interest and
overload service fees are paid. Gold is clamped to zero. If the mandatory costs
exceed the available settlement gold, the unpaid shortfall is added to debt.
Debt has no cap or automatic bankruptcy rule in the current prototype.

Default arguments and valid calls keep their existing behavior. The GUI's
selected-tower call `game.overload_tower(tower.id)` remains supported.

## Project Structure

```text
.
├── GAME_DESIGN.md          # Local gameplay design document
├── DEVELOPMENT_REPORT.md   # Local collaboration and integration notes
├── README.md               # Project structure and usage guide
├── requirements.txt        # GUI runtime dependencies
├── main.py                 # Runs a minimal text-based demo
├── levels/
│   └── demo.toml           # TOML level: map, waves, starting resources
├── grid_td/
│   ├── __init__.py         # Package entry
│   ├── levels.py           # TOML level loading and validation
│   ├── intel.py            # Derived free and detailed wave intel
│   ├── position.py         # Cells, world positions, footprints and distance policy
│   ├── path.py             # Distance-based fixed-route sampling
│   ├── pathing.py          # Per-enemy open-ground and breach pathfinding
│   ├── map.py              # Grid map, route, mine sites, terrain capabilities
│   ├── buildings.py        # Buildings and tower classes
│   ├── enemies.py          # Enemy classes and enemy templates
│   ├── power_grid.py       # Power-grid connection and efficiency calculation
│   ├── waves.py            # Wave and spawn logic
│   ├── game_state.py       # Game state and core rules
│   └── renderer.py         # Text renderer
├── gui/
│   ├── gui.py              # Pygame entry point and main loop
│   ├── board_view.py       # Map, buildings, enemies and preview rendering
│   ├── sidebar.py          # Build controls and selected-cell details
│   ├── hud.py              # Status bar and event messages
│   ├── menu.py             # Start and level-selection screens
│   ├── styles.py           # Shared layout and colors
│   ├── test_interactions.py  # GUI interaction tests
│   └── assets/             # Building sprites and review previews
└── tests/
    └── test_*.py           # Core rules and integration tests
```

## Run

Python 3.11 or newer is required because level loading uses the standard
library `tomllib` module.

Text demo:

```bash
python3 main.py
```

GUI:

```bash
python3 -m pip install -r requirements.txt
python3 gui/gui.py
```

The GUI requires `pygame-ce`, `pygame_gui`, and `python-i18n`. The core text
demo uses only the Python standard library.

## Test

Core rules and integration tests:

```bash
python3 -m unittest discover -s tests
```

GUI interaction tests use the environment with the GUI dependencies installed:

```bash
.venv/bin/python -m unittest gui.test_interactions
```

## Current Features

- TOML-driven level definitions for the fixed map, wave schedule, and starting
  resources.
- Multiple declared enemy entrances with per-spawn-group entrance assignment;
  entrance cells are reserved from construction.
- 36 by 21 small-cell map with configurable rectangular building footprints.
- Per-enemy open-ground pathfinding with buildings as blockers, automatic
  breach attacks, and four enemy types including flat armor.
- Buildable mines, power plants, power nodes, and three tower types on open
  ground, roads and high ground, including cannon splash damage.
- Radius-based power-grid connection and shared efficiency.
- Health-scaled power-plant supply, condition-based building efficiency, and
  node-chain transmission attenuation for damaged power nodes.
- Saboteurs actively seeking power plants and nodes, with opportunistic
  in-range target switching.
- Eight-night DAY/NIGHT lifecycle with explicit Start Night and wave settlement.
- Wave spawning, per-wave base rewards, mine income, debt interest, kill rewards,
  and overload fees.
- Free coarse wave intel plus once-per-wave detailed intel, core overdraft,
  tower overload, building repair, and selling.
- Manual tower targeting through stable enemy IDs.
- Building health, condition efficiency, and instant gold-funded repairs,
  including grid recovery.
- Text-based map rendering.
- Pygame GUI with map rendering, build preview, HUD, building sale and repair,
  manual tower targeting, enemy inspection, speed/bullet-time controls, intel,
  overdraft, and the DAY/NIGHT flow.

## Next Steps

The current prototype is smaller than the full V0.2 design. The main remaining
work is:

- Pathfinding finalization: GUI path previews and route-aware build previews.
- Tower combat timing: separate projectile launch from delayed enemy impact.
- Combat completion: enemy attacks on more building types.
- Additional level documents and GUI level selection.
- GUI feedback that consumes `snapshot().events` for attack, damage, defeat,
  core-hit, and power-connection visuals.

