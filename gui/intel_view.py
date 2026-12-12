"""Wave forecasts rendered below the board from immutable snapshots."""

from __future__ import annotations

from html import escape

import pygame
import pygame_gui
from pygame_gui.elements import UIButton, UITextBox

from grid_td.game_state import GameSnapshot
from gui.pixel_ui import AMBER, PAPER, bezel, caption


def overview_lines(snapshot: GameSnapshot) -> tuple[str, ...]:
    """Format only the public preview fields and keep the board's entrance order."""
    intel = snapshot.status.free_intel
    if intel is None:
        return ("No incoming wave.",)
    entrances = ", ".join(
        f"E{index}" for index, position in enumerate(snapshot.entrances, 1)
        if position in intel.entrances
    )
    enemies = ", ".join(intel.enemy_names or intel.enemy_kinds)
    traits = ", ".join(tag.replace("_", " ").title() for tag in intel.tags)
    return (
        f"{intel.wave_name}  |  Threat: {intel.threat.title()}",
        f"Entrances: {entrances or 'Unknown'}",
        f"Enemies: {enemies or 'None listed'}",
        f"Traits: {traits or 'None'}",
        intel.briefing,
    )


def detail_lines(snapshot: GameSnapshot, timeline: bool = False) -> tuple[str, ...]:
    """Format the purchased schedule in core order, with time relative to night start."""
    intel = snapshot.status.detailed_intel
    if intel is None or not intel.is_detailed:
        if snapshot.status.free_intel is None:
            return ("No incoming wave.",)
        if snapshot.status.is_finished or snapshot.status.core_hp <= 0:
            return ("Detailed intel is unavailable after the game ends.",)
        return ("Use Wave Intel to unlock counts, groups and spawn times.",)

    def entrance_label(index: int) -> str:
        """Resolve the zero-based schedule index against the map's entrance list."""
        return f"E{index + 1}" if 0 <= index < len(snapshot.entrances) else "Unknown"

    summary = (
        f"{intel.total_enemies} enemies  |  Spawn window {intel.spawn_window_seconds:g}s",
        f"Estimated duration {intel.estimated_duration_seconds:.1f}s",
    )
    if timeline:
        return summary + ("Spawns from night start:",) + tuple(
            f"{spawn.at_seconds:g}s  {spawn.enemy_name}  {entrance_label(spawn.entrance_index)}"
            for spawn in intel.spawn_timeline
        )
    return summary + tuple(
        f"{group.count} × {group.enemy_name}  {entrance_label(group.entrance_index)}\n"
        f"{group.first_spawn_seconds:g}–{group.last_spawn_seconds:g}s"
        f"  |  Interval {group.interval_seconds:g}s"
        for group in intel.groups
    )


class IntelView:
    """Keep public and purchased intel visible in separate scrollable columns."""

    def __init__(
        self, screen: pygame.Surface, manager: pygame_gui.UIManager, font: pygame.font.Font,
        enemies: dict[str, pygame.Surface],
    ) -> None:
        """Place the panel and its page controls in the space below the map legend."""
        self.screen = screen
        self.font = font
        self.enemies = {kind: pygame.transform.scale_by(sprite, 2) for kind, sprite in enemies.items()}
        self.wave_art = []
        self.locked_text = ""
        manager.get_theme().load_theme({
            "#wave_intel_text": {
                "colours": {"dark_bg": "#1b2543", "normal_text": "#d9e8f6", "normal_border": "#1b2543"},
                "misc": {"line_spacing": "1.0", "padding": "2,2", "border_width": "0", "shadow_width": "0"},
            },
        })
        self.overview = UITextBox(
            "", pygame.Rect(39, 588, 300, 139), manager, object_id="#wave_intel_text",
        )
        self.details = UITextBox(
            "", pygame.Rect(365, 588, 300, 139), manager, object_id="#wave_intel_text",
        )
        self.groups_button = UIButton(pygame.Rect(485, 547, 83, 32), "Groups", manager, visible=0)
        self.timeline_button = UIButton(pygame.Rect(574, 547, 91, 32), "Timeline", manager, visible=0)
        self._content = None

    def update(self, snapshot: GameSnapshot) -> None:
        """Refresh on intel changes and reset the detail page when a new wave arrives."""
        status = snapshot.status
        content = (
            status.free_intel, status.detailed_intel, snapshot.entrances,
            status.is_finished or status.core_hp <= 0,
        )
        if content == self._content:
            return
        self._content = content
        self.wave_art = [
            self.enemies[kind] for kind in (status.free_intel.enemy_kinds if status.free_intel else ())
            if kind in self.enemies
        ]
        self.overview.set_text(self._markup(overview_lines(snapshot)))
        self.show_page(snapshot)

    def show_page(self, snapshot: GameSnapshot, *, timeline: bool = False) -> None:
        """Render either schedule page, with page controls available only after unlock."""
        intel = snapshot.status.detailed_intel
        for button in (self.groups_button, self.timeline_button):
            if intel is not None and intel.is_detailed:
                button.show()
                button.unselect()
            else:
                button.hide()
        if intel is not None and intel.is_detailed:
            (self.timeline_button if timeline else self.groups_button).select()
        lines = detail_lines(snapshot, timeline)
        self.details.set_text(self._markup(lines))
        if intel is not None and intel.is_detailed:
            self.details.show()
        else:
            self.details.hide()
            self.locked_text = lines[0]

    def draw(self) -> None:
        """Draw the panel frame beneath the managed text boxes and buttons."""
        bezel(self.screen, pygame.Rect(20, 537, 664, 207))
        self.screen.fill("#465778", (349, 556, 2, 167))
        caption(self.screen, "INCOMING", (86, 564), 2, PAPER)
        for i, art in enumerate(self.wave_art):
            self.screen.blit(art, (158 + i * 36, 550))
        if self.details.visible:
            caption(self.screen, "INTEL", (404, 564), 2, AMBER)
        else:
            caption(self.screen, "WAVE INTEL", (521, 564), 2, AMBER)
            lines = [""]
            for word in self.locked_text.split():
                candidate = f"{lines[-1]} {word}".strip()
                if self.font.size(candidate)[0] > 259:
                    lines.append(word)
                else:
                    lines[-1] = candidate
            for i, line in enumerate(lines):
                text = self.font.render(line, True, "#c1d5e9")
                self.screen.blit(text, text.get_rect(center=(521, 613 + i * 24)))

    @staticmethod
    def _markup(lines: tuple[str, ...]) -> str:
        """Treat level-authored text as literal text before adding layout breaks."""
        return "<br>".join(escape(line).replace("\n", "<br>") for line in lines)
