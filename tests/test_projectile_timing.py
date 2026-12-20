"""Regression coverage for delayed tower projectile impacts."""

import unittest

from grid_td.buildings import Tower
from grid_td.enemies import Enemy, create_enemy
from grid_td.game_state import GameEventType, GameState
from grid_td.map import create_demo_map
from grid_td.position import Position


def make_duel(tower_kind: str = "gun_tower") -> tuple[GameState, Tower, Enemy]:
    """Create a stationary target in range of a connected tower."""
    game = GameState(create_demo_map())
    tower = game.build(tower_kind, Position(30, 6))
    game.start_next_wave()
    game.wave_runner = None
    enemy = create_enemy("basic")
    enemy.id = 99
    enemy.speed = 0.0
    enemy.path_progress = 30.0
    game.enemies = [enemy]
    return game, tower, enemy


class ProjectileTimingTest(unittest.TestCase):
    def test_launch_does_not_damage_until_travel_time(self) -> None:
        game, tower, enemy = make_duel()

        game.step(0.0)

        launch = next(
            event for event in game.events
            if event.type is GameEventType.TOWER_ATTACK
        )
        self.assertEqual(launch.source_id, tower.id)
        self.assertEqual(launch.target_id, enemy.id)
        self.assertEqual(launch.projectile_id, 1)
        self.assertAlmostEqual(launch.travel_time or 0.0, 0.5)
        self.assertEqual(enemy.hp, enemy.max_hp)
        self.assertNotIn(
            GameEventType.ENEMY_DAMAGED,
            [event.type for event in game.events],
        )

        game.step(0.5)

        self.assertLess(enemy.hp, enemy.max_hp)
        self.assertIn(
            GameEventType.ENEMY_DAMAGED,
            [event.type for event in game.events],
        )

    def test_target_removed_before_impact_drops_projectile(self) -> None:
        game, _, enemy = make_duel()
        gold_before = game.gold

        game.step(0.0)
        enemy.hp = 0.0
        game.step(0.5)

        self.assertEqual(game.gold, gold_before)
        self.assertNotIn(
            GameEventType.ENEMY_DAMAGED,
            [event.type for event in game.events],
        )
        self.assertNotIn(
            GameEventType.ENEMY_DEFEATED,
            [event.type for event in game.events],
        )

    def test_projectile_hits_after_target_leaves_original_range(self) -> None:
        game, _, enemy = make_duel()

        game.step(0.0)
        enemy.path_progress = 0.0
        game.step(0.5)

        self.assertLess(enemy.hp, enemy.max_hp)

    def test_cooldown_starts_at_launch(self) -> None:
        game, tower, enemy = make_duel()

        game.step(0.0)
        cooldown_after_launch = tower.cooldown_remaining
        game.step(0.5)

        self.assertAlmostEqual(cooldown_after_launch, 1.0)
        self.assertAlmostEqual(tower.cooldown_remaining, 0.5)
        self.assertLess(enemy.hp, enemy.max_hp)


if __name__ == "__main__":
    unittest.main()
