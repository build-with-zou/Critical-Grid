"""Game-state aggregate and core simulation loop.

`GameState` is the single runtime coordinator. It owns the map, gold/debt,
buildings, enemies, core health, wave progress, and result state. It exposes
operations for building, selling, repair, targeting, intel, overdraft,
overload, wave settlement, and each time step; `PowerGrid`, `WaveRunner`,
`Building`, and `Enemy` provide the local rules it calls. Read-only presentation code should use `snapshot()`
instead of reading mutable attributes directly.

Key state-flow boundaries:

* `build()` changes the building list and gold, then recalculates power.
* New games start in DAY with no active wave runner.
* `start_next_wave()` ends planning and creates a fresh NIGHT runner.
* During NIGHT, `step()` spawns enemies, recalculates power, runs tower
  attacks, moves enemies, then resolves enemy attacks on buildings. During DAY
  it leaves simulation time frozen.
* `end_wave()` settles income, interest, and repairs, then enters the next
  DAY or records VICTORY. Core destruction records DEFEAT immediately.

This module does not handle input devices or UI rendering. `TextRenderer`
should only read state from here. Add new gameplay operations as explicit
methods on this class before allowing presentation code to mutate lists or
resources directly.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from math import floor, isfinite
from typing import TYPE_CHECKING, ClassVar

from grid_td.buildings import (
    Building,
    CannonTower,
    Core,
    GunTower,
    Mine,
    PowerNode,
    PowerPlant,
    PowerPriority,
    SlowTower,
    Tower,
    create_building,
)
from grid_td.enemies import Enemy
from grid_td.intel import WaveIntel, build_wave_intel, preview_wave_intel
from grid_td.map import GridMap
from grid_td.path import RoutePath
from grid_td.pathing import cells_within_range, find_path
from grid_td.position import DISTANCE_METRIC, Position, WorldPosition, world_distance
from grid_td.power_grid import PowerGrid, PowerReport
from grid_td.waves import Wave, WaveRunner, create_demo_waves

if TYPE_CHECKING:
    from grid_td.levels import LevelDefinition


class GamePhase(str, Enum):
    """Lifecycle stages exposed by the core and read-only snapshots.

    Pause is controlled by the caller withholding step() calls; it does not
    replace DAY or NIGHT. String values provide stable frontend labels.
    """

    DAY = "day"
    NIGHT = "night"
    VICTORY = "victory"
    DEFEAT = "defeat"


class GameEventType(str, Enum):
    """Stable names for observable changes produced by the simulation."""

    ENEMY_SPAWNED = "enemy_spawned"
    TOWER_ATTACK = "tower_attack"
    ENEMY_DAMAGED = "enemy_damaged"
    ENEMY_DEFEATED = "enemy_defeated"
    ENEMY_REACHED_CORE = "enemy_reached_core"
    BUILDING_DAMAGED = "building_damaged"
    BUILDING_DESTROYED = "building_destroyed"
    CORE_DAMAGED = "core_damaged"
    POWER_CONNECTION_CHANGED = "power_connection_changed"


@dataclass(frozen=True)
class GameEvent:
    """Immutable record of one observable gameplay change.

    ``source_id`` identifies the attacker or source entity; ``target_id``
    identifies the affected building or enemy. ``amount`` is the applied damage
    or reward, and ``position`` is the affected entity's world position.
    Power-connection events use ``connected`` for the new connectivity state.
    """

    type: GameEventType
    source_id: int | None = None
    target_id: int | None = None
    amount: float | int | None = None
    position: WorldPosition | None = None
    connected: bool | None = None
    projectile_id: int | None = None
    travel_time: float | None = None


@dataclass
class TowerProjectile:
    """A launched tower attack waiting for its impact boundary.

    Damage and effect parameters are copied at launch so later power, health,
    overload, or tower-removal changes cannot rewrite an attack already fired.
    """

    id: int
    tower_id: int
    target_enemy_id: int
    damage: float
    remaining_time: float
    travel_time: float
    splash_radius: float = 0.0
    splash_damage_ratio: float = 0.0
    slow_seconds: float = 0.0


@dataclass(frozen=True)
class PowerSnapshot:
    """GUI-safe copy of the latest power-grid summary."""

    connected_count: int  # Number of buildings reachable from the core grid.
    total_supply: int  # Connected power supply.
    total_demand: int  # Connected power demand.
    efficiency: float  # Shared electrical multiplier before condition scaling.


@dataclass(frozen=True)
class BuildingSnapshot:
    """Read-only display contract for one building.

    The snapshot intentionally stores primitive values rather than the mutable
    `Building` object, so presentation code cannot accidentally change core
    state while rendering or inspecting a selected cell.
    """

    id: int  # Stable runtime ID used by command APIs such as overload_tower().
    kind: str  # Stable building key for GUI routing and icons.
    name: str  # Player-facing name.
    symbol: str  # Compact text/debug symbol.
    position: Position  # Top-left occupied small cell.
    hp: int  # Current prototype health.
    max_hp: int  # Maximum prototype health.
    cost: int  # Build cost for this building type.
    power_supply: int  # Power provided when connected.
    power_draw: int  # Power consumed when connected.
    connected_to_grid: bool  # Whether the latest power pass reached it.
    power_source_id: int | None  # Direct transmitter supplying this building.
    power_priority: PowerPriority  # Supply allocation tier for consumers.
    power_efficiency: float  # Electrical allocation before condition/transmission.
    efficiency: float  # Final work multiplier after power, health and transmission.
    needs_repair: bool  # Whether wave settlement should charge repair cost.
    width: int
    height: int
    center: WorldPosition
    range: float | None = None  # World-unit tower range; `None` for non-towers.
    damage: float | None = None  # Tower base damage; `None` for non-towers.
    cooldown_remaining: float | None = None  # Tower cooldown; `None` for non-towers.
    is_overloaded: bool = False  # Tower overload flag; always false for non-towers.
    repair_cost: int = 0  # Gold for a full HP repair; excludes overload service fees.
    target_enemy_id: int | None = None  # Manual target enemy ID; None for auto.
    health_efficiency: float = 1.0  # Condition multiplier before power efficiency.
    transmission_efficiency: float = 1.0  # Best node-chain transmission quality.
    effective_power_supply: int = 0  # Health-scaled supply for connected power plants.
    splash_radius: float | None = None  # Cannon splash radius; None for other towers.
    splash_damage_ratio: float | None = None  # Cannon splash multiplier; None otherwise.


@dataclass(frozen=True)
class EnemySnapshot:
    """Read-only display contract for one active enemy."""

    id: int  # Stable runtime ID used by command APIs such as set_tower_target().
    name: str  # Enemy type name.
    position: Position  # Small cell containing the continuous world position.
    hp: float  # Current health.
    max_hp: float  # Maximum health.
    speed: float  # Base world units per second before slow effects.
    damage_to_core: int  # Damage applied if this enemy reaches the core.
    reward: int  # Gold paid when defeated.
    path_progress: float  # World distance traveled along the route.
    is_slowed: bool  # Whether a slow effect is currently active.
    world_position: WorldPosition  # Continuous position in small-cell units.
    armor: int = 0  # Flat damage removed from each positive incoming hit.
    attack_range: float = 0.0  # World-unit range for building attacks.
    attack_damage: int = 0  # Damage per building attack.
    path: tuple[WorldPosition, ...] = ()  # Current route points for preview.
    breach_target_id: int | None = None  # Building this enemy plans to breach.
    target_building_id: int | None = None  # Current active building attack target.
    entrance_index: int = 0  # Spawn point index assigned when the enemy appears.
    distance_traveled: float = 0.0  # Cumulative distance across replans.


@dataclass(frozen=True)
class BuildPreview:
    """Read-only placement geometry and potential ranges, without reserving a build.

    Power reach describes a transmitter's potential coverage, not a promise
    that the candidate is connected. Optional defaults preserve callers that
    construct footprint-only previews. build() rechecks before spending.
    """

    kind: str
    position: Position
    width: int
    height: int
    occupied_cells: tuple[Position, ...]
    is_valid: bool
    reason: str
    center: WorldPosition | None = None  # Geometric center of the full candidate footprint.
    attack_range: float | None = None  # Tower range, including any full-high-ground bonus.
    power_radius: float | None = None  # Active grid's radius for transmitter candidates only.


@dataclass(frozen=True)
class CellSnapshot:
    """Read-only display contract for one map cell.

    `terrain` describes the static map layer, while `building` and `enemies`
    describe dynamic occupants. `is_buildable` is a generic placement hint:
    it includes static map rules and occupancy, but building-kind-specific
    rules such as mine-only cells and gold cost still belong to `build()`.
    """

    position: Position
    terrain: str
    is_buildable: bool
    building: BuildingSnapshot | None
    enemies: tuple[EnemySnapshot, ...]

    @property
    def has_enemy(self) -> bool:
        """Return whether at least one active enemy is visible on this cell."""
        return bool(self.enemies)

    @property
    def enemy_count(self) -> int:
        """Return how many active enemies occupy this rendered route cell."""
        return len(self.enemies)

    @property
    def display_symbol(self) -> str:
        """Return the compact text symbol for this cell's visible layer.

        This keeps the draw-priority contract in the snapshot layer, so text
        and GUI renderers can consume the same cell data without duplicating
        the building/enemy/terrain ordering rules.
        """
        if self.building is not None:
            return self.building.symbol
        if self.enemies:
            return "e"
        return {
            "route": "=",
            "core": "C",
            "mine_site": "m",
            "high_ground": "^",
            "illegal": "#",
            "empty": ".",
        }[self.terrain]


@dataclass(frozen=True)
class GameStatus:
    """Read-only status bar contract for GUI and text presentations."""

    gold: int
    debt: int
    core_hp: int
    elapsed_seconds: float
    wave_index: int  # Zero-based index into the configured wave tuple.
    current_wave_name: str
    waiting_for_next_wave: bool
    is_finished: bool
    result_message: str
    power: PowerSnapshot
    phase: GamePhase  # DAY planning, NIGHT combat, or a terminal result.
    free_intel: WaveIntel | None = None  # Coarse current-wave intel, always free.
    detailed_intel: WaveIntel | None = None  # Purchased detailed intel, if unlocked.
    intel_price: int = 8  # Current detailed-intel price for GUI labels.


@dataclass(frozen=True)
class GameSnapshot:
    """Complete read-only presentation snapshot for one render frame."""

    width: int
    height: int
    status: GameStatus
    board: tuple[tuple[CellSnapshot, ...], ...]
    cell_size: float  # One world unit per small cell.
    distance_metric: str
    entrances: tuple[Position, ...] = ()  # Enemy spawn points for this level.
    events: tuple[GameEvent, ...] = ()  # Events from the latest public command.


BUILDING_KIND_BY_TYPE: tuple[tuple[type[Building], str], ...] = (
    (Core, "core"),
    (Mine, "mine"),
    (PowerPlant, "power_plant"),
    (PowerNode, "power_node"),
    (GunTower, "gun_tower"),
    (CannonTower, "cannon_tower"),
    (SlowTower, "slow_tower"),
)


@dataclass(init=False)
class GameState:
    """Mutable state and public operation entry point for one game run."""

    # Fraction of build cost refunded by sell_building(); the core is never sold.
    SELL_REFUND_RATIO: ClassVar[float] = 0.7
    FIXED_STEP_SECONDS: ClassVar[float] = 0.05
    TIME_EPSILON: ClassVar[float] = 1e-9

    grid_map: GridMap
    intel_price: int = 8  # Detailed-intel price, normally set from the level.
    gold: int = 180  # Current spendable gold; build, intel, and settlement change it.
    debt: int = 0  # Debt from overdraft/overload; interest is charged at wave end.
    elapsed_seconds: float = 0.0  # Authoritative logical clock, measured in seconds.
    phase: GamePhase = field(default=GamePhase.DAY, init=False)
    _core: Core = field(init=False, repr=False)

    def __init__(
        self,
        grid_map: GridMap,
        gold: int = 180,
        debt: int = 0,
        core_hp: int = 30,
        elapsed_seconds: float = 0.0,
        buildings: list[Building] | None = None,
        enemies: list[Enemy] | None = None,
        waves: tuple[Wave, ...] | None = None,
        intel_price: int = 8,
    ) -> None:
        """Keep the existing constructor while storing core HP on the core.

        A custom initializer lets core_hp remain a compatibility property
        rather than a second mutable health counter. Callers may inject a
        level-specific wave tuple; omitting it keeps the demo schedule.
        ``intel_price`` is the once-per-wave detailed intel cost.
        """
        if (
            isinstance(intel_price, bool)
            or not isinstance(intel_price, int)
            or intel_price < 0
        ):
            raise ValueError("Intel price must be a non-negative integer.")
        if not isinstance(grid_map, GridMap):
            raise ValueError("Grid map must be a GridMap.")
        for value, label in ((gold, "Gold"), (debt, "Debt"), (core_hp, "Core HP")):
            if isinstance(value, bool) or not isinstance(value, int) or value < 0:
                raise ValueError(f"{label} must be a non-negative integer.")
        if isinstance(elapsed_seconds, bool) or not isinstance(elapsed_seconds, (int, float)):
            raise ValueError("Elapsed seconds must be a finite non-negative number.")
        try:
            elapsed = float(elapsed_seconds)
        except OverflowError:
            raise ValueError("Elapsed seconds must be a finite non-negative number.") from None
        if not isfinite(elapsed) or elapsed < 0:
            raise ValueError("Elapsed seconds must be a finite non-negative number.")
        if buildings is not None and not isinstance(buildings, list):
            raise ValueError("Buildings must be provided as a list.")
        if enemies is not None and not isinstance(enemies, list):
            raise ValueError("Enemies must be provided as a list.")
        if waves is not None and not isinstance(waves, tuple):
            raise ValueError("Waves must be provided as a tuple.")
        self.grid_map = grid_map
        self.gold = gold
        self.debt = debt
        self.elapsed_seconds = elapsed
        self.buildings = buildings if buildings is not None else []
        self.enemies = enemies if enemies is not None else []
        self.waves = waves if waves is not None else create_demo_waves()
        self.intel_price = intel_price
        self.phase = GamePhase.DAY
        self.__post_init__(core_hp)
        self._last_events: tuple[GameEvent, ...] = ()
        self.validate_state()

    def _validate_buildings(self, value: object) -> list[Building]:
        """Return a validated building list without copying it."""
        if not isinstance(value, list):
            raise ValueError("Buildings must be provided as a list.")
        core = getattr(self, "_core", None)
        seen: set[int] = set()
        core_count = 0
        for building in value:
            if not isinstance(building, Building):
                raise ValueError("Buildings must contain Building instances.")
            if isinstance(building, Core):
                core_count += 1
                if core is None or building is not core:
                    raise ValueError("Only GameState's own core may be listed.")
            if (
                isinstance(building.id, bool)
                or not isinstance(building.id, int)
                or building.id <= 0
            ):
                raise ValueError("Building IDs must be positive integers.")
            if building.id in seen:
                raise ValueError(f"Duplicate building ID: {building.id}")
            seen.add(building.id)
        if core is not None and core_count != 1:
            raise ValueError("The building list must contain exactly one core.")
        return value

    @staticmethod
    def _validate_enemies(value: object) -> list[Enemy]:
        """Return a validated enemy list without copying it."""
        if not isinstance(value, list):
            raise ValueError("Enemies must be provided as a list.")
        seen: set[int] = set()
        for enemy in value:
            if not isinstance(enemy, Enemy):
                raise ValueError("Enemies must contain Enemy instances.")
            if isinstance(enemy.id, bool) or not isinstance(enemy.id, int) or enemy.id < 0:
                raise ValueError("Enemy IDs must be non-negative integers.")
            if enemy.id > 0:
                if enemy.id in seen:
                    raise ValueError(f"Duplicate enemy ID: {enemy.id}")
                seen.add(enemy.id)
        return value

    @staticmethod
    def _validate_waves(value: object) -> tuple[Wave, ...]:
        """Return a validated wave tuple without copying it."""
        if not isinstance(value, tuple):
            raise ValueError("Waves must be provided as a tuple.")
        if not all(isinstance(wave, Wave) for wave in value):
            raise ValueError("Waves must contain Wave instances.")
        return value

    @property
    def buildings(self) -> list[Building]:
        """Return the current mutable building entities."""
        return self._buildings

    @buildings.setter
    def buildings(self, value: object) -> None:
        self._buildings = self._validate_buildings(value)

    @property
    def enemies(self) -> list[Enemy]:
        """Return the current living enemy entities."""
        return self._enemies

    @enemies.setter
    def enemies(self, value: object) -> None:
        self._enemies = self._validate_enemies(value)

    @property
    def waves(self) -> tuple[Wave, ...]:
        """Return the configured wave schedule."""
        return self._waves

    @waves.setter
    def waves(self, value: object) -> None:
        self._waves = self._validate_waves(value)

    def __post_init__(self, core_hp: int = 30) -> None:
        """Initialize runtime collaborators, wave state, the core, and power.

        Attributes such as `power_grid`, `waves`, and `wave_index` are runtime
        state. The core is added to the building list here, so a passed-in
        `buildings` list is extended in place.
        """
        self.power_grid = PowerGrid()
        self.wave_index = 0
        # The upcoming wave index exists during planning, but its clock must
        # not start until the player explicitly ends the day.
        self.wave_runner: WaveRunner | None = None
        self._projectiles: list[TowerProjectile] = []
        self._next_projectile_id = 1
        self.next_building_id = max(
            (building.id for building in self.buildings), default=0
        ) + 1
        self.next_enemy_id = max(
            (enemy.id for enemy in self.enemies if enemy.id > 0), default=0
        ) + 1
        self.result_message = ""
        self.latest_power_report = PowerReport(0, 0, 0, 1.0)
        # Intel is static per wave; cache it lazily and rebuild if callers
        # replace the public `waves` tuple (existing tests do this).
        self._unlocked_intel_waves: set[int] = set()
        self._intel_cache_source: tuple[Wave, ...] | None = None
        self._wave_intel_full: tuple[WaveIntel, ...] = ()
        self._wave_intel_preview: tuple[WaveIntel, ...] = ()
        core = Core(self._next_id(), self.grid_map.core_position)
        self._core = core
        # Custom starting health may exceed the default in scenarios/tests.
        core.max_hp = max(core.max_hp, core_hp)
        self.core_hp = core_hp
        # Match the map's reservation, including custom core dimensions.
        core.footprint = self.grid_map.core_footprint
        self._add_building(core)
        self.recalculate_power()

    def validate_state(self) -> None:
        """Raise ``AssertionError`` when core invariants are inconsistent.

        This diagnostic is intended for tests and debugging only; the normal
        simulation never calls it. It validates resources, entity identity and
        ID uniqueness, wave bounds, and the DAY/NIGHT runner relationship while
        still allowing test fixtures that inject enemies with ``id == 0``.
        """
        for value, label in (
            (self.gold, "Gold"),
            (self.debt, "Debt"),
            (self.core_hp, "Core HP"),
        ):
            assert (
                isinstance(value, int)
                and not isinstance(value, bool)
                and value >= 0
            ), f"{label} must be a non-negative integer."
        elapsed = float(self.elapsed_seconds)
        assert isfinite(elapsed) and elapsed >= 0, (
            "Elapsed seconds must be finite and non-negative."
        )
        assert isinstance(self.waves, tuple) and all(
            isinstance(wave, Wave) for wave in self.waves
        ), "Waves must be a tuple of Wave instances."
        assert (
            isinstance(self.wave_index, int)
            and not isinstance(self.wave_index, bool)
            and 0 <= self.wave_index <= len(self.waves)
        ), "Wave index is out of range."

        cores = [building for building in self.buildings if isinstance(building, Core)]
        assert len(cores) == 1, "State must contain exactly one core."
        assert cores[0] is self._core, "The core entity does not match _core."
        building_ids = [building.id for building in self.buildings]
        assert len(building_ids) == len(set(building_ids)), (
            "Building IDs must be unique."
        )
        assert all(
            isinstance(building_id, int)
            and not isinstance(building_id, bool)
            and building_id > 0
            for building_id in building_ids
        ), "Building IDs must be positive integers."
        assert self.next_building_id > max(building_ids, default=0), (
            "next_building_id must exceed every current building ID."
        )

        assert all(isinstance(enemy, Enemy) for enemy in self.enemies), (
            "Enemies must contain Enemy instances."
        )
        positive_enemy_ids = [enemy.id for enemy in self.enemies if enemy.id > 0]
        assert len(positive_enemy_ids) == len(set(positive_enemy_ids)), (
            "Assigned enemy IDs must be unique."
        )
        assert self.next_enemy_id > max(positive_enemy_ids, default=0), (
            "next_enemy_id must exceed every assigned enemy ID."
        )

        assert isinstance(self.phase, GamePhase), "Phase must be a GamePhase value."
        if self.phase == GamePhase.DAY:
            assert self.wave_runner is None, "DAY must not keep a wave runner."
        elif self.phase == GamePhase.NIGHT:
            assert self.wave_runner is not None, "NIGHT requires a wave runner."

    @classmethod
    def from_level(cls, level: "LevelDefinition") -> "GameState":
        """Create a game using a level's map, waves, and starting resources."""
        return cls(
            level.grid_map,
            gold=level.starting_gold,
            core_hp=level.starting_core_hp,
            waves=level.waves,
            intel_price=level.intel_price,
        )

    @property
    def core_hp(self) -> int:
        """Expose core health without duplicating the core entity's state."""
        return self._core.hp

    @core_hp.setter
    def core_hp(self, value: int) -> None:
        """Preserve existing core_hp assignments used by scenarios and tests."""
        self._core.current_hp = value

    @property
    def is_finished(self) -> bool:
        """Return whether a terminal phase or existing result ends the run."""
        return (
            self.phase in (GamePhase.VICTORY, GamePhase.DEFEAT)
            or bool(self.result_message)
        )

    @property
    def waiting_for_next_wave(self) -> bool:
        """Return whether an unfinished game has a wave ready to settle.

        Spawning must be complete and no enemies may remain before
        `end_wave()` is allowed. A finished game or destroyed core is never
        ready for settlement.
        """
        if (
            self.is_finished
            or self.core_hp <= 0
            or self.phase != GamePhase.NIGHT
            or self.wave_runner is None
        ):
            return False
        return self.wave_runner.is_complete and not self.enemies

    @property
    def current_wave_name(self) -> str:
        """Return the current wave name, or fixed text after all waves finish."""
        if self.wave_index >= len(self.waves):
            return "No more waves"
        return self.waves[self.wave_index].name

    def _ensure_intel_cache(self) -> None:
        """Rebuild derived intel when the public wave tuple changes.

        Waves are static during normal play, but tests and scenarios may
        replace ``game.waves`` directly. Identity invalidation keeps cached
        intel consistent without exposing mutation of private state.
        """
        if self._intel_cache_source is self.waves:
            return
        full = tuple(
            build_wave_intel(
                wave,
                index,
                self.grid_map.spawn_entrances,
                self.grid_map.path.points,
                self.grid_map.path.length,
            )
            for index, wave in enumerate(self.waves)
        )
        self._wave_intel_full = full
        self._wave_intel_preview = tuple(
            preview_wave_intel(intel) for intel in full
        )
        self._intel_cache_source = self.waves

    def wave_intel(self) -> WaveIntel | None:
        """Return free coarse intel for the current wave, if one exists.

        Free intel never spends gold and never exposes detailed counts,
        timing, or route geometry. It is safe for presentation to read every
        frame.
        """
        self._ensure_intel_cache()
        if self.wave_index >= len(self._wave_intel_preview):
            return None
        return self._wave_intel_preview[self.wave_index]

    def detailed_wave_intel(self) -> WaveIntel | None:
        """Return purchased detailed intel, or None before the wave unlock.

        Unlocks are permanent per wave and are charged by buy_wave_intel().
        Indices already unlocked are never charged again.
        """
        self._ensure_intel_cache()
        if self.wave_index not in self._unlocked_intel_waves:
            return None
        if self.wave_index >= len(self._wave_intel_full):
            return None
        return self._wave_intel_full[self.wave_index]

    def snapshot(self) -> GameSnapshot:
        """Return the single read-only data source for presentation layers.

        GUI and text code should call this method when they need to inspect
        state. Command methods such as `build()`, `step()`, and `end_wave()`
        remain the only supported way for external code to change gameplay.
        """
        return GameSnapshot(
            width=self.grid_map.width,
            height=self.grid_map.height,
            status=self.status_snapshot(),
            board=self.board_snapshot(),
            cell_size=1.0,
            distance_metric=DISTANCE_METRIC,
            entrances=self.grid_map.spawn_entrances,
            events=self._last_events,
        )

    @property
    def events(self) -> tuple[GameEvent, ...]:
        """Return immutable events produced by the latest public command."""
        return self._last_events

    def _record_event(self, event: GameEvent) -> None:
        """Append an event while keeping the public event view immutable."""
        self._last_events = (*self._last_events, event)

    def status_snapshot(self) -> GameStatus:
        """Return the current top-level game status without mutable entities."""
        report = self.latest_power_report
        return GameStatus(
            gold=self.gold,
            debt=self.debt,
            core_hp=self.core_hp,
            elapsed_seconds=self.elapsed_seconds,
            wave_index=self.wave_index,
            current_wave_name=self.current_wave_name,
            waiting_for_next_wave=self.waiting_for_next_wave,
            is_finished=self.is_finished,
            result_message=self.result_message,
            phase=self.phase,
            free_intel=self.wave_intel(),
            detailed_intel=self.detailed_wave_intel(),
            intel_price=self.intel_price,
            power=PowerSnapshot(
                connected_count=report.connected_count,
                total_supply=report.total_supply,
                total_demand=report.total_demand,
                efficiency=report.efficiency,
            ),
        )

    def board_snapshot(self) -> tuple[tuple[CellSnapshot, ...], ...]:
        """Return a row-major immutable snapshot of the whole board."""
        enemies_by_position = self._enemy_snapshots_by_position()
        return tuple(
            tuple(
                self._cell_snapshot(Position(x, y), enemies_by_position)
                for x in range(self.grid_map.width)
            )
            for y in range(self.grid_map.height)
        )

    def cell_snapshot(self, position: Position) -> CellSnapshot:
        """Return a read-only snapshot for one in-bounds map cell.

        Raises:
            ValueError: The requested position is outside the map.
        """
        if not self.grid_map.in_bounds(position):
            raise ValueError(f"Position is out of bounds: {position}")
        return self._cell_snapshot(position, self._enemy_snapshots_by_position())

    def _cell_snapshot(
        self,
        position: Position,
        enemies_by_position: dict[Position, tuple[EnemySnapshot, ...]],
    ) -> CellSnapshot:
        """Build one cell snapshot from precomputed occupant lookups."""
        building = self.building_at(position)
        return CellSnapshot(
            position=position,
            terrain=self._terrain_at(position),
            is_buildable=self.grid_map.is_buildable(position) and building is None,
            building=self._building_snapshot(building) if building is not None else None,
            enemies=enemies_by_position.get(position, ()),
        )

    def _terrain_at(self, position: Position) -> str:
        """Return the static terrain label for a map position.

        The order mirrors the existing render priority for static layers.
        Dynamic occupants are intentionally excluded and appear separately in
        `CellSnapshot.building` and `CellSnapshot.enemies`.
        """
        if self.grid_map.is_core(position):
            return "core"
        if self.grid_map.is_route(position):
            return "route"
        if self.grid_map.is_mine_site(position):
            return "mine_site"
        if self.grid_map.is_high_ground(position):
            return "high_ground"
        if self.grid_map.is_illegal(position):
            return "illegal"
        return "empty"

    def _building_snapshot(self, building: Building) -> BuildingSnapshot:
        """Copy mutable building state into a presentation-safe value object."""
        tower = building if isinstance(building, Tower) else None
        return BuildingSnapshot(
            id=building.id,
            kind=self._building_kind(building),
            name=building.name,
            symbol=getattr(type(building), "SYMBOL", "?"),
            position=building.position,
            hp=building.hp,
            max_hp=building.max_hp,
            cost=building.cost,
            power_supply=building.power_supply,
            power_draw=building.power_draw,
            connected_to_grid=building.connected_to_grid,
            power_source_id=building.power_source_id,
            power_priority=building.power_priority,
            power_efficiency=building.power_efficiency,
            efficiency=building.efficiency,
            needs_repair=building.needs_repair,
            width=building.width,
            height=building.height,
            center=building.center,
            range=tower.range if tower is not None else None,
            damage=tower.damage if tower is not None else None,
            cooldown_remaining=tower.cooldown_remaining if tower is not None else None,
            is_overloaded=tower.is_overloaded if tower is not None else False,
            repair_cost=building.repair_cost,
            target_enemy_id=tower.target_enemy_id if tower is not None else None,
            health_efficiency=building.health_efficiency,
            transmission_efficiency=building.transmission_efficiency,
            effective_power_supply=building.effective_power_supply,
            splash_radius=(
                building.SPLASH_RADIUS if isinstance(building, CannonTower) else None
            ),
            splash_damage_ratio=(
                building.SPLASH_DAMAGE_RATIO
                if isinstance(building, CannonTower) else None
            ),
        )

    def _building_kind(self, building: Building) -> str:
        """Return the stable command/API key for a building instance."""
        for building_type, kind in BUILDING_KIND_BY_TYPE:
            if isinstance(building, building_type):
                return kind
        return type(building).__name__

    def _enemy_snapshots_by_position(self) -> dict[Position, tuple[EnemySnapshot, ...]]:
        """Group active enemies by their rendered route cell."""
        grouped: dict[Position, list[EnemySnapshot]] = {}
        for enemy in self.enemies:
            if not enemy.is_alive:
                continue

            active_path = enemy.active_path(self.grid_map.path)
            world_position = enemy.world_position_on_route(active_path)
            position = world_position.cell
            grouped.setdefault(position, []).append(
                EnemySnapshot(
                    id=enemy.id,
                    name=enemy.name,
                    position=position,
                    hp=enemy.hp,
                    max_hp=enemy.max_hp,
                    speed=enemy.speed,
                    damage_to_core=enemy.damage_to_core,
                    reward=enemy.reward,
                    path_progress=enemy.path_progress,
                    is_slowed=enemy.is_slowed,
                    world_position=world_position,
                    armor=enemy.armor,
                    attack_range=enemy.attack_range,
                    attack_damage=enemy.attack_damage,
                    path=active_path.points,
                    breach_target_id=enemy.breach_target_id,
                    target_building_id=enemy.target_building_id,
                    entrance_index=enemy.entrance_index,
                    distance_traveled=enemy.distance_traveled,
                )
            )

        return {
            position: tuple(enemies)
            for position, enemies in grouped.items()
        }

    def _build_candidate(self, kind: str, position: Position) -> Building:
        """Create an uncommitted candidate without spending an entity ID.

        A type's FOOTPRINT determines its geometry. The anchor may be any
        small cell; it need not align to the former three-cell tile spacing.
        High-ground bonuses require the entire rectangle to be on high ground.
        """
        if not isinstance(kind, str):
            raise ValueError("Building kind must be a string.")
        if not isinstance(position, Position):
            raise ValueError("Building position must be a grid Position.")
        building = create_building(kind, self.next_building_id, position)
        if isinstance(building, Tower) and all(
            self.grid_map.is_high_ground(cell) for cell in building.occupied_cells()
        ):
            building.range += building.HIGH_GROUND_BONUS
        return building

    def _validate_placement(self, kind: str, building: Building) -> None:
        """Validate the full rectangle and command state before any mutation.

        Both preview_build() and build() use this rule source. A preview is
        advisory: build() rechecks current occupancy and gold to avoid relying
        on a result that may be stale after another player command.
        """
        if self.is_finished or self.core_hp <= 0:
            raise ValueError("Cannot build after the game has ended.")
        cells = building.occupied_cells()
        for cell in cells:
            if not self.grid_map.is_buildable(cell):
                raise ValueError(f"Position is not buildable: {cell}")
            if self.building_at(cell) is not None:
                raise ValueError(f"Position is already occupied: {cell}")
        if self._enemy_in_footprint(building):
            raise ValueError("A living enemy occupies the building footprint.")
        if kind == "mine" and not all(self.grid_map.is_mine_site(cell) for cell in cells):
            raise ValueError("Mines must fit entirely within mine sites.")
        if kind != "mine" and any(self.grid_map.is_mine_site(cell) for cell in cells):
            raise ValueError("Only mines can be built on mine sites.")
        if self.gold < building.cost:
            raise ValueError(f"Not enough gold. Need {building.cost}, have {self.gold}.")

    def preview_build(self, kind: str, position: Position) -> BuildPreview:
        """Return placement validity and authoritative potential ranges without mutation.

        Illegal placement, insufficient gold and terminal games return an
        invalid preview. Unknown kinds or malformed arguments raise ValueError
        because no valid candidate geometry can be determined. Successful
        previews use an empty reason. Ranges remain available for invalid
        positions so the GUI can explain a rejected placement. Tower range
        uses the same candidate as build(), and transmission reach uses this
        game's configured grid radius. The returned value is immutable.
        """
        building = self._build_candidate(kind, position)
        reason = ""
        try:
            self._validate_placement(kind, building)
        except ValueError as exc:
            reason = str(exc)
        return BuildPreview(
            kind=kind, position=position, width=building.width, height=building.height,
            occupied_cells=building.occupied_cells(), is_valid=not reason, reason=reason,
            center=building.center,
            attack_range=building.range if isinstance(building, Tower) else None,
            power_radius=self.power_grid.connection_radius if building.TRANSMITS_POWER else None,
        )

    def build(self, kind: str, position: Position) -> Building:
        """Place a building using a top-left small-cell anchor.

        The whole footprint must be in bounds, unoccupied and outside roads,
        blocked ground and the core reservation. Mines must fit entirely in
        mine terrain; other buildings cannot overlap it. A tower receives the
        high-ground range bonus only when its entire footprint is on high ground.

        Raises ValueError for invalid kinds/positions, illegal placement,
        insufficient gold or a terminal game. Rejection and previewing never
        spend gold, allocate IDs or alter power. Success spends the cost,
        allocates one ID, adds the entity and refreshes power immediately.
        """
        building = self._build_candidate(kind, position)
        self._validate_placement(kind, building)
        self._next_id()
        self.gold -= building.cost
        self._add_building(building)
        self.recalculate_power()
        self._replan_all_enemies()
        return building

    def set_power_priority(
        self, building_id: int, priority: PowerPriority | str
    ) -> None:
        """Set the supply-allocation tier for a connected consumer.

        Priority changes are available during both DAY and NIGHT. Sources,
        relays, and the core have no power demand, so assigning them a tier is
        rejected instead of creating a setting with no observable effect.
        """
        if self.is_finished or self.core_hp <= 0:
            raise ValueError("Cannot change power priority after the game has ended.")
        if (
            isinstance(building_id, bool)
            or not isinstance(building_id, int)
            or building_id <= 0
        ):
            raise ValueError("Building ID must be a positive integer.")
        building = next(
            (candidate for candidate in self.buildings if candidate.id == building_id),
            None,
        )
        if building is None:
            raise ValueError(f"Building not found: {building_id}")
        if building.power_draw <= 0:
            raise ValueError("Only power-consuming buildings have a priority.")
        try:
            selected = priority if isinstance(priority, PowerPriority) else PowerPriority(priority)
        except (TypeError, ValueError) as exc:
            raise ValueError(f"Unknown power priority: {priority}") from exc
        building.power_priority = selected
        self.recalculate_power()

    def repair_building(self, building_id: int) -> int:
        """Pay gold to instantly restore any existing building to full HP.

        Each missing HP costs five gold for the core and one for other
        buildings. DAY and NIGHT both allow repairs,
        including recovery of zero-HP non-core buildings left on the map.
        Returns the gold spent and refreshes power immediately on success.
        Overload timers, debt, and settlement service markers are unchanged.

        Raises ValueError for a non-positive/non-integer ID (including bool),
        missing building, full health, insufficient gold, destroyed core, or
        ended game. Rejected calls leave all state unchanged. Repairing a
        destroyed core cannot undo defeat, even before the next step().
        """
        if self.is_finished or self.core_hp <= 0:
            raise ValueError("Cannot repair after the game has ended.")
        if (
            isinstance(building_id, bool)
            or not isinstance(building_id, int)
            or building_id <= 0
        ):
            raise ValueError("Building ID must be a positive integer.")
        building = next(
            (building for building in self.buildings if building.id == building_id),
            None,
        )
        if building is None:
            raise ValueError(f"Building not found: {building_id}")
        if self._enemy_in_footprint(building):
            raise ValueError("A living enemy occupies the building footprint.")
        cost = building.repair_cost
        if cost == 0:
            raise ValueError("Building is already at full health.")
        if self.gold < cost:
            raise ValueError(f"Not enough gold. Need {cost}, have {self.gold}.")

        was_destroyed = building.is_destroyed
        self.gold -= cost
        building.repair()
        self.recalculate_power()
        if was_destroyed:
            self._replan_all_enemies()
        return cost

    def sell_building(self, building_id: int) -> int:
        """Sell any non-core building and refund part of its build cost.

        The core cannot be sold. Selling removes the building immediately,
        refunds ``round(cost * SELL_REFUND_RATIO)`` gold, and recalculates power
        so downstream buildings may disconnect. Towers, mines, power plants,
        and power nodes are all sellable. Overload markers and debt are left
        unchanged. Unlike ``demolish_tower()``, this command refunds gold and
        rejects an ended game.

        Args:
            building_id: Positive integer ID of an existing non-core building.
                Booleans and non-integers are rejected.

        Returns:
            The gold refunded to the player.

        Raises:
            ValueError: The game has ended, the core is destroyed, the ID is
                not a positive integer, the building does not exist, or the
                target is the core. Rejected calls leave all state unchanged.
        """
        if self.is_finished or self.core_hp <= 0:
            raise ValueError("Cannot sell after the game has ended.")
        if (
            isinstance(building_id, bool)
            or not isinstance(building_id, int)
            or building_id <= 0
        ):
            raise ValueError("Building ID must be a positive integer.")
        building = next(
            (building for building in self.buildings if building.id == building_id),
            None,
        )
        if building is None:
            raise ValueError(f"Building not found: {building_id}")
        if isinstance(building, Core):
            raise ValueError("The core cannot be sold.")

        refund = round(building.cost * self.SELL_REFUND_RATIO)
        self.buildings = [
            building for building in self.buildings if building.id != building_id
        ]
        self.gold += refund
        self.recalculate_power()
        self._replan_all_enemies()
        return refund

    def buy_wave_intel(self) -> str:
        """Unlock detailed intel for the current wave and return its briefing.

        The string return preserves the existing GUI/text contract. Structured
        details become available through ``detailed_wave_intel()`` and
        ``snapshot().status.detailed_intel`` after the first successful call.

        Returns:
            The current wave's `briefing`; returns `"No incoming wave."` when
            no waves remain.

        Raises:
            ValueError: The game has ended, the core is destroyed, or current
                gold is below ``intel_price``. Rejected calls leave state
                unchanged.

        Note:
            Unlocks are permanent per wave. Calling this again for the same
            wave returns the briefing without charging gold. When no waves
            remain in a non-terminal state, it returns ``"No incoming wave."``
            without charging.
        """
        if self.is_finished or self.core_hp <= 0:
            raise ValueError("Cannot buy intel after the game has ended.")
        # Check availability before charging so an empty schedule is free.
        if self.wave_index >= len(self.waves):
            return "No incoming wave."

        briefing = self.waves[self.wave_index].briefing
        if self.wave_index in self._unlocked_intel_waves:
            return briefing

        if self.gold < self.intel_price:
            raise ValueError("Not enough gold to buy intel.")
        self.gold -= self.intel_price
        self._unlocked_intel_waves.add(self.wave_index)
        return briefing

    def core_overdraft(self, gold_amount: int = 40) -> None:
        """Immediately add gold while increasing debt by 1.35x.

        Args:
            gold_amount: Positive integer gold gain, defaulting to 40.
                Booleans and floats are not accepted.

        Raises:
            ValueError: The game has ended, the core is destroyed, the amount
                is not a positive integer, or its debt calculation overflows.
                Rejected calls leave all state unchanged.

        Side effects:
            Increases `gold` and `debt`; interest is settled in `end_wave()`.
        """
        if self.is_finished or self.core_hp <= 0:
            raise ValueError("Cannot overdraft after the game has ended.")
        if (
            isinstance(gold_amount, bool)
            or not isinstance(gold_amount, int)
            or gold_amount <= 0
        ):
            raise ValueError("Overdraft amount must be a positive integer.")
        # Calculate before spending so overflow cannot leave a partial update.
        try:
            debt_increase = round(gold_amount * 1.35)
        except OverflowError:
            raise ValueError("Overdraft amount is too large to calculate debt.") from None

        self.gold += gold_amount
        self.debt += debt_increase

    def repay_debt(self, amount: int) -> None:
        """Use gold to reduce outstanding debt during the planning phase.

        Args:
            amount: Positive integer amount to repay. Booleans and floats are
                not accepted.

        Raises:
            ValueError: The game has ended, the core is destroyed, the game is
                not in DAY, the amount is invalid, or the player lacks enough
                gold or debt to cover the requested repayment. Rejected calls
                leave all state unchanged.

        Side effects:
            Decreases `gold` and `debt` by the same amount.
        """
        if self.is_finished or self.core_hp <= 0:
            raise ValueError("Cannot repay debt after the game has ended.")
        if self.phase != GamePhase.DAY:
            raise ValueError("Debt can only be repaid during DAY.")
        if isinstance(amount, bool) or not isinstance(amount, int) or amount <= 0:
            raise ValueError("Debt repayment amount must be a positive integer.")
        if amount > self.gold:
            raise ValueError(f"Not enough gold. Need {amount}, have {self.gold}.")
        if amount > self.debt:
            raise ValueError(f"Repayment exceeds debt. Debt is {self.debt}.")

        self.gold -= amount
        self.debt -= amount

    def overload_tower(self, building_id: int, seconds: float = 8.0) -> None:
        """Temporarily overload a tower and register repair/debt costs.

        Args:
            building_id: Positive integer ID of the target tower, not a boolean.
            seconds: Finite positive int or float duration in logical seconds,
                defaulting to 8. Booleans are not accepted.

        Raises:
            ValueError: The game has ended, the core is destroyed, the ID or
                duration is invalid, the tower is destroyed, disconnected, or
                already overloaded, or no tower with that ID exists.
                Rejected calls leave all state unchanged.

        Side effects:
            Starts the tower's overload timer, marks it for repair, and adds
            10 debt. A tower must be connected and cannot be overloaded again
            until its current overload window has ended.
        """
        if self.is_finished or self.core_hp <= 0:
            raise ValueError("Cannot overload a tower after the game has ended.")
        if (
            isinstance(building_id, bool)
            or not isinstance(building_id, int)
            or building_id <= 0
        ):
            raise ValueError("Tower ID must be a positive integer.")
        if isinstance(seconds, bool) or not isinstance(seconds, (int, float)):
            raise ValueError("Overload duration must be a finite positive number.")
        try:
            duration = float(seconds)
        except OverflowError:
            raise ValueError("Overload duration must be a finite positive number.") from None
        if not isfinite(duration) or duration <= 0:
            raise ValueError("Overload duration must be a finite positive number.")

        tower = self.find_tower(building_id)
        if tower.is_destroyed:
            raise ValueError("Cannot overload a destroyed tower.")
        if not tower.connected_to_grid:
            raise ValueError("Cannot overload a disconnected tower.")
        if tower.is_overloaded:
            raise ValueError("Tower is already overloaded.")
        tower.overload(duration)
        tower.needs_repair = True
        self.debt += 10

    def set_tower_target(self, tower_id: int, enemy_id: int) -> None:
        """Force one tower to attack a specific enemy before auto-selection.

        The manual target is honored only while it stays alive and inside the
        tower's range; otherwise the tower clears it and falls back to automatic
        target selection on its next attack.

        Args:
            tower_id: Positive integer ID of an existing tower. Booleans are
                rejected.
            enemy_id: Positive integer ID of an existing living enemy. Booleans
                are rejected.

        Raises:
            ValueError: The game has ended, the core is destroyed, either ID is
                not a positive integer, the tower does not exist, or the enemy
                does not exist or is already dead. Rejected calls leave all
                state unchanged.
        """
        if self.is_finished or self.core_hp <= 0:
            raise ValueError("Cannot set a target after the game has ended.")
        if (
            isinstance(tower_id, bool)
            or not isinstance(tower_id, int)
            or tower_id <= 0
        ):
            raise ValueError("Tower ID must be a positive integer.")
        if (
            isinstance(enemy_id, bool)
            or not isinstance(enemy_id, int)
            or enemy_id <= 0
        ):
            raise ValueError("Enemy ID must be a positive integer.")
        tower = self.find_tower(tower_id)
        enemy = next(
            (enemy for enemy in self.enemies if enemy.id == enemy_id and enemy.is_alive),
            None,
        )
        if enemy is None:
            raise ValueError(f"Enemy not found: {enemy_id}")
        tower.target_enemy_id = enemy_id

    def clear_tower_target(self, tower_id: int) -> None:
        """Remove a tower's manual target so it resumes automatic selection.

        Args:
            tower_id: Positive integer ID of an existing tower. Booleans are
                rejected.

        Raises:
            ValueError: The game has ended, the core is destroyed, the ID is not
                a positive integer, or the tower does not exist. Rejected calls
                leave all state unchanged.
        """
        if self.is_finished or self.core_hp <= 0:
            raise ValueError("Cannot clear a target after the game has ended.")
        if (
            isinstance(tower_id, bool)
            or not isinstance(tower_id, int)
            or tower_id <= 0
        ):
            raise ValueError("Tower ID must be a positive integer.")
        tower = self.find_tower(tower_id)
        tower.target_enemy_id = None

    def start_next_wave(self) -> None:
        """End the current DAY and start the upcoming NIGHT.

        This also starts the first night: initialization deliberately leaves
        the game in DAY with no runner. After later nights, end_wave() advances
        wave_index and returns to DAY. Starting never settles costs, advances
        the wave index, or generates enemies; the next step() does that.

        Raises:
            ValueError: The game has ended, the core is destroyed, the phase
                is not DAY, a runner already exists, no waves remain, or a
                spawn group references an invalid entrance. Rejected calls
                leave all state unchanged. Only final settlement grants
                victory.
        """
        if self.is_finished or self.core_hp <= 0:
            raise ValueError("Cannot start a wave after the game has ended.")
        if self.phase != GamePhase.DAY or self.wave_runner is not None:
            raise ValueError("Settle the current wave before starting the next wave.")
        if self.wave_index >= len(self.waves):
            raise ValueError("No waves remain to start.")
        wave = self.waves[self.wave_index]
        entrance_count = len(self.grid_map.spawn_entrances)
        for group in wave.groups:
            if (
                isinstance(group.entrance, bool)
                or not isinstance(group.entrance, int)
                or group.entrance < 0
                or group.entrance >= entrance_count
            ):
                raise ValueError(
                    f"Wave group entrance must be between 0 and {entrance_count - 1}."
                )
        self.wave_runner = WaveRunner(wave)
        self.phase = GamePhase.NIGHT

    def end_wave(self) -> str:
        """Settle income, interest, and repairs, then advance the wave index.

        Returns:
            A settlement summary intended for the text interface.

        Raises:
            ValueError: The game has ended, the core is destroyed, there is no
                active wave, spawning is incomplete, or enemies remain.
                Rejected calls leave all state unchanged.

        Side effects:
            The current wave rewards base gold; mines produce gold at current
            efficiency, debt charges 12% interest, and each repair-marked
            building costs 5 gold. If those costs exceed the available
            settlement gold, gold is clamped to zero and the unpaid shortfall
            becomes additional debt. Repair markers are cleared, `wave_index`
            advances, and the runner is cleared. Other nights return to DAY for
            unlimited planning; the final wave's settlement records VICTORY.
            Defeat is handled by `step()` and cannot be settled. Wave
            settlement clears overload service markers but does not restore
            HP; use repair_building().
        """
        if self.is_finished or self.core_hp <= 0:
            raise ValueError("Cannot settle a wave after the game has ended.")
        if self.phase != GamePhase.NIGHT or self.wave_runner is None:
            raise ValueError("No active wave to settle.")
        if not self.waiting_for_next_wave:
            raise ValueError("Cannot settle until spawning is complete and no enemies remain.")

        wave = self.waves[self.wave_index]
        base_reward = wave.reward
        mine_income = sum(
            building.collect_income()
            for building in self.buildings
            if isinstance(building, Mine)
        )
        interest = round(self.debt * 0.12)
        repair_cost = sum(5 for building in self.buildings if building.needs_repair)
        settlement_gold = self.gold + base_reward + mine_income
        settlement_cost = interest + repair_cost
        unpaid_cost = max(0, settlement_cost - settlement_gold)

        self.gold = max(0, settlement_gold - settlement_cost)
        self.debt += unpaid_cost

        for building in self.buildings:
            # After costs are settled, repair state resets for the next wave.
            building.needs_repair = False

        self.wave_index += 1
        self.wave_runner = None

        if self.wave_index >= len(self.waves):
            self.phase = GamePhase.VICTORY
            self.result_message = "Victory. All waves cleared."
        else:
            # Settlement and starting are separate commands. This preserves
            # a planning window and prevents another night starting by itself.
            self.phase = GamePhase.DAY

        return (
            f"Wave ended. Reward +{base_reward}, "
            f"Mine income +{mine_income}, "
            f"interest -{interest}, repairs -{repair_cost}, "
            f"unpaid +{unpaid_cost}, gold {self.gold}, debt {self.debt}."
        )

    def step(self, seconds: float) -> None:
        """Advance the simulation using fixed-size logical slices.

        A public call may use any finite duration, but all gameplay systems see
        slices no larger than ``FIXED_STEP_SECONDS``. Whole slices always use
        exactly ``FIXED_STEP_SECONDS``; a final remainder advances the exact
        leftover time. This makes combat, spawning and movement independent of
        the caller's frame size, so ``step(1.0)`` matches twenty ``step(0.05)``
        calls with the same sub-step sequence.
        """
        if isinstance(seconds, bool) or not isinstance(seconds, (int, float)):
            raise ValueError("Step duration must be a finite non-negative number.")
        try:
            duration = float(seconds)
        except OverflowError:
            raise ValueError("Step duration must be a finite non-negative number.") from None
        if not isfinite(duration) or duration < 0:
            raise ValueError("Step duration must be a finite non-negative number.")

        self._last_events = ()
        if duration == 0:
            self._step_once(0.0)
            return

        full_steps = floor(duration / self.FIXED_STEP_SECONDS + self.TIME_EPSILON)
        for _ in range(full_steps):
            self._step_once(self.FIXED_STEP_SECONDS)
        remainder = duration - full_steps * self.FIXED_STEP_SECONDS
        if remainder > self.TIME_EPSILON:
            self._step_once(remainder)

    def _step_once(self, delta: float) -> None:
        """Advance one already-validated fixed logical slice.

        Args:
            delta: Non-negative logical seconds for this slice. ``step()``
                guarantees it never exceeds ``FIXED_STEP_SECONDS``; zero is
                allowed so callers can process night events scheduled at zero.

        Order:
            Advance existing tower projectiles, spawn due enemies, recalculate
            power, launch new tower attacks, advance enemies, resolve projectile
            impacts, and finally resolve enemy attacks on buildings.
            This lets towers respond to newly spawned enemies while impacts use
            the enemies' updated positions at the fixed-step boundary.

        Side effects:
            Changes the shared logical clock, wave runner state, building
            cooldowns, enemy health and positions, gold, and core health. The
            same ``delta`` is passed to every time-dependent subsystem, so the
            GameState clock remains the single simulation time source.

        DAY and finished games leave the clock, cooldowns, overload/slow
        timers, and spawning unchanged. Public input validation belongs to
        ``step()`` so invalid requests are rejected before this method runs.
        """
        if self.is_finished:
            return

        # A destroyed core takes precedence over planning or further combat.
        # This also handles states constructed with zero starting health.
        if self.core_hp <= 0:
            self._enter_defeat()
            return
        if self.phase == GamePhase.DAY:
            return

        # Advance the authoritative clock with the exact logical delta. The
        # previous integer rounding caused repeated 0.05-second steps to lose
        # time even though enemies and cooldowns were already using floats.
        self.elapsed_seconds += delta

        self._advance_projectiles(delta)

        if self.wave_runner is not None:
            for enemy in self.wave_runner.step(delta):
                enemy.id = self._next_enemy_id()
                entrance = self.grid_map.spawn_entrances[enemy.entrance_index]
                enemy.route = RoutePath((entrance.center,))
                enemy.path_progress = 0.0
                self.enemies.append(enemy)
                self._assign_enemy_path(enemy)
                self._record_event(GameEvent(
                    GameEventType.ENEMY_SPAWNED,
                    target_id=enemy.id,
                    position=entrance.center,
                ))

        before_power = self._connected_state()
        self.recalculate_power()
        self._record_power_connection_changes(before_power)
        self._towers_attack(delta)
        self._refresh_saboteur_targets()
        self._advance_enemies(delta)
        if self.core_hp > 0:
            self._resolve_projectiles()
            self._enemies_attack_buildings(delta)
            before_power = self._connected_state()
            self.recalculate_power()
            self._record_power_connection_changes(before_power)

        if self.core_hp <= 0:
            self._enter_defeat()

    def _enter_defeat(self) -> None:
        """Record the single DEFEAT transition without discarding the board."""
        self.core_hp = 0
        self.phase = GamePhase.DEFEAT
        self.result_message = "Defeat. The core was destroyed."

    def _connected_state(self) -> dict[int, bool]:
        """Return current connectivity by building ID for change detection."""
        return {building.id: building.connected_to_grid for building in self.buildings}

    def _record_power_connection_changes(self, before: dict[int, bool]) -> None:
        """Record connectivity transitions since the supplied snapshot."""
        for building in self.buildings:
            if building.id not in before:
                continue
            if before[building.id] == building.connected_to_grid:
                continue
            self._record_event(GameEvent(
                GameEventType.POWER_CONNECTION_CHANGED,
                target_id=building.id,
                position=building.center,
                connected=building.connected_to_grid,
            ))

    def recalculate_power(self) -> PowerReport:
        """Recalculate power and cache the latest summary report."""
        self.latest_power_report = self.power_grid.calculate(self.grid_map, self.buildings)
        return self.latest_power_report

    def building_at(self, position: Position) -> Building | None:
        """Return the first building at a coordinate, or `None` if empty.

        Any occupied small cell resolves to the same building, including
        cells other than its top-left anchor. Legal buildings never overlap.
        """
        for building in self.buildings:
            if building.occupies(position):
                return building
        return None

    def demolish_tower(self, building_id: int) -> Tower:
        """Remove an existing defense tower and refresh grid connectivity.

        The prototype does not refund construction cost. Mines, power
        infrastructure, and the core cannot be removed through this operation.
        """
        tower = self.find_tower(building_id)
        self.buildings = [building for building in self.buildings if building.id != building_id]
        self.recalculate_power()
        self._replan_all_enemies()
        return tower

    def find_tower(self, building_id: int) -> Tower:
        """Find a tower by entity ID without matching non-tower buildings."""
        for building in self.buildings:
            if building.id == building_id and isinstance(building, Tower):
                return building
        raise ValueError(f"Tower not found: {building_id}")

    def _add_building(self, building: Building) -> None:
        """Append a building that has already passed external validation."""
        self.buildings.append(building)

    def _next_id(self) -> int:
        """Allocate a monotonically increasing building ID."""
        building_id = self.next_building_id
        self.next_building_id += 1
        return building_id

    def _next_enemy_id(self) -> int:
        """Allocate a monotonically increasing runtime enemy ID."""
        enemy_id = self.next_enemy_id
        self.next_enemy_id += 1
        return enemy_id

    def _active_enemy_path(self, enemy: Enemy) -> RoutePath:
        """Return the enemy's assigned route or the shared prototype fallback."""
        return enemy.active_path(self.grid_map.path)

    def _enemy_world_position(self, enemy: Enemy) -> WorldPosition:
        """Return the enemy's current continuous position on its active route."""
        return enemy.world_position_on_route(self._active_enemy_path(enemy))

    def _alive_power_buildings(self) -> list[Building]:
        """Return living power plants and nodes for saboteur targeting."""
        return [
            building
            for building in self.buildings
            if isinstance(building, (PowerPlant, PowerNode))
            and not building.is_destroyed
        ]

    def _find_target_building(self, enemy: Enemy) -> Building | None:
        """Resolve an enemy's infrastructure target if it is still alive."""
        if enemy.target_building_id is None:
            return None
        return next(
            (
                building
                for building in self.buildings
                if building.id == enemy.target_building_id
                and not building.is_destroyed
            ),
            None,
        )

    @staticmethod
    def _power_priority(building: Building) -> int:
        """Rank plants before nodes for saboteur target selection."""
        return 0 if isinstance(building, PowerPlant) else 1

    def _plan_to_building(self, enemy: Enemy, current: WorldPosition, target: Building):
        """Plan to a walkable cell within the enemy's attack range of target."""
        goals = cells_within_range(self.grid_map, target.center, enemy.attack_range)
        if not goals:
            return None
        try:
            return find_path(
                self.grid_map,
                self.buildings,
                current.cell,
                enemy_speed=enemy.speed,
                breach_damage=enemy.breach_damage,
                goal_cells=goals,
            )
        except ValueError:
            return None

    def _plan_saboteur_target(self, enemy: Enemy, current: WorldPosition):
        """Choose the nearest reachable plant, then node, for a saboteur."""
        power_buildings = self._alive_power_buildings()
        for target_type in (PowerPlant, PowerNode):
            best = None
            for target in power_buildings:
                if not isinstance(target, target_type):
                    continue
                plan = self._plan_to_building(enemy, current, target)
                if plan is None:
                    continue
                if best is None or plan.time_seconds < best[1].time_seconds:
                    best = (target, plan)
            if best is not None:
                return best
        return None, None

    def _assign_enemy_path(self, enemy: Enemy) -> bool:
        """Plan and assign one enemy's route from its current cell.

        Saboteurs choose a reachable power plant, then node, before falling
        back to the core. A failed plan leaves the enemy stationary with a
        single-point route. Builders and repair commands reject footprints
        containing living enemies, so normal replans start from valid cells.
        """
        current = enemy.world_position_on_route(self._active_enemy_path(enemy))
        plan = None
        target_id = None
        if enemy.targets_power_buildings:
            target, plan = self._plan_saboteur_target(enemy, current)
            if target is not None:
                target_id = target.id

        if plan is None:
            try:
                plan = find_path(
                    self.grid_map,
                    self.buildings,
                    current.cell,
                    enemy_speed=enemy.speed,
                    breach_damage=enemy.breach_damage,
                )
            except ValueError:
                plan = None

        enemy.path_progress = 0.0
        enemy.target_building_id = target_id
        enemy.post_breach_seconds = 0.0
        if plan is None:
            enemy.route = RoutePath((current,))
            enemy.breach_target_id = None
            enemy.stalled = True
            return False

        enemy.route = plan.route.from_current_position(current)
        enemy.breach_target_id = plan.breach_target_id
        blocker = self._find_breach_target(enemy)
        if blocker is not None:
            # The plan includes the entire trip, but the route stops at the
            # first wall. Recompute that wall's cost from live HP at targeting.
            enemy.post_breach_seconds = max(
                0.0,
                plan.time_seconds - plan.route.length / enemy.speed
                - blocker.hp / enemy.breach_damage,
            )
        enemy.stalled = False
        return True

    def _refresh_saboteur_targets(self) -> None:
        """Opportunistically switch saboteurs to higher-priority in-range targets.

        A higher-priority facility (plant over node) preempts an in-range
        target. If the current target is out of range, any in-range facility
        is preferred. Same-priority in-range targets are kept to avoid
        target oscillation.
        """
        alive = self._alive_power_buildings()
        if not alive:
            return
        for enemy in self.enemies:
            if not enemy.is_alive or not enemy.targets_power_buildings:
                continue
            position = self._enemy_world_position(enemy)
            in_range = [
                building
                for building in alive
                if world_distance(position, building.center) <= enemy.attack_range
            ]
            if not in_range:
                continue

            best = min(
                in_range,
                key=lambda building: (
                    self._power_priority(building),
                    world_distance(position, building.center),
                    building.id,
                ),
            )
            current = self._find_target_building(enemy)
            if current is not None and self._in_breach_range(enemy, current):
                if self._power_priority(best) >= self._power_priority(current):
                    continue

            if current is not None and current.id == best.id:
                continue

            enemy.target_building_id = best.id
            enemy.breach_target_id = None
            enemy.post_breach_seconds = 0.0
            enemy.route = RoutePath((position,))
            enemy.path_progress = 0.0
            enemy.stalled = False

    def _replan_all_enemies(self) -> None:
        """Refresh every living enemy after a building or terrain change."""
        for enemy in self.enemies:
            if enemy.is_alive:
                self._assign_enemy_path(enemy)

    def _enemy_in_footprint(self, building: Building) -> bool:
        """Return whether a living enemy currently occupies a building cell."""
        return any(
            enemy.is_alive
            and building.occupies(self._enemy_world_position(enemy).cell)
            for enemy in self.enemies
        )

    def _advance_projectiles(self, seconds: float) -> None:
        """Advance already-launched projectiles by one fixed logical slice."""
        active_enemy_ids = {enemy.id for enemy in self.enemies if enemy.is_alive}
        self._projectiles = [
            projectile for projectile in self._projectiles
            if projectile.target_enemy_id in active_enemy_ids
        ]
        for projectile in self._projectiles:
            projectile.remaining_time = max(
                0.0, projectile.remaining_time - seconds
            )

    def _towers_attack(self, seconds: float) -> None:
        """Tick tower timers and launch available attacks.

        Damage is intentionally deferred to ``_resolve_projectiles()``. A
        tower's cooldown starts at launch, so several projectiles may be in
        flight at the same time.
        """
        for building in self.buildings:
            if not isinstance(building, Tower):
                continue

            building.tick_cooldown(seconds)
            if not building.can_attack():
                continue

            target = self._select_target(building)
            if target is None:
                continue

            damage = building.current_damage()
            target_position = self._enemy_world_position(target)
            distance = world_distance(building.center, target_position)
            projectile_speed = building.current_projectile_speed()
            travel_time = max(
                self.FIXED_STEP_SECONDS,
                distance / projectile_speed,
            )
            projectile_id = self._next_projectile_id
            self._next_projectile_id += 1
            self._projectiles.append(TowerProjectile(
                id=projectile_id,
                tower_id=building.id,
                target_enemy_id=target.id,
                damage=damage,
                remaining_time=travel_time,
                travel_time=travel_time,
                splash_radius=(
                    building.SPLASH_RADIUS
                    if isinstance(building, CannonTower) else 0.0
                ),
                splash_damage_ratio=(
                    building.SPLASH_DAMAGE_RATIO
                    if isinstance(building, CannonTower) else 0.0
                ),
                slow_seconds=2.0 if isinstance(building, SlowTower) else 0.0,
            ))
            self._record_event(GameEvent(
                GameEventType.TOWER_ATTACK,
                source_id=building.id,
                target_id=target.id,
                amount=damage,
                position=target_position,
                projectile_id=projectile_id,
                travel_time=travel_time,
            ))
            building.reset_cooldown()

    def _resolve_projectiles(self) -> None:
        """Apply due projectile impacts in launch order and settle defeats."""
        due = [
            projectile for projectile in self._projectiles
            if projectile.remaining_time <= self.TIME_EPSILON
        ]
        if not due:
            return
        self._projectiles = [
            projectile for projectile in self._projectiles
            if projectile.remaining_time > self.TIME_EPSILON
        ]
        damaged_ids: set[int] = set()
        for projectile in due:
            target = next(
                (
                    enemy for enemy in self.enemies
                    if enemy.id == projectile.target_enemy_id and enemy.is_alive
                ),
                None,
            )
            if target is None:
                continue
            target_position = self._enemy_world_position(target)
            hp_before = target.hp
            target.take_damage(projectile.damage)
            if target.hp < hp_before:
                self._record_event(GameEvent(
                    GameEventType.ENEMY_DAMAGED,
                    source_id=projectile.tower_id,
                    target_id=target.id,
                    amount=hp_before - target.hp,
                    position=target_position,
                    projectile_id=projectile.id,
                ))
                damaged_ids.add(target.id)
            if projectile.splash_radius > 0:
                self._apply_splash_damage(
                    projectile,
                    target,
                    projectile.damage * projectile.splash_damage_ratio,
                    damaged_ids,
                )
            if projectile.slow_seconds > 0 and target.is_alive:
                target.apply_slow(projectile.slow_seconds)

        defeated = [
            enemy for enemy in self.enemies
            if enemy.id in damaged_ids and not enemy.is_alive
        ]
        for enemy in defeated:
            self._record_event(GameEvent(
                GameEventType.ENEMY_DEFEATED,
                target_id=enemy.id,
                amount=enemy.reward,
                position=self._enemy_world_position(enemy),
            ))
        self.gold += sum(enemy.reward for enemy in defeated)
        self.enemies = [enemy for enemy in self.enemies if enemy.is_alive]

    def _apply_splash_damage(
        self,
        projectile: TowerProjectile,
        primary: Enemy,
        damage: float,
        damaged_ids: set[int],
    ) -> None:
        """Damage other living enemies around the cannon's primary target.

        Splash is centered on the primary target's continuous route position
        and is not clipped to the tower's attack range. The primary target is
        excluded so it only receives its full direct hit, and armor is applied
        by `Enemy.take_damage()` for every secondary target.
        """
        origin = self._enemy_world_position(primary)
        for enemy in self.enemies:
            if enemy is primary or not enemy.is_alive:
                continue
            position = self._enemy_world_position(enemy)
            if world_distance(position, origin) <= projectile.splash_radius:
                hp_before = enemy.hp
                enemy.take_damage(damage)
                if enemy.hp < hp_before:
                    damaged_ids.add(enemy.id)
                    self._record_event(GameEvent(
                        GameEventType.ENEMY_DAMAGED,
                        source_id=projectile.tower_id,
                        target_id=enemy.id,
                        amount=hp_before - enemy.hp,
                        position=position,
                        projectile_id=projectile.id,
                    ))

    def _estimated_core_arrival(self, enemy: Enemy) -> float:
        """Estimate seconds until core arrival along the current plan."""
        if enemy.stalled or enemy.speed <= 0:
            return float("inf")
        if enemy.targets_power_buildings and enemy.target_building_id is not None:
            return float("inf")

        path = self._active_enemy_path(enemy)
        remaining = max(0.0, path.length - enemy.path_progress)
        breach_time = 0.0
        if enemy.breach_target_id is not None:
            blocker = self._find_breach_target(enemy)
            if blocker is None or enemy.breach_damage <= 0:
                return float("inf")
            if self._in_breach_range(enemy, blocker):
                remaining = 0.0
            breach_time = blocker.hp / enemy.breach_damage + enemy.post_breach_seconds

        # Only the distance covered before slow expires uses reduced speed.
        slowed_time = min(enemy.slow_seconds_remaining, remaining / enemy.current_speed())
        remaining -= slowed_time * enemy.current_speed()
        return slowed_time + max(0.0, remaining) / enemy.speed + breach_time

    def _select_target(self, tower: Tower) -> Enemy | None:
        """Select a target, preferring a valid manual target when set.

        A manual target from ``set_tower_target()`` wins while it stays alive
        and inside the tower's range. When it becomes invalid the tower clears
        it and prefers the earliest expected core arrival within range.
        Ties favor the nearest enemy, then the lowest runtime ID.

        Range starts at the building's geometric center and ends at the
        enemy's continuous centerline position. world_distance() is the single
        combat-metric boundary; changing it does not change grid adjacency or
        path traversal. Dead enemies await reward cleanup but cannot absorb
        another tower's attack during this same simulation step.
        """
        if tower.target_enemy_id is not None:
            forced = next(
                (
                    enemy for enemy in self.enemies
                    if enemy.id == tower.target_enemy_id
                    and enemy.is_alive
                    and world_distance(
                        tower.center, self._enemy_world_position(enemy)
                    ) <= tower.range
                ),
                None,
            )
            if forced is not None:
                return forced
            # Drop a stale manual target so the tower can resume auto targeting.
            tower.target_enemy_id = None

        best = None
        best_key = None
        for enemy in self.enemies:
            if not enemy.is_alive:
                continue
            distance = world_distance(tower.center, self._enemy_world_position(enemy))
            if distance > tower.range:
                continue
            key = (self._estimated_core_arrival(enemy), distance, enemy.id)
            if best_key is None or key < best_key:
                best, best_key = enemy, key
        return best

    def _find_breach_target(self, enemy: Enemy) -> Building | None:
        """Resolve an enemy's planned breach target if it is still alive."""
        if enemy.breach_target_id is None:
            return None
        return next(
            (
                building
                for building in self.buildings
                if building.id == enemy.breach_target_id
                and not building.is_destroyed
            ),
            None,
        )

    def _in_breach_range(self, enemy: Enemy, building: Building) -> bool:
        """Return whether the enemy is close enough to attack a blocker."""
        return (
            enemy.attack_range > 0
            and world_distance(self._enemy_world_position(enemy), building.center)
            <= enemy.attack_range
        )

    def _advance_enemies(self, seconds: float) -> None:
        """Move enemies toward the core, a breach target, or infrastructure."""
        escaped: list[Enemy] = []
        for enemy in self.enemies:
            if enemy.stalled:
                continue

            if enemy.breach_target_id is not None:
                target = self._find_breach_target(enemy)
                if target is None:
                    self._assign_enemy_path(enemy)
                    continue
                if self._in_breach_range(enemy, target):
                    continue
                enemy.advance(seconds)
                continue

            if enemy.target_building_id is not None:
                target = self._find_target_building(enemy)
                if target is None:
                    self._assign_enemy_path(enemy)
                    continue
                if self._in_breach_range(enemy, target):
                    continue
                enemy.advance(seconds)
                continue

            enemy.advance(seconds)
            if enemy.has_reached_core(self._active_enemy_path(enemy)):
                escaped.append(enemy)

        core_position = self._core.center
        for enemy in escaped:
            self._record_event(GameEvent(
                GameEventType.ENEMY_REACHED_CORE,
                target_id=enemy.id,
                amount=enemy.damage_to_core,
                position=core_position,
            ))
            hp_before = self._core.hp
            self._core.take_damage(enemy.damage_to_core)
            if self._core.hp < hp_before:
                self._record_event(GameEvent(
                    GameEventType.CORE_DAMAGED,
                    source_id=enemy.id,
                    amount=hp_before - self._core.hp,
                    position=core_position,
                ))

        self.enemies = [enemy for enemy in self.enemies if enemy not in escaped]

    def _enemy_attack_candidates(self, enemy: Enemy) -> list[Building]:
        """Return living buildings this enemy type is allowed to attack."""
        if enemy.targets_power_buildings:
            kinds = (PowerPlant, PowerNode)
        else:
            kinds = (Mine, Tower)
        return [
            building
            for building in self.buildings
            if isinstance(building, kinds) and not building.is_destroyed
        ]

    def _select_enemy_building_target(
        self, enemy: Enemy, position: WorldPosition
    ) -> Building | None:
        """Choose an in-range target using stable type, distance, and ID rules."""
        in_range = [
            building
            for building in self._enemy_attack_candidates(enemy)
            if world_distance(position, building.center) <= enemy.attack_range
        ]
        if not in_range:
            return None
        if enemy.targets_power_buildings:
            return min(
                in_range,
                key=lambda building: (
                    0 if isinstance(building, PowerPlant) else 1,
                    world_distance(position, building.center),
                    building.id,
                ),
            )
        return min(
            in_range,
            key=lambda building: (
                world_distance(position, building.center),
                building.id,
            ),
        )

    def _damage_building(
        self, enemy: Enemy, building: Building, amount: int
    ) -> bool:
        """Apply enemy damage and record damaged/destroyed events.

        Returns:
            ``True`` when this hit destroyed the building, so callers can
            trigger path replanning after the attack phase.
        """
        hp_before = building.hp
        building.take_damage(amount)
        if building.hp < hp_before:
            self._record_event(GameEvent(
                GameEventType.BUILDING_DAMAGED,
                source_id=enemy.id,
                target_id=building.id,
                amount=hp_before - building.hp,
                position=building.center,
            ))
        if hp_before > 0 and building.is_destroyed:
            self._record_event(GameEvent(
                GameEventType.BUILDING_DESTROYED,
                source_id=enemy.id,
                target_id=building.id,
                position=building.center,
            ))
            return True
        return False

    def _enemies_attack_buildings(self, seconds: float) -> None:
        """Resolve breach attacks and active attacks on enemy-specific targets.

        Breach hits deal one point per `breach_cooldown_seconds`, preserving
        the configured damage-per-second differences. A breaching enemy does
        not also perform a normal building attack in the same step. Saboteurs
        target power facilities, while other enemy types target mines and
        towers. Destroying any building triggers a path refresh for all living
        enemies.
        """
        for enemy in self.enemies:
            enemy.tick_attack_cooldown(seconds)
            enemy.tick_breach_cooldown(seconds)

        destroyed_any = False
        breaching_ids: set[int] = set()
        for enemy in self.enemies:
            target = self._find_breach_target(enemy)
            if target is None:
                continue
            breaching_ids.add(enemy.id)
            if not enemy.can_breach or not self._in_breach_range(enemy, target):
                continue
            if self._damage_building(enemy, target, 1):
                destroyed_any = True
            enemy.reset_breach_cooldown()

        targeted_ids: set[int] = set()
        for enemy in self.enemies:
            if enemy.id in breaching_ids or not enemy.can_attack_buildings:
                continue
            target = self._find_target_building(enemy)
            if target is None:
                enemy.target_building_id = None
                continue
            if target not in self._enemy_attack_candidates(enemy):
                enemy.target_building_id = None
                continue
            if not self._in_breach_range(enemy, target):
                if not enemy.targets_power_buildings:
                    enemy.target_building_id = None
                continue
            if self._damage_building(enemy, target, enemy.attack_damage):
                destroyed_any = True
            enemy.reset_attack_cooldown()
            targeted_ids.add(enemy.id)

        for enemy in self.enemies:
            if enemy.id in breaching_ids or enemy.id in targeted_ids:
                continue
            if not enemy.can_attack_buildings:
                continue

            target = self._select_enemy_building_target(
                enemy, self._enemy_world_position(enemy)
            )
            if target is None:
                continue
            enemy.target_building_id = target.id
            if self._damage_building(enemy, target, enemy.attack_damage):
                destroyed_any = True
            enemy.reset_attack_cooldown()

        if destroyed_any:
            self._replan_all_enemies()

