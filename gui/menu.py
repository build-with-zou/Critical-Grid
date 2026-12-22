"""Illustrated title and campaign map for the playable demo."""

from __future__ import annotations

from math import sin
from pathlib import Path

import pygame

from grid_td.game_state import GameSnapshot
from grid_td.levels import LevelDefinition
from gui.landscape import terrain_art
from gui.pixel_ui import AMBER, INK, PAPER, bezel, caption, cut_rect, icon, keycap, lettering
from gui.styles import WINDOW_SIZE


def _logo() -> pygame.Surface:
    """Build a two-tone pixel wordmark with a shaded lower face and dark extrusion."""
    canvas = pygame.Surface((950, 136), pygame.SRCALPHA)
    for word, x, colors in (
        ("CRITICAL", 30, ("#fffef1", "#ffe8ac", "#ffbc60", "#d96940", "#823840")),
        ("GRID", 628, ("#e9ffff", "#9af4ff", "#46c6fa", "#3683d8", "#334783")),
    ):
        for y, color in ((30, INK), (14, INK), (24, colors[4]), (18, colors[3]),
                         (12, colors[0]), (15, colors[1]), (15, colors[2])):
            glyph = lettering(word, 13, color, 5)
            if color == INK:
                for dx, dy in ((-5, 0), (5, 0), (0, -5), (0, 5)):
                    canvas.blit(glyph, (x + dx, y + dy))
            elif color == colors[2]:
                canvas.blit(glyph, (x, y + 47), (0, 47, glyph.get_width(), 44))
            else:
                canvas.blit(glyph, (x, y))
    return canvas.subsurface(canvas.get_bounding_rect()).copy()


class MenuView:
    """Keep navigation on the scenery, with a single real destination."""

    def __init__(self, screen: pygame.Surface, level: LevelDefinition,
                 snapshot: GameSnapshot) -> None:
        """Use the initial game snapshot for the exact playable terrain preview."""
        self.screen = screen
        self.level = level
        self.heading_font = pygame.font.SysFont("arial", 29, bold=True)
        self.body_font = pygame.font.SysFont("arial", 20, bold=True)
        art = Path(__file__).resolve().parent / "assets"
        self.scenes = {
            view: pygame.transform.scale(pygame.image.load(str(art / filename)).convert(), WINDOW_SIZE)
            for view, filename in (("start", "frontier-dusk.png"), ("levels", "frontier-valley.png"))
        }
        self.logo = _logo()
        core = pygame.image.load(str(art / "buildings" / "core-v2.png")).convert_alpha()
        self.preview = pygame.transform.scale(terrain_art(snapshot), (216, 126))
        dx, dy = self.preview.get_width() / snapshot.width, self.preview.get_height() / snapshot.height
        for row in snapshot.board:
            for cell in row:
                building = cell.building
                if building and building.kind == "core" and cell.position == building.position:
                    center = (round((cell.position.x + building.width / 2) * dx),
                              round((cell.position.y + building.height / 2) * dy))
                    marker = pygame.transform.scale(core, (20, 20))
                    self.preview.blit(marker, marker.get_rect(center=center))
        for entry in snapshot.entrances:
            center = (round((entry.x + .5) * dx), round((entry.y + .5) * dy))
            pygame.draw.circle(self.preview, INK, center, 5)
            pygame.draw.circle(self.preview, "#ff7460", center, 3)
        self.buttons = {
            "start": {"enter": pygame.Rect(414, 292, 252, 76)},
            "levels": {
                "play": pygame.Rect(760, 706, 202, 68),
                "back": pygame.Rect(26, 28, 138, 52),
            },
        }
        self.base = pygame.Rect(480, 200, 164, 198)

    def action_at(self, view: str, position: tuple[int, int]) -> str | None:
        """Let either the base on the map or the launch button start the mission."""
        if view == "levels" and self.base.collidepoint(position):
            return "play"
        return next(
            (action for action, rect in self.buttons[view].items() if rect.collidepoint(position)),
            None,
        )

    def draw(self, view: str, mouse_pos: tuple[int, int]) -> None:
        """Draw the foreground at native resolution after scaling the backdrop."""
        self.screen.blit(self.scenes[view], (0, 0))
        hovered = self.action_at(view, mouse_pos)
        if view == "start":
            self._draw_start(hovered)
        else:
            self._draw_levels(hovered)

    def _draw_start(self, hovered: str | None) -> None:
        """Light a few stars in the open sky above the valley."""
        time = pygame.time.get_ticks() / 1000
        for i in range(44):
            x, y = (173 * i + 37) % 1078, (97 * i + 37) % 366
            t = sin(time * 1.6 + i * 7)
            self.screen.fill("#87c8ff" if t > .5 else "#434d83", (x, y, 2, 2))
            if t > .98:
                self.screen.fill("#e9ffff", (x - 2, y, 6, 2))
                self.screen.fill("#e9ffff", (x, y - 2, 2, 6))
        self.screen.blit(self.logo, self.logo.get_rect(center=(540, 166)))
        self._button(self.buttons["start"]["enter"], "PLAY", hovered == "enter")

    def _draw_levels(self, hovered: str | None) -> None:
        """Anchor a numbered locator above the illustrated core, clear of its glow."""
        self._button(self.buttons["levels"]["back"], "BACK", hovered == "back", secondary=True)
        heading = pygame.Rect(358, 26, 364, 60)
        bezel(self.screen, heading)
        caption(self.screen, "SELECT LEVEL", heading.center, 4, PAPER, 1)

        offset = round(sin(pygame.time.get_ticks() / 340) * 4)
        pin = pygame.Rect(516, 199 + offset, 88, 58)
        for dy, color in ((4, INK), (0, AMBER)):
            pygame.draw.polygon(self.screen, color, (
                (542, pin.bottom - 6 + dy), (578, pin.bottom - 6 + dy),
                (560, pin.bottom + 13 + dy),
            ))
        cut_rect(self.screen, pin.inflate(6, 6), INK, 7)
        cut_rect(self.screen, pin, PAPER if hovered == "play" else AMBER, 6)
        cut_rect(self.screen, pin.inflate(-8, -8), "#222a50")
        caption(self.screen, "01", pin.center, 4, PAPER, 1)

        bezel(self.screen, pygame.Rect(74, 652, 932, 174))
        bezel(self.screen, pygame.Rect(96, 668, 232, 142))
        self.screen.blit(self.preview, (104, 676))
        self._text(self.level.name.upper(), (357, 678), self.heading_font, PAPER)
        self.screen.fill("#47577a", (358, 720, 360, 2))
        for i, (symbol, label) in enumerate((
            ("flag", f"{len(self.level.waves)} waves"),
            ("coin", f"{self.level.starting_gold} gold"),
            ("heart", f"{self.level.starting_core_hp} HP"),
        )):
            x = 357 + i * 126
            self.screen.blit(icon(symbol), (x, 733))
            self._text(label, (x + 30, 733), self.body_font, PAPER)
        self.screen.blit(icon("power"), (357, 770))
        count = len(self.level.grid_map.spawn_entrances)
        entrances = "entrance" if count == 1 else "entrances"
        self._text(f"Defend the core from {count} {entrances}", (387, 770), self.body_font, "#b7cee4")
        self._button(self.buttons["levels"]["play"], "START", hovered == "play")

    def _button(self, rect: pygame.Rect, label: str, hot: bool, *, secondary: bool = False) -> None:
        """Pair the forward action with a chunky play triangle."""
        x, y = keycap(self.screen, rect, hot, primary=not secondary)
        if secondary:
            caption(self.screen, label, (x, y), 3)
            return
        size = 5 if label == "PLAY" else 4
        face = lettering(label, size, INK, 1)
        left = x - (face.get_width() + 40) // 2
        for i in range(6):
            self.screen.fill(INK, (left + i * 4, y - 15 + i * 2, 4, 30 - i * 4))
        self.screen.blit(face, face.get_rect(midleft=(left + 40, y)))

    def _text(self, label: str, position: tuple[int, int], font: pygame.font.Font,
              color: str) -> None:
        self.screen.blit(font.render(label, True, color), position)
