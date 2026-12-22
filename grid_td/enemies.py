"""Enemy entities and enemy templates.

This module sits in the combat domain layer. It stores enemy health, speed,
route progress, slow state, and reward, and provides a factory that creates
independent instances from string templates. `WaveRunner` calls
`create_enemy()` to spawn enemies, `GameState` advances them, selects them as
targets, applies damage, and settles rewards, and `TextRenderer` only reads
their current positions.

Enemies follow per-enemy routes assigned by `GameState`. Saboteurs seek power
plants first, then nodes, and can switch to higher-priority facilities that
enter attack range. Armored enemies subtract a flat armor value from positive
hits while keeping a minimum of one damage. `path_progress` is physical
distance along the active route, not a waypoint index.
"""

from __future__ import annotations

from dataclasses import dataclass
from math import isfinite

from grid_td.path import RoutePath
from grid_td.position import LEGACY_TILE_SIZE, Position, WorldPosition


TIME_EPSILON: float = 1e-9


def _snap_time(value: float) -> float:
    """Clamp tiny positive timer residue to zero for stable fixed-step boundaries."""
    return 0.0 if value <= TIME_EPSILON else value


@dataclass
class Enemy:
    """Enemy state that towers can attack while it moves along its active route."""

    name: str  # Display name or debug identifier.
    max_hp: float  # Maximum health.
    speed: float  # World units per logical second when unslowed.
    damage_to_core: int  # Damage dealt to the core on reaching route end.
    reward: int  # Gold immediately awarded to GameState when defeated.
    armor: int = 0  # Flat damage removed from each positive incoming hit.
    id: int = 0  # Runtime ID assigned by GameState when spawned; 0 means unassigned.
    entrance_index: int = 0  # Spawn point index assigned by WaveRunner.
    path_progress: float = 0.0  # Continuous progress from the route start.
    hp: float = 0.0  # Current health; non-positive values are reset to full.
    slow_seconds_remaining: float = 0.0  # Logical seconds of slow remaining.
    attack_range: float = 0.0  # World-unit range for building attacks.
    attack_damage: int = 0  # Damage per building attack.
    attack_cooldown_seconds: float = 1.0  # Interval between building attacks.
    attack_cooldown_remaining: float = 0.0  # Time until the next building attack.
    breach_damage: float = 0.0  # Damage per second against blocking buildings.
    breach_cooldown_remaining: float = 0.0  # Time until the next breach hit.
    route: RoutePath | None = None  # Per-enemy route assigned by GameState.
    breach_target_id: int | None = None  # Building blocking the current route.
    target_building_id: int | None = None  # Current active building attack target.
    targets_power_buildings: bool = False  # Whether to seek grid facilities.
    stalled: bool = False  # True when no path or breach plan is available.
    distance_traveled: float = 0.0  # Actual movement across all route changes.
    post_breach_seconds: float = 0.0  # Planner estimate beyond the first blocker.

    def __post_init__(self) -> None:
        """Validate flat armor and ensure enemies start at full health by default."""
        if (
            isinstance(self.armor, bool)
            or not isinstance(self.armor, int)
            or self.armor < 0
        ):
            raise ValueError("Armor must be a non-negative integer.")
        if (
            isinstance(self.breach_damage, bool)
            or not isinstance(self.breach_damage, (int, float))
            or not isfinite(self.breach_damage)
            or self.breach_damage < 0
        ):
            raise ValueError("Breach damage must be a finite non-negative number.")
        if self.hp <= 0:
            self.hp = self.max_hp

    @property
    def is_alive(self) -> bool:
        """Return whether the enemy can still be attacked or moved."""
        return self.hp > 0

    @property
    def is_slowed(self) -> bool:
        """Return whether the enemy is still inside a slow-effect window."""
        return self.slow_seconds_remaining > TIME_EPSILON

    def current_speed(self) -> float:
        """Return current movement speed, using a fixed 55% multiplier when slowed."""
        return self.speed * (0.55 if self.is_slowed else 1.0)

    def take_damage(self, amount: float) -> None:
        """Apply flat armor reduction, with a one-point minimum for positive hits.

        Non-positive attack amounts do not damage the enemy. Positive hits
        remove ``amount - armor`` and always deal at least one point, then clamp
        health at zero.
        """
        if amount <= 0:
            return
        self.hp = max(0.0, self.hp - max(1.0, amount - self.armor))

    def apply_slow(self, seconds: float) -> None:
        """Apply slow, keeping the longer remaining duration on repeated hits."""
        self.slow_seconds_remaining = max(self.slow_seconds_remaining, seconds)

    def active_path(self, fallback: RoutePath) -> RoutePath:
        """Return the per-enemy route, or a shared fallback for test entities."""
        return self.route if self.route is not None else fallback

    @property
    def can_attack_buildings(self) -> bool:
        """Return whether this enemy has a ready building attack."""
        return (
            self.attack_damage > 0
            and self.attack_range > 0
            and self.attack_cooldown_remaining <= TIME_EPSILON
        )

    @property
    def breach_cooldown_seconds(self) -> float:
        """Return the interval for one point of breach damage."""
        return 1.0 / self.breach_damage if self.breach_damage > 0 else 0.0

    @property
    def can_breach(self) -> bool:
        """Return whether this enemy can damage a blocking building."""
        return (
            self.breach_damage > 0
            and self.attack_range > 0
            and self.breach_cooldown_remaining <= TIME_EPSILON
        )

    def tick_breach_cooldown(self, seconds: float) -> None:
        """Advance the breach cooldown without going below zero."""
        self.breach_cooldown_remaining = _snap_time(
            max(0.0, self.breach_cooldown_remaining - seconds)
        )

    def reset_breach_cooldown(self) -> None:
        """Start the next breach interval after a successful hit."""
        self.breach_cooldown_remaining = self.breach_cooldown_seconds

    def tick_attack_cooldown(self, seconds: float) -> None:
        """Advance the building-attack cooldown without going below zero."""
        self.attack_cooldown_remaining = _snap_time(
            max(0.0, self.attack_cooldown_remaining - seconds)
        )

    def reset_attack_cooldown(self) -> None:
        """Start the next building-attack interval after a successful attack."""
        self.attack_cooldown_remaining = self.attack_cooldown_seconds

    def advance(self, seconds: float) -> None:
        """Advance along the route at current speed and tick down slow time.

        Stop at the end of an assigned route. The state layer decides whether
        reaching it means escape or an attack on a building.
        """
        distance = self.current_speed() * seconds
        if self.route is not None:
            distance = min(distance, max(0.0, self.route.length - self.path_progress))
        self.path_progress += distance
        self.distance_traveled += distance
        self.slow_seconds_remaining = _snap_time(
            max(0.0, self.slow_seconds_remaining - seconds)
        )

    def world_position_on_route(self, path: RoutePath) -> WorldPosition:
        """Sample continuous position using traveled distance, not a route index."""
        return path.position_at(self.path_progress)

    def position_on_route(self, path: RoutePath) -> Position:
        """Return the small cell containing the enemy's continuous position."""
        return self.world_position_on_route(path).cell

    def has_reached_core(self, path: RoutePath) -> bool:
        """Preserve arrival at the final centerline point adjacent to the core."""
        return self.path_progress >= path.length


def create_enemy(kind: str) -> Enemy:
    """Create an independent enemy instance from a template key.

    Args:
        kind: Supports `basic`, `fast`, `armored`, and `saboteur`.

    Returns:
        An `Enemy` with independent health and slow timers. Template objects
        are not modified by runtime state.

    Raises:
        ValueError: Unknown enemy type.
    """
    templates = {
        "basic": Enemy(
            "Basic",
            max_hp=10,
            speed=0.75 * LEGACY_TILE_SIZE,
            damage_to_core=1,
            reward=4,
            attack_range=3.0,
            attack_damage=1,
            attack_cooldown_seconds=6.0,
            breach_damage=1.0,
        ),
        "fast": Enemy(
            "Fast",
            max_hp=7,
            speed=1.25 * LEGACY_TILE_SIZE,
            damage_to_core=1,
            reward=5,
            attack_range=3.0,
            attack_damage=1,
            attack_cooldown_seconds=5.0,
            breach_damage=0.75,
        ),
        "armored": Enemy(
            "Armored",
            max_hp=24,
            speed=0.45 * LEGACY_TILE_SIZE,
            damage_to_core=2,
            reward=8,
            armor=2,
            attack_range=3.0,
            attack_damage=1,
            attack_cooldown_seconds=8.0,
            breach_damage=0.5,
        ),
        "saboteur": Enemy(
            "Saboteur",
            max_hp=14,
            speed=0.85 * LEGACY_TILE_SIZE,
            damage_to_core=2,
            reward=7,
            attack_range=6.0,
            attack_damage=1,
            attack_cooldown_seconds=1.0,
            breach_damage=2.0,
            targets_power_buildings=True,
        ),
    }

    try:
        template = templates[kind]
    except KeyError as exc:
        raise ValueError(f"Unknown enemy kind: {kind}") from exc

    return Enemy(
        name=template.name,
        max_hp=template.max_hp,
        speed=template.speed,
        damage_to_core=template.damage_to_core,
        reward=template.reward,
        armor=template.armor,
        attack_range=template.attack_range,
        attack_damage=template.attack_damage,
        attack_cooldown_seconds=template.attack_cooldown_seconds,
        breach_damage=template.breach_damage,
        targets_power_buildings=template.targets_power_buildings,
    )

