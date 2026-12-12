"""Start and level-selection screens for the playable GUI."""

from __future__ import annotations

from pathlib import Path

import pygame

from grid_td.levels import LevelDefinition
from grid_td.position import Position
from gui.styles import BACKGROUND, MUTED, TEXT, WINDOW_SIZE


ACCENT = (94, 216, 172)
GOLD = (225, 185, 105)
CARD = (25, 36, 51)
BORDER = (64, 87, 98)


class MenuView:
    """Draw the pre-game screens and map their buttons to navigation actions."""

    def __init__(self, screen: pygame.Surface, level: LevelDefinition) -> None:
        """Use the same validated level definition that starts the game."""
        self.screen = screen
        self.level = level
        font_path = next(
            (
                path
                for name in ("microsoftyahei", "simhei", "notosanscjk", "arialunicode")
                if (path := pygame.font.match_font(name)) is not None
            ),
            None,
        )
        self.title_font = pygame.font.Font(font_path, 58)
        self.heading_font = pygame.font.Font(font_path, 34)
        self.body_font = pygame.font.Font(font_path, 22)
        self.small_font = pygame.font.Font(font_path, 17)
        self.button_font = pygame.font.Font(font_path, 23)
        art = Path(__file__).resolve().parent / "assets"
        core = pygame.image.load(str(art / "buildings" / "core-v2.png")).convert_alpha()
        gun = pygame.image.load(str(art / "buildings" / "gun_tower-base.png")).convert_alpha()
        gun.blit(pygame.image.load(str(art / "buildings" / "gun_tower-head.png")).convert_alpha(), (0, 0))
        self.core_art = pygame.transform.scale(core, (170, 170))
        self.gun_art = pygame.transform.scale(gun, (104, 104))
        self.enemy_art = {
            name: pygame.transform.scale(
                pygame.image.load(str(art / "enemies" / f"{name}.png")).convert_alpha(),
                (42, 42),
            ) for name in ("basic", "fast", "armored", "saboteur")
        }
        self.buttons = {
            "start": {"enter": pygame.Rect(100, 525, 290, 62)},
            "levels": {
                "play": pygame.Rect(700, 558, 245, 58),
                "back": pygame.Rect(92, 675, 140, 44),
            },
        }

    def action_at(self, view: str, position: tuple[int, int]) -> str | None:
        """Return the action for a clicked menu button, if any."""
        return next(
            (action for action, rect in self.buttons[view].items() if rect.collidepoint(position)),
            None,
        )

    def draw(self, view: str, mouse_pos: tuple[int, int]) -> None:
        """Render a menu screen with the same console palette as the game."""
        self.screen.fill(BACKGROUND)
        self._draw_atmosphere()
        self._text("CRITICAL GRID  /  FRONTIER CONTROL", (94, 53), self.small_font, ACCENT)
        pygame.draw.line(self.screen, BORDER, (92, 91), (988, 91), 1)
        if view == "start":
            self._draw_start(mouse_pos)
        else:
            self._draw_levels(mouse_pos)
        pygame.draw.line(self.screen, BORDER, (92, 777), (988, 777), 1)
        self._text("POWER  •  DEFENSE  •  SURVIVAL", (94, 789), self.small_font, MUTED)

    def _draw_atmosphere(self) -> None:
        """Use broad orbital shapes and sparse stars instead of a square grid."""
        pygame.draw.circle(self.screen, (22, 37, 52), (818, 408), 356, width=55)
        pygame.draw.circle(self.screen, (32, 54, 67), (818, 408), 251, width=1)
        for index in range(46):
            x = (index * 197 + 73) % WINDOW_SIZE[0]
            y = (index * 127 + 39) % WINDOW_SIZE[1]
            self.screen.set_at((x, y), (61, 86, 99))

    def _draw_start(self, mouse_pos: tuple[int, int]) -> None:
        """Show the title, entry action, and a schematic of the defense map."""
        self._text("CRITICAL", (93, 208), self.title_font, TEXT)
        self._text("GRID", (93, 278), self.title_font, ACCENT)
        self._text("BUILD THE GRID / HOLD THE LINE", (100, 393), self.body_font, TEXT)
        self._text("Plan power. Place defenses. Survive eight nights.", (100, 432), self.small_font, MUTED)
        self._button(self.buttons["start"]["enter"], "ENTER   →", mouse_pos)

        # The hero scene reuses actual world art rather than abstract placeholders.
        panel = pygame.Rect(535, 151, 453, 536)
        pygame.draw.rect(self.screen, CARD, panel, border_radius=12)
        pygame.draw.rect(self.screen, BORDER, panel, width=1, border_radius=12)
        self._text("SIGNAL  /  NIGHT APPROACHING", (558, 178), self.small_font, MUTED)
        pygame.draw.circle(self.screen, (35, 72, 85), (783, 390), 169, width=2)
        pygame.draw.circle(self.screen, (46, 91, 100), (783, 390), 130, width=1)
        self.screen.blit(self.core_art, self.core_art.get_rect(center=(796, 394)))
        self.screen.blit(self.gun_art, self.gun_art.get_rect(center=(630, 508)))
        for name, center in (("basic", (675, 298)), ("fast", (617, 362)),
                             ("armored", (911, 298)), ("saboteur", (923, 450))):
            art = self.enemy_art[name]
            self.screen.blit(art, art.get_rect(center=center))
        self._text("CORE ONLINE    /    DEFENSES READY", (558, 631), self.small_font, GOLD)

    def _draw_levels(self, mouse_pos: tuple[int, int]) -> None:
        """Present the bundled level with its actual map and starting resources."""
        self._text("SELECT LEVEL", (92, 125), self.heading_font, TEXT)
        self._text("Choose a frontier base and begin deployment.", (94, 175), self.small_font, MUTED)

        card = pygame.Rect(92, 224, 896, 424)
        pygame.draw.rect(self.screen, CARD, card, border_radius=12)
        pygame.draw.rect(self.screen, BORDER, card, width=1, border_radius=12)
        pygame.draw.rect(self.screen, ACCENT, pygame.Rect(92, 224, 5, 424), border_radius=2)
        self._text("01", (123, 255), self.title_font, ACCENT)
        self._text(self.level.name.upper(), (237, 264), self.heading_font, TEXT)
        self._text("UNLOCKED  /  DYNAMIC ENEMY PATHS", (240, 316), self.small_font, GOLD)
        pygame.draw.line(self.screen, BORDER, (237, 356), (944, 356), 1)
        grid = self.level.grid_map
        self._text(
            f"{grid.width} × {grid.height} cells", (240, 388), self.body_font, MUTED,
        )
        self._text(
            f"{len(grid.spawn_entrances)} entrances   /   {len(self.level.waves)} waves",
            (240, 427), self.small_font, MUTED,
        )
        self._text(
            f"Starting gold {self.level.starting_gold}   /   Core HP {self.level.starting_core_hp}",
            (240, 464), self.small_font, MUTED,
        )
        self._draw_level_map(grid)
        self._button(self.buttons["levels"]["play"], "START LEVEL   →", mouse_pos)
        self._button(self.buttons["levels"]["back"], "←  BACK", mouse_pos, secondary=True)

    def _draw_level_map(self, grid) -> None:
        """Show terrain topology without drawing cell borders or a false route."""
        panel = pygame.Rect(691, 376, 272, 154)
        pygame.draw.rect(self.screen, (19, 31, 43), panel, border_radius=6)
        colors = {
            "ground": (42, 58, 68), "route": (91, 80, 68),
            "mine": (107, 88, 48), "high": (50, 76, 94),
        }
        size = 7
        for y in range(grid.height):
            for x in range(grid.width):
                pos = Position(x, y)
                color = (
                    colors["mine"] if grid.is_mine_site(pos) else
                    colors["route"] if grid.is_route(pos) else
                    colors["high"] if grid.is_high_ground(pos) else colors["ground"]
                )
                pygame.draw.rect(self.screen, color, (701 + x * size, 380 + y * size, size, size))

    def _button(
        self,
        rect: pygame.Rect,
        label: str,
        mouse_pos: tuple[int, int],
        *,
        secondary: bool = False,
    ) -> None:
        """Draw an accessible text button with a hover state."""
        hovered = rect.collidepoint(mouse_pos)
        if secondary:
            fill = (38, 53, 65) if hovered else CARD
            color = TEXT
        else:
            fill = (125, 231, 188) if hovered else ACCENT
            color = BACKGROUND
        pygame.draw.rect(self.screen, fill, rect, border_radius=6)
        if secondary:
            pygame.draw.rect(self.screen, BORDER, rect, width=1, border_radius=6)
        text = self.button_font.render(label, True, color)
        self.screen.blit(text, text.get_rect(center=rect.center))

    def _text(
        self,
        label: str,
        position: tuple[int, int],
        font: pygame.font.Font,
        color: tuple[int, int, int],
    ) -> None:
        self.screen.blit(font.render(label, True, color), position)
