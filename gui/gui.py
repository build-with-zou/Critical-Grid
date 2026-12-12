"""Pygame GUI for the current Critical Grid spatial and phase contracts.

Run from the project root with ``python gui/gui.py``. Requires pygame-ce and
pygame_gui. Gameplay changes go through GameState commands; drawing uses its
immutable snapshot.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pygame
import pygame_gui
from pygame_gui.elements import UIButton

# Running this file directly places gui/ on sys.path, not the project root.
PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from grid_td.buildings import PowerPriority
from grid_td.game_state import BuildingSnapshot, EnemySnapshot, GamePhase, GameSnapshot, GameState
from grid_td.levels import load_demo_level
from grid_td.position import Position
from gui.board_view import BoardView
from gui.hud import HUD
from gui.intel_view import IntelView
from gui.menu import MenuView
from gui.sidebar import Sidebar
from gui.styles import BACKGROUND, FPS, WINDOW_SIZE


LOGIC_STEP = 0.05
BULLET_TIME_SPEED = 0.25


class CriticalGridGUI:
    """Own window and input state while GameState owns the simulation."""

    def __init__(self) -> None:
        """Initialize snapshot-driven views and independent selection and time controls."""
        level = load_demo_level()
        pygame.init()
        pygame.display.set_caption("Critical Grid")
        self.screen = pygame.display.set_mode(WINDOW_SIZE)
        self.clock = pygame.time.Clock()
        self.manager = pygame_gui.UIManager(WINDOW_SIZE)
        self.font = pygame.font.SysFont("arial", 21)
        self.small_font = pygame.font.SysFont("arial", 17)
        self.title_font = pygame.font.SysFont("arial", 30, bold=True)

        self.game = GameState.from_level(level)
        self.board = BoardView(self.screen, self.font)
        self.sidebar = Sidebar(self.screen, self.manager, self.small_font, self.font)
        self.hud = HUD(self.screen, self.font, self.small_font, self.title_font)
        self.intel = IntelView(self.screen, self.manager, self.small_font)
        self.menu = MenuView(self.screen, level)
        self.view = "start"
        self.running = False
        self.selected_kind: str | None = None
        self.selected_building_id: int | None = None
        self.selected_enemy_id: int | None = None
        self.targeting_mode = False
        self.inspected_position: Position | None = None
        self.simulation_accumulator = 0.0
        self.speed_multiplier = 1.0
        self.message = "Plan your grid. Select a building, then click a small-cell anchor."
        self.sidebar.set_phase(GamePhase.DAY, self.running)

    def _handle_menu_action(self, action: str | None) -> None:
        """Move between the title, level selection, and playable game screens."""
        if self.view == "start" and action == "enter":
            self.view = "levels"
        elif self.view == "levels" and action == "back":
            self.view = "start"
        elif self.view == "levels" and action == "play":
            self.view = "game"

    def _handle_button(self, button: UIButton) -> None:
        """Dispatch commands through GameState and reflect phase changes."""
        status = self.game.snapshot().status
        if button in self.sidebar.build_buttons:
            if status.is_finished:
                self.message = status.result_message
                return
            kind = self.sidebar.build_buttons[button]
            self.selected_kind = None if self.selected_kind == kind else kind
            self.selected_building_id = None
            self.selected_enemy_id = None
            self.targeting_mode = False
            self.inspected_position = None
            self.sidebar.update_build_selection(self.selected_kind)
            self.message = (
                f"Choose an anchor for {self.selected_kind.replace('_', ' ')}."
                if self.selected_kind else "Build cancelled. Click the map to inspect."
            )
        elif button == self.sidebar.run_button:
            if status.is_finished:
                self.message = status.result_message
            elif status.phase == GamePhase.DAY:
                try:
                    self.game.start_next_wave()
                except ValueError as error:
                    self.message = str(error)
                else:
                    self.running = True
                    self.simulation_accumulator = 0.0
                    self.message = "Night started. Defend the core."
            else:
                self.running = not self.running
                self.simulation_accumulator = 0.0
                self.message = "Simulation running." if self.running else "Simulation paused."
            self.sidebar.set_phase(self.game.snapshot().status.phase, self.running)
        elif button == self.sidebar.step_button:
            if status.phase != GamePhase.NIGHT:
                self.message = (
                    status.result_message if status.is_finished
                    else "Start Night before stepping the simulation."
                )
            else:
                self.running = False
                self.simulation_accumulator = 0.0
                for _ in range(round(1.0 / LOGIC_STEP)):
                    if self.game.snapshot().status.phase != GamePhase.NIGHT:
                        break
                    self._advance_once(LOGIC_STEP)
                self.sidebar.set_phase(self.game.snapshot().status.phase, False)
        elif button in self.sidebar.speed_buttons:
            self._set_speed(self.sidebar.speed_buttons[button])
        elif button == self.sidebar.cancel_build_button:
            self._cancel_build()
        elif button == self.sidebar.sell_button:
            self._sell_selected_building()
        elif button == self.sidebar.repair_button:
            self._repair_selected_building()
        elif button == self.sidebar.overload_button:
            self._overload_selected_tower()
        elif button == self.sidebar.target_button:
            self._begin_targeting()
        elif button == self.sidebar.clear_target_button:
            self._clear_selected_target()
        elif button == self.sidebar.intel_button:
            self._buy_wave_intel()
        elif button in (self.intel.groups_button, self.intel.timeline_button):
            self.intel.show_page(self.game.snapshot(), timeline=button == self.intel.timeline_button)
        elif button == self.sidebar.overdraft_button:
            self._take_core_overdraft()
        elif button == self.sidebar.priority_button:
            self._cycle_selected_priority()

    def _cycle_selected_priority(self) -> None:
        """Cycle the selected consumer through the three supply tiers."""
        snapshot = self.game.snapshot()
        if snapshot.status.is_finished:
            self.message = snapshot.status.result_message
            return
        building = self._selected_building(snapshot)
        if building is None or building.power_draw <= 0:
            self.message = "Select a mine or tower first, then cycle its power priority."
            return
        priorities = tuple(PowerPriority)
        next_priority = priorities[(priorities.index(building.power_priority) + 1) % len(priorities)]
        try:
            self.game.set_power_priority(building.id, next_priority)
        except ValueError as error:
            self.message = str(error)
        else:
            self.message = f"{building.name} priority set to {next_priority.value.upper()}."

    def _buy_wave_intel(self) -> None:
        """Unlock this wave's detail and report the gold change from fresh snapshots."""
        self._cancel_build()
        before = self.game.snapshot().status
        try:
            briefing = self.game.buy_wave_intel()
        except ValueError as error:
            self.message = str(error)
        else:
            after = self.game.snapshot()
            spent = before.gold - after.status.gold
            if spent:
                self.message = f"Detailed intel unlocked (-{spent} gold)."
            elif after.status.detailed_intel is not None:
                self.message = "Detailed intel available below the map."
            else:
                self.message = briefing
            self.intel.update(after)

    def _take_core_overdraft(self) -> None:
        """Apply the default core overdraft and report its resource changes."""
        self._cancel_build()
        before = self.game.snapshot().status
        try:
            self.game.core_overdraft()
        except ValueError as error:
            self.message = str(error)
        else:
            after = self.game.snapshot().status
            self.message = (
                f"Core overdraft: +{after.gold - before.gold} gold, "
                f"+{after.debt - before.debt} debt."
            )

    def _cancel_build(self) -> None:
        """Cancel construction or targeting without changing the selected building."""
        self.selected_kind = None
        self.targeting_mode = False
        self.sidebar.update_build_selection(None)
        self.message = "Command cancelled. Click the map to inspect."

    def _handle_board_click(self, mouse_pos: tuple[int, int]) -> None:
        """Build at cell anchors, inspect moving enemies, or assign a manual target."""
        snapshot = self.game.snapshot()
        position = self.board.position_at(mouse_pos, snapshot)
        if position is None:
            return
        enemy = self.board.enemy_at(mouse_pos, snapshot)
        if self.targeting_mode:
            self._assign_selected_target(enemy)
            return
        self.selected_enemy_id = None
        if self.selected_kind is None and enemy is not None:
            self.selected_enemy_id = enemy.id
            self.selected_building_id = None
            self.inspected_position = None
            self.message = f"{enemy.name} #{enemy.id} selected. Details follow this enemy."
            return
        self.inspected_position = position
        building = snapshot.board[position.y][position.x].building
        if self.selected_kind is None:
            self.selected_building_id = building.id if building is not None else None
            if building is None:
                self.message = f"Terrain at ({position.x}, {position.y}) selected."
            else:
                self.message = f"{building.name} at ({position.x}, {position.y}) selected."
                if building.range is not None:
                    if not building.connected_to_grid:
                        self.message += " Connect this tower to the core."
                    elif building.efficiency <= 0:
                        self.message += " This tower needs power."
                    else:
                        self.message += " Highlighted cells are in range. T: target. O: overload."
            return
        if snapshot.status.is_finished:
            self.message = snapshot.status.result_message
            return
        self.selected_building_id = None
        try:
            # The core rechecks the full footprint even after a valid hover preview.
            self.game.build(self.selected_kind, position)
        except ValueError as error:
            self.message = f"Build failed: {error}"
        else:
            placed = self.game.snapshot().board[position.y][position.x].building
            assert placed is not None
            self.selected_building_id = placed.id
            self.message = f"Built {placed.name} at ({position.x}, {position.y})."
            if placed.range is not None:
                if not placed.connected_to_grid:
                    self.message += " Connect it to the core before it can attack."
            self.selected_kind = None
            self.sidebar.update_build_selection(None)

    def _selected_building(self, snapshot: GameSnapshot) -> BuildingSnapshot | None:
        """Resolve a selected ID from the current snapshot after core changes."""
        for row in snapshot.board:
            for cell in row:
                building = cell.building
                if (
                    building is not None and building.id == self.selected_building_id
                ):
                    return building
        return None

    def _selected_tower(self, snapshot: GameSnapshot) -> BuildingSnapshot | None:
        """Restrict tower-only commands without limiting building selection."""
        building = self._selected_building(snapshot)
        return building if building is not None and building.range is not None else None

    def _selected_enemy(self, snapshot: GameSnapshot) -> EnemySnapshot | None:
        """Track inspection by runtime ID as an enemy moves between map cells."""
        return next((
            enemy for row in snapshot.board for cell in row for enemy in cell.enemies
            if enemy.id == self.selected_enemy_id
        ), None)

    def _refresh_selection(self, snapshot: GameSnapshot) -> None:
        """Discard stale IDs and command modes after removal or terminal transitions."""
        if self._selected_building(snapshot) is None:
            self.selected_building_id = None
            self.targeting_mode = False
        if self._selected_enemy(snapshot) is None:
            self.selected_enemy_id = None
        if snapshot.status.is_finished:
            self.targeting_mode = False
            self.selected_kind = None
            self.sidebar.update_build_selection(None)

    def _begin_targeting(self) -> None:
        """Keep the tower selected while the next enemy click chooses its manual target."""
        snapshot = self.game.snapshot()
        if snapshot.status.is_finished:
            self.message = snapshot.status.result_message
            return
        tower = self._selected_tower(snapshot)
        if tower is None:
            self.message = "Select a tower first, then press Set Target."
            return
        self.selected_kind = None
        self.selected_enemy_id = None
        self.targeting_mode = True
        self.sidebar.update_build_selection(None)
        self.message = f"Choose an enemy for {tower.name}. Escape cancels targeting."

    def _assign_selected_target(self, enemy: EnemySnapshot | None) -> None:
        """Send stable IDs to the core; it owns range checks and automatic fallback."""
        snapshot = self.game.snapshot()
        if snapshot.status.is_finished:
            self.targeting_mode = False
            self.message = snapshot.status.result_message
            return
        tower = self._selected_tower(snapshot)
        if tower is None:
            self.targeting_mode = False
            self.message = "The selected tower is no longer available."
            return
        if enemy is None:
            self.message = "Click an enemy marker to set the manual target. Escape cancels."
            return
        try:
            self.game.set_tower_target(tower.id, enemy.id)
        except ValueError as error:
            self.message = str(error)
        else:
            self.targeting_mode = False
            self.message = (
                f"{tower.name} manual target: {enemy.name} #{enemy.id}. "
                "Returns to Auto when the target dies or leaves range."
            )

    def _clear_selected_target(self) -> None:
        """Clear only the manual target; automatic targets are never inferred."""
        snapshot = self.game.snapshot()
        if snapshot.status.is_finished:
            self.message = snapshot.status.result_message
            return
        tower = self._selected_tower(snapshot)
        if tower is None:
            self.message = "Select a tower first, then press Clear Target."
            return
        try:
            self.game.clear_tower_target(tower.id)
        except ValueError as error:
            self.message = str(error)
        else:
            self.targeting_mode = False
            self.message = f"{tower.name} manual target cleared. Automatic targeting enabled."

    def _sell_selected_building(self) -> None:
        """Sell any selected non-core building and report the core's actual refund."""
        snapshot = self.game.snapshot()
        if snapshot.status.is_finished:
            self.message = snapshot.status.result_message
            return
        building = self._selected_building(snapshot)
        if building is None:
            self.message = "Select a building first, then press Sell Building."
            return
        try:
            refund = self.game.sell_building(building.id)
        except ValueError as error:
            self.message = str(error)
        else:
            self.message = f"Sold {building.name}. Refund +{refund} gold."
            self.selected_building_id = None
            self.targeting_mode = False

    def _repair_selected_building(self) -> None:
        """Restore selected building HP through the core, separately from service fees."""
        snapshot = self.game.snapshot()
        if snapshot.status.is_finished:
            self.message = snapshot.status.result_message
            return
        building = self._selected_building(snapshot)
        if building is None:
            self.message = "Select a damaged building first, then press Repair HP."
            return
        try:
            cost = self.game.repair_building(building.id)
        except ValueError as error:
            self.message = str(error)
        else:
            self.message = f"Repaired {building.name} to full HP. Spent {cost} gold."

    def _overload_selected_tower(self) -> None:
        """Overload the selected tower while keeping display data immutable."""
        snapshot = self.game.snapshot()
        if snapshot.status.is_finished:
            self.message = snapshot.status.result_message
            return
        tower = self._selected_tower(snapshot)
        if tower is None:
            self.message = "Click an existing tower first, then press O to overload."
            return
        try:
            self.game.overload_tower(tower.id)
        except ValueError as error:
            self.message = str(error)
        else:
            debt_added = self.game.snapshot().status.debt - snapshot.status.debt
            self.message = f"{tower.name} overloaded. Debt +{debt_added}; settlement service fee due."

    def _advance_once(self, seconds: float) -> None:
        """Advance one short core step and return to planning after settlement."""
        status = self.game.snapshot().status
        if status.is_finished or status.phase != GamePhase.NIGHT:
            self.running = False
            self.sidebar.set_phase(status.phase, False)
            return
        self.game.step(seconds)
        status = self.game.snapshot().status
        if status.waiting_for_next_wave:
            self.message = self.game.end_wave()
            self.running = False
            self.simulation_accumulator = 0.0
        status = self.game.snapshot().status
        if status.is_finished:
            self.running = False
            self.simulation_accumulator = 0.0
            self.message = status.result_message
        if status.phase != GamePhase.NIGHT:
            self.sidebar.set_phase(status.phase, self.running)

    def _set_speed(self, multiplier: float) -> None:
        """Change the frontend clock rate without changing the core's logical step size."""
        self.speed_multiplier = multiplier
        self.sidebar.update_speed_selection(multiplier)
        self.message = f"Speed set to {multiplier:g}x. Bullet time temporarily uses 0.25x."

    def _effective_speed(self, snapshot: GameSnapshot) -> float:
        """Cap running nights during placement or inspection of HP-damaged buildings."""
        building = self._selected_building(snapshot)
        repair_focus = building is not None and building.hp < building.max_hp
        if (
            self.running and snapshot.status.phase == GamePhase.NIGHT
            and (self.selected_kind is not None or repair_focus)
        ):
            return min(self.speed_multiplier, BULLET_TIME_SPEED)
        return self.speed_multiplier

    def _update_simulation(self, real_seconds: float) -> None:
        """Convert real time to bounded logical steps; pause and DAY never accumulate time."""
        snapshot = self.game.snapshot()
        if not self.running or snapshot.status.phase != GamePhase.NIGHT:
            self.simulation_accumulator = 0.0
            return
        self.simulation_accumulator += real_seconds * self._effective_speed(snapshot)
        while self.simulation_accumulator + 1e-9 >= LOGIC_STEP and self.running:
            self.simulation_accumulator -= LOGIC_STEP
            self._advance_once(LOGIC_STEP)

    def run(self, max_frames: int | None = None) -> None:
        """Run input, fixed logical steps, and rendering; cap frames for smoke checks."""
        frames = 0
        try:
            active = True
            while active:
                dt = min(self.clock.tick(FPS) / 1000.0, 0.25)
                for event in pygame.event.get():
                    was_game = self.view == "game"
                    if event.type == pygame.QUIT:
                        active = False
                    elif not was_game:
                        if event.type == pygame.MOUSEBUTTONDOWN and event.button == 1:
                            self._handle_menu_action(self.menu.action_at(self.view, event.pos))
                        elif event.type == pygame.KEYDOWN:
                            if event.key in (pygame.K_RETURN, pygame.K_KP_ENTER):
                                self._handle_menu_action(
                                    "enter" if self.view == "start" else "play"
                                )
                            elif event.key == pygame.K_ESCAPE and self.view == "levels":
                                self._handle_menu_action("back")
                    elif event.type == pygame_gui.UI_BUTTON_PRESSED:
                        self._handle_button(event.ui_element)
                    elif event.type == pygame.MOUSEBUTTONDOWN and event.button == 1:
                        self._handle_board_click(event.pos)
                    elif event.type == pygame.KEYDOWN and event.key == pygame.K_DELETE:
                        self._sell_selected_building()
                    elif event.type == pygame.KEYDOWN and event.key == pygame.K_r:
                        self._repair_selected_building()
                    elif event.type == pygame.KEYDOWN and event.key == pygame.K_o:
                        self._overload_selected_tower()
                    elif event.type == pygame.KEYDOWN and event.key == pygame.K_t:
                        self._begin_targeting()
                    elif event.type == pygame.KEYDOWN and event.key in (pygame.K_1, pygame.K_2, pygame.K_3):
                        self._set_speed({pygame.K_1: 0.5, pygame.K_2: 1.0, pygame.K_3: 2.0}[event.key])
                    elif event.type == pygame.KEYDOWN and event.key == pygame.K_ESCAPE:
                        self._cancel_build()
                    if was_game:
                        self.manager.process_events(event)

                if self.view == "game":
                    self._update_simulation(dt)

                if self.view == "game":
                    snapshot = self.game.snapshot()
                    self._refresh_selection(snapshot)
                    selected = self._selected_building(snapshot)
                    self.sidebar.update_actions(
                        snapshot, selected, self.targeting_mode,
                    )
                    self.intel.update(snapshot)
                    hover = (
                        self.board.position_at(pygame.mouse.get_pos(), snapshot)
                        if not snapshot.status.is_finished else None
                    )
                    preview = None
                    display_message = self.message
                    if self.selected_kind is not None and hover is not None:
                        preview = self.game.preview_build(self.selected_kind, hover)
                        display_message = (
                            f"Click to place {self.selected_kind.replace('_', ' ')}."
                            if preview.is_valid else f"Cannot place: {preview.reason}"
                        )
                    selected_power_preview = None
                    if (
                        preview is None and selected is not None
                        and selected.kind in ("core", "power_node", "power_plant")
                    ):
                        # Occupied placement is invalid, but the public preview still quotes geometry.
                        # All transmitters share the grid radius; the core has no build command.
                        kind = "power_node" if selected.kind == "core" else selected.kind
                        selected_power_preview = self.game.preview_build(kind, selected.position)
                    self.manager.update(dt)
                    self.screen.fill(BACKGROUND)
                    self.hud.draw_status(
                        snapshot, self.running, self.speed_multiplier, self._effective_speed(snapshot),
                    )
                    self.board.draw(
                        snapshot, self.selected_building_id,
                        self.inspected_position, hover, preview,
                        self.selected_enemy_id,
                        selected_power_preview,
                        dt,
                    )
                    self.sidebar.draw(
                        snapshot, self.selected_kind, self.inspected_position,
                        self._selected_enemy(snapshot), self.targeting_mode,
                    )
                    self.intel.draw()
                    self.hud.draw_message(display_message)
                    self.manager.draw_ui(self.screen)
                else:
                    self.menu.draw(self.view, pygame.mouse.get_pos())
                pygame.display.flip()
                frames += 1
                if max_frames is not None and frames >= max_frames:
                    active = False
        finally:
            pygame.quit()


def main() -> None:
    CriticalGridGUI().run()


if __name__ == "__main__":
    main()
