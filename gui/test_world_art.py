"""Focused checks for sprite coverage and event-driven turret orientation."""

from __future__ import annotations

import os
import unittest
from types import SimpleNamespace

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")

import pygame

from grid_td.game_state import GameEvent, GameEventType, GameState
from grid_td.levels import load_demo_level
from grid_td.position import WorldPosition
from gui.board_view import BoardView
from gui.landscape import terrain_art
from gui.styles import CELL


class WorldArtTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        pygame.init()
        cls.screen = pygame.display.set_mode((1080, 840))

    @classmethod
    def tearDownClass(cls) -> None:
        pygame.quit()

    def test_every_current_building_and_enemy_has_art(self) -> None:
        board = BoardView(self.screen, pygame.font.SysFont("arial", 21))
        self.assertEqual(set(board.building_sprites) | set(board.turret_parts), {
            "core", "mine", "power_plant", "power_node",
            "gun_tower", "cannon_tower", "slow_tower",
        })
        self.assertEqual(set(board.enemy_sprites), {
            "basic", "fast", "armored", "saboteur",
        })
        for sprite in board.enemy_sprites.values():
            self.assertEqual(sprite.get_at((7, 7)).a, 0)

    def test_floating_enemy_pick_matches_drawn_marker(self) -> None:
        board = BoardView(self.screen, pygame.font.SysFont("arial", 21))
        enemy = SimpleNamespace(id=3, world_position=WorldPosition(5, 5))
        snapshot = SimpleNamespace(
            board=((SimpleNamespace(enemies=(enemy,)),),),
            status=SimpleNamespace(elapsed_seconds=0.0), cell_size=1.0,
        )
        first = board._enemy_markers(snapshot)[0][1]
        snapshot.status.elapsed_seconds = 0.4
        second = board._enemy_markers(snapshot)[0][1]
        self.assertNotEqual(first, second)
        self.assertIs(board.enemy_at(second, snapshot), enemy)

    def test_night_terrain_does_not_tint_the_campaign_preview(self) -> None:
        """The shared daytime surface must survive lighting and play unchanged."""
        game = GameState.from_level(load_demo_level())
        day = game.snapshot()
        field = terrain_art(day)
        original = pygame.image.tobytes(field, "RGB")
        self.assertEqual(field.get_size(), (day.width * CELL, day.height * CELL))
        game.start_next_wave()
        night = game.snapshot()
        board = BoardView(self.screen, pygame.font.SysFont("arial", 21))
        board.draw(night, None, None, None, None)
        self.assertNotEqual(original, pygame.image.tobytes(terrain_art(night), "RGB"))
        self.assertEqual(original, pygame.image.tobytes(terrain_art(day), "RGB"))
        self.assertEqual(game.snapshot(), night)

    def test_turret_turns_only_from_manual_target_or_attack_event(self) -> None:
        board = BoardView(self.screen, pygame.font.SysFont("arial", 21))
        tower = SimpleNamespace(
            id=1, kind="gun_tower", target_enemy_id=None,
            center=WorldPosition(5, 5),
        )
        enemy = SimpleNamespace(id=2, world_position=WorldPosition(9, 5))
        snapshot = SimpleNamespace(
            board=((SimpleNamespace(enemies=(enemy,)),),), events=(),
        )
        board._update_turret_aim(snapshot, {1: tower}, 1.0)
        self.assertNotIn(1, board.turret_angles)

        snapshot.events = (GameEvent(
            GameEventType.TOWER_ATTACK, source_id=1, target_id=2,
            position=enemy.world_position,
        ),)
        board._update_turret_aim(snapshot, {1: tower}, 1.0)
        self.assertAlmostEqual(board.turret_angles[1], -90)

        tower.target_enemy_id = 2
        enemy.world_position = WorldPosition(5, 1)
        snapshot.events = ()
        board._update_turret_aim(snapshot, {1: tower}, 1.0)
        self.assertAlmostEqual(board.turret_angles[1], 0)

        # A lethal shot still has an event position after the enemy leaves the board.
        tower.target_enemy_id = None
        snapshot.board = ((SimpleNamespace(enemies=()),),)
        snapshot.events = (GameEvent(
            GameEventType.TOWER_ATTACK, source_id=1, target_id=2,
            position=WorldPosition(1, 5),
        ),)
        board._update_turret_aim(snapshot, {1: tower}, 1.0)
        self.assertAlmostEqual(abs(board.turret_angles[1]), 90)


if __name__ == "__main__":
    unittest.main()
