"""Build controls and snapshot-based terrain and building details."""

from __future__ import annotations

import pygame
import pygame_gui
from pygame_gui.elements import UIButton

from grid_td.game_state import BuildingSnapshot, EnemySnapshot, GamePhase, GameSnapshot, GameState
from grid_td.position import Position
from gui.pixel_ui import AMBER, ICE, INK, PAPER, bezel, caption, keycap, lettering
from gui.styles import (
    BUILD_KINDS,
    CHARGED_COLOR,
    LIMITED_COLOR,
    MUTED,
    PANEL_LEFT,
    UNCHARGED_COLOR,
)


class Sidebar:
    """Own action buttons and display the inspected small cell."""

    def __init__(
        self,
        screen: pygame.Surface,
        manager: pygame_gui.UIManager,
        font: pygame.font.Font,
        catalog: dict[str, pygame.Surface],
        enemies: dict[str, pygame.Surface],
    ) -> None:
        """Give the six build slots and time controls permanent positions."""
        self.screen = screen
        self.font = font
        self.catalog = catalog
        self.portraits = {k: pygame.transform.scale_by(v, 2) for k, v in catalog.items()}
        self.enemy_art = {k: pygame.transform.scale_by(v, 3) for k, v in enemies.items()}
        self.labels = {kind: label for kind, label, _, _ in BUILD_KINDS}
        self.label_font = pygame.font.SysFont("arial", 16, bold=True)
        # The manager still owns hit tests, hover, tooltips and keyboard focus.
        # Transparent buttons let the same active area carry custom sprite art.
        manager.get_theme().load_theme({
            "button": {
                "colours": {
                    "normal_bg": "#35496d", "hovered_bg": "#506f9d",
                    "active_bg": "#193051", "selected_bg": "#18668a",
                    "disabled_bg": "#222e4c", "normal_text": "#fff2cf",
                    "hovered_text": "#ffffff", "selected_text": "#ffffff",
                    "disabled_text": "#91a3c4", "normal_border": "#657da1",
                    "hovered_border": "#bbecff", "active_border": "#9cddff",
                    "selected_border": "#80e2ff", "disabled_border": "#37476a",
                },
                "misc": {"border_width": "2", "shadow_width": "0", "shape": "rectangle"},
            },
            "#illustrated": {
                "colours": {f"{state}_{part}": "#00000000"
                            for state in ("normal", "hovered", "active", "selected", "disabled")
                            for part in ("bg", "text", "border")},
                "misc": {"border_width": "0", "shadow_width": "0"},
            },
        })
        self.build_buttons: dict[UIButton, str] = {}
        for index, (kind, label, _, _) in enumerate(BUILD_KINDS):
            col, row = index % 3, index // 3
            button = UIButton(
                pygame.Rect(PANEL_LEFT + 16 + col * 109, 141 + row * 95, 105, 91),
                label, manager, object_id="#illustrated",
            )
            self.build_buttons[button] = kind

        self.run_button = UIButton(
            pygame.Rect(724, 748, 323, 62), "Start Night", manager, object_id="#illustrated",
        )
        self.step_button = UIButton(
            pygame.Rect(934, 698, 113, 36), "Step +1s", manager,
            tool_tip_text="Pause and advance one second at normal speed.",
        )
        self.cancel_build_button = UIButton(
            pygame.Rect(724, 456, 323, 34), "Cancel Action (Esc)", manager,
        )
        self.sell_button = UIButton(
            pygame.Rect(724, 344, 160, 32), "Sell Building", manager,
            tool_tip_text="Sell for 70% of the build cost. Press Delete to sell.",
        )
        self.repair_button = UIButton(
            pygame.Rect(889, 344, 158, 32), "Repair HP", manager,
            tool_tip_text="Restore full HP for one gold per missing HP. Press R to repair.",
        )
        self.overload_button = UIButton(
            pygame.Rect(724, 381, 160, 32), "Overload (O)", manager,
            tool_tip_text="Overload for 8 seconds. Adds debt and a service fee.",
        )
        self.target_button = UIButton(
            pygame.Rect(889, 381, 158, 32), "Set Target (T)", manager,
            tool_tip_text="Choose an enemy for this tower. Escape cancels.",
        )
        self.clear_target_button = UIButton(
            pygame.Rect(889, 418, 158, 32), "Clear Target", manager,
            tool_tip_text="Resume automatic target selection.",
        )
        self.intel_button = UIButton(
            pygame.Rect(394, 682, 254, 38), "Wave Intel", manager,
        )
        self.overdraft_button = UIButton(
            pygame.Rect(737, 20, 94, 36), "Borrow 40", manager,
            tool_tip_text="Core overdraft. Gain 40 gold and add 54 debt.",
        )
        self.speed_buttons: dict[UIButton, float] = {}
        for index, multiplier in enumerate((0.5, 1.0, 2.0)):
            button = UIButton(
                pygame.Rect(724 + index * 69, 698, 63, 36),
                f"{multiplier:g}x", manager,
                tool_tip_text=(
                    f"Speed {multiplier:g}x. Press {index + 1} to select. "
                    "Placement and damage inspection slow time to 0.25x."
                ),
            )
            self.speed_buttons[button] = multiplier
        self.priority_button = UIButton(
            pygame.Rect(724, 418, 160, 32), "Power Priority", manager,
            tool_tip_text="Cycle through high, medium, and low power priority.",
        )
        self.update_speed_selection(1.0)

    def update_speed_selection(self, selected_speed: float) -> None:
        """Mark the preferred speed, which resumes after automatic bullet time."""
        for button, multiplier in self.speed_buttons.items():
            button.select() if multiplier == selected_speed else button.unselect()

    def update_actions(
        self, snapshot: GameSnapshot, building: BuildingSnapshot | None,
        targeting: bool = False, selected_kind: str | None = None,
    ) -> None:
        """Show current prices and disable actions that cannot apply to the selection."""
        status = snapshot.status
        active = not status.is_finished
        sellable = building is not None and building.kind != "core"
        repairable = building is not None and building.hp < building.max_hp
        tower = building is not None and building.range is not None
        priority_changeable = building is not None and building.power_draw > 0
        refund = round(building.cost * GameState.SELL_REFUND_RATIO) if sellable else 0
        self.sell_button.set_text(f"Sell Building (+{refund}g)" if sellable else "Sell Building")
        self.repair_button.set_text(
            f"Repair HP ({building.repair_cost}g)" if building is not None else "Repair HP"
        )
        self.target_button.set_text("Click an Enemy..." if targeting else "Set Target (T)")
        self.priority_button.set_text(
            f"Priority: {building.power_priority.value.title()}"
            if priority_changeable else "Cycle Power Priority"
        )
        if status.free_intel is None:
            label, tooltip = "No Wave Intel", "No incoming wave."
        elif status.detailed_intel is not None:
            label, tooltip = "Intel Unlocked", "Detailed intel is available below the map."
        elif not active or status.core_hp <= 0:
            label, tooltip = "Intel Unavailable", "Detailed intel cannot be purchased after the game ends."
        elif status.intel_price == 0:
            label, tooltip = "Wave Intel (Free)", "Unlock detailed intel for this wave for free."
        else:
            label = f"Wave Intel ({status.intel_price}g)"
            tooltip = f"Spend {status.intel_price} gold to unlock detailed intel for this wave."
        if self.intel_button.text != label or self.intel_button.tool_tip_text != tooltip:
            self.intel_button.set_text(label)
            self.intel_button.set_tooltip(tooltip)
        for button, visible in (
            (self.cancel_build_button, selected_kind is not None or targeting),
            (self.sell_button, sellable),
            (self.repair_button, building is not None),
            (self.overload_button, tower),
            (self.target_button, tower),
            (self.clear_target_button, tower),
            (self.priority_button, priority_changeable),
            (self.intel_button, status.detailed_intel is None),
        ):
            if bool(button.visible) != visible:
                button.show() if visible else button.hide()
        for button, enabled in (
            (self.sell_button, active and sellable),
            (self.repair_button, active and repairable),
            (self.overload_button, active and tower),
            (self.target_button, active and tower),
            (self.clear_target_button, active and tower and building.target_enemy_id is not None),
            (self.run_button, active),
            (self.step_button, active and snapshot.status.phase == GamePhase.NIGHT),
            (self.intel_button, active and status.core_hp > 0 and status.free_intel is not None),
            (self.overdraft_button, active),
            (self.priority_button, active and priority_changeable),
        ):
            button.enable() if enabled else button.disable()
        for button in self.build_buttons:
            button.enable() if active else button.disable()

    def set_phase(self, phase: GamePhase, running: bool) -> None:
        """Name the main time-control action for the current core phase."""
        if phase == GamePhase.DAY:
            label = "Start Night"
        elif phase == GamePhase.NIGHT:
            label = "Pause" if running else "Run"
        else:
            label = "Finished"
        self.run_button.set_text(label)

    def draw(
        self,
        snapshot: GameSnapshot,
        selected_kind: str | None,
        inspected_position: Position | None,
        selected_enemy: EnemySnapshot | None = None,
        targeting: bool = False,
    ) -> None:
        """Keep the shop and clock fixed while commands follow the selection."""
        bezel(self.screen, pygame.Rect(PANEL_LEFT, 92, 356, 734))
        caption(self.screen, "BUILD", (886, 117), 3, PAPER, 1)
        for button, kind in self.build_buttons.items():
            rect = button.get_abs_rect()
            chosen = selected_kind == kind
            x, y = keycap(self.screen, rect, button.hovered, button.held, chosen)
            sprite = self.catalog[kind]
            self.screen.blit(sprite, sprite.get_rect(center=(x, y - 10)))
            label = self.label_font.render(self.labels[kind], True, INK if chosen else PAPER)
            self.screen.blit(label, label.get_rect(center=(x, y + 26)))

        button = self.run_button
        x, y = keycap(self.screen, button.get_abs_rect(), button.hovered, button.held, button.is_enabled)
        text = lettering(button.text.upper(), 3, INK if button.is_enabled else PAPER, 1)
        self.screen.blit(text, text.get_rect(center=(x, y)))
        self.screen.fill("#4a5b7d", (724, 335, 323, 2))
        self.screen.fill("#4a5b7d", (724, 685, 323, 2))
        building = (
            snapshot.board[inspected_position.y][inspected_position.x].building
            if inspected_position is not None else None
        )
        if selected_kind is not None:
            self._guide(selected_kind)
            return
        if inspected_position is None and selected_enemy is None:
            if snapshot.status.phase == GamePhase.NIGHT:
                self._live_enemies(snapshot)
            elif snapshot.status.is_finished:
                caption(self.screen, snapshot.status.phase.value.upper(), (886, 485), 4, AMBER, 1)
            else:
                self._guide(None)
            return

        if selected_enemy:
            sprite = self.enemy_art.get(selected_enemy.name.lower())
            if sprite:
                self.screen.blit(sprite, sprite.get_rect(center=(886, 381)))
            lines = self.enemy_inspection_lines(selected_enemy)
        else:
            lines = self.inspection_lines(snapshot, inspected_position)
        if targeting:
            lines = ("Pick an enemy in range",) + lines[1:]
        top = 435
        if building is not None:
            # Start below the last applicable command, including mine priority.
            if targeting:
                top = self.cancel_build_button.get_abs_rect().bottom + 3
            elif building.power_draw or building.range is not None:
                top = self.priority_button.get_abs_rect().bottom + 13
            else:
                top = self.repair_button.get_abs_rect().bottom + 30
        elif selected_enemy is None:
            caption(self.screen, "TERRAIN", (886, 388), 2, ICE)
        for index, line in enumerate(lines):
            color = PAPER if index == 0 else MUTED
            if index == 2 and building is not None:
                color = (
                    UNCHARGED_COLOR if not building.connected_to_grid
                    else LIMITED_COLOR if building.efficiency < 1
                    else CHARGED_COLOR
                )
            self._text(line, PANEL_LEFT + 23, top + index * 19, color)

    def _live_enemies(self, snapshot: GameSnapshot) -> None:
        """Group only enemies already visible on the board, without forecasting spawns."""
        caption(self.screen, "ON THE FIELD", (886, 369), 2, PAPER)
        visible: dict[str, list[EnemySnapshot]] = {}
        for row in snapshot.board:
            for cell in row:
                for enemy in cell.enemies:
                    visible.setdefault(enemy.name, []).append(enemy)
        if not visible:
            self._centered("No enemies in sight.", 886, 490, MUTED)
            return
        first_y = 505 - (len(visible) - 1) * 31
        for i, (name, enemies) in enumerate(visible.items()):
            y = first_y + i * 62
            art = self.enemy_art.get(name.lower())
            if art:
                self.screen.blit(art, art.get_rect(center=(760, y)))
            hp, max_hp = sum(e.hp for e in enemies), sum(e.max_hp for e in enemies)
            self._text(f"{name}    x {len(enemies)}", 795, y - 17, PAPER)
            self.screen.fill(INK, (795, y + 9, 230, 7))
            self.screen.fill("#ee8478", (796, y + 10, round(228 * hp / max_hp), 5))
            self._centered(f"{hp:g} HP", 997, y - 8, MUTED)
        self._centered("Click a halo to follow its route.", 886, 659, MUTED)

    def _guide(self, kind: str | None) -> None:
        """Explain transmission with an illustrated example until an object is selected."""
        if kind is None:
            caption(self.screen, "POWER GRID", (886, 385), 2, ICE)
            for x in (793, 892):
                for i in range(5):
                    self.screen.fill(AMBER, (x + i * 10, 459, 6, 4))
            for x, part, title in ((785, "core", "Core"), (886, "power_node", "Relay"),
                                   (986, "gun_tower", "Tower")):
                art = self.catalog[part]
                self.screen.blit(art, art.get_rect(center=(x, 461)))
                self._centered(title, x, 507, PAPER)
            lines = ("Extend power with nodes.", "Keep towers and mines in range.",
                     "Select a building to check its links.")
        else:
            art = self.portraits[kind]
            self.screen.blit(art, art.get_rect(center=(886, 396)))
            caption(self.screen, self.labels[kind].upper(), (886, 526), 2, AMBER)
            lines = {
                "mine": ("Build on a gold deposit.", "A powered mine pays after each wave."),
                "power_plant": ("Adds power to the grid.", "Connect it to a live power source."),
                "power_node": ("Extends the reach of the grid.", "Keep it in range of a power source."),
                "gun_tower": ("Attacks individual enemies.", "High ground extends its range."),
                "cannon_tower": ("Deals damage to nearby enemies.", "High ground extends its range."),
                "slow_tower": ("Slows enemies along the route.", "High ground extends its range."),
            }[kind]
        for i, line in enumerate(lines):
            self._centered(line, 886, 566 + i * 27, MUTED)

    def _centered(self, value: str, x: int, y: int, color: pygame.ColorLike) -> None:
        surface = self.font.render(value, True, color)
        self.screen.blit(surface, surface.get_rect(center=(x, y)))

    @staticmethod
    def inspection_lines(
        snapshot: GameSnapshot, position: Position | None
    ) -> tuple[str, ...]:
        """Show the core's allocated power, transmission quality and actual supply."""
        if position is None:
            return (
                "Click a cell to inspect terrain.",
                "Click a building for its status.",
                "Choose a build button to place it.",
            )

        cell = snapshot.board[position.y][position.x]
        building = cell.building
        coordinate = f"({position.x}, {position.y})"
        if building is not None:
            grid = "CONNECTED" if building.connected_to_grid else "OFF GRID"
            if building.power_draw:
                grid += f"  Priority {building.power_priority.value.upper()}"
            source = f"#{building.power_source_id}" if building.power_source_id is not None else "None"
            lines = (
                f"{building.name} #{building.id}  {coordinate}",
                f"HP {building.hp}/{building.max_hp}  Full repair: {building.repair_cost}g",
                f"Grid: {grid}",
                f"Power eff. {building.power_efficiency:.0%}  Health eff. {building.health_efficiency:.0%}",
                f"Transmission {building.transmission_efficiency:.0%}  Final eff. {building.efficiency:.0%}",
                f"Direct source: {source}  Demand {building.power_draw}",
            )
            if building.power_supply:
                actual_supply = building.effective_power_supply if building.connected_to_grid else 0
                lines += (f"Actual supply {actual_supply}  Rated supply {building.power_supply}",)
            if building.range is not None:
                range_line = f"Range {building.range:g}  Base damage {building.damage:g}"
                if building.splash_radius is not None and building.splash_damage_ratio is not None:
                    range_line += f"  Splash {building.splash_radius:g} ({building.splash_damage_ratio:.0%})"
                lines += (
                    range_line,
                    f"Ready {building.cooldown_remaining:.1f}s  Overload: "
                    f"{'ON' if building.is_overloaded else 'OFF'}",
                    f"Manual target: #{building.target_enemy_id}" if building.target_enemy_id is not None
                    else "Manual target: Auto",
                )
            return lines + (
                "Overload service: due at settlement" if building.needs_repair
                else "Overload service: none due",
            )

        if position in snapshot.entrances:
            index = snapshot.entrances.index(position) + 1
            return (f"{coordinate}  Entrance E{index}", "Enemy spawn point", "Construction prohibited.")

        ground_note = "Standard building terrain." if cell.is_buildable else "Construction prohibited."
        terrain, note = {
            "route": ("Road", "Buildings can redirect enemy paths."),
            "mine_site": ("Mine site", "Only a full mine can fit here."),
            "high_ground": ("High ground", "Full tower footprint gains range."),
            "illegal": ("Blocked", "Construction prohibited."),
            "core": ("Core", "Reserved for the base core."),
        }.get(cell.terrain, ("Ground", ground_note))
        return (
            f"{coordinate}  Terrain: {terrain}",
            f"Cell buildable: {'Yes' if cell.is_buildable else 'No'}",
            note,
        )

    @staticmethod
    def enemy_inspection_lines(enemy: EnemySnapshot) -> tuple[str, ...]:
        """Identify the spawn entrance and distinguish attack and breach targets."""
        lines = (
            f"{enemy.name} #{enemy.id}  Entrance E{enemy.entrance_index + 1}",
            f"HP {enemy.hp:g}/{enemy.max_hp:g}  Armor {enemy.armor}",
            f"Base speed {enemy.speed:g} world units/s",
            f"Slowed: {'YES' if enemy.is_slowed else 'NO'}",
            f"Kill reward {enemy.reward}g  Core damage {enemy.damage_to_core}",
            f"Route progress {enemy.path_progress:.1f} world units",
            (
                f"Building target: #{enemy.target_building_id}"
                if enemy.target_building_id is not None
                else "Building target: None"
            ),
        )
        if enemy.breach_target_id is not None:
            lines += (f"Breach target: #{enemy.breach_target_id}",)
        if enemy.attack_damage > 0:
            lines += (f"Building damage {enemy.attack_damage}  Range {enemy.attack_range:g}",)
        return lines

    def _text(
        self, value: str, x: int, y: int, color: pygame.ColorLike,
    ) -> None:
        self.screen.blit(self.font.render(value, True, color), (x, y))
