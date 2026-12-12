"""Top resource status and bottom event-message rendering."""

from __future__ import annotations

import pygame

from grid_td.game_state import GamePhase, GameSnapshot
from gui.styles import BACKGROUND, CHARGED_COLOR, LIMITED_COLOR, MUTED, PANEL, TEXT, UNCHARGED_COLOR


class HUD:
    """Draw game status without handling input or changing simulation state."""

    def __init__(
        self,
        screen: pygame.Surface,
        font: pygame.font.Font,
        small_font: pygame.font.Font,
        title_font: pygame.font.Font,
    ) -> None:
        self.screen = screen
        self.font = font
        self.small_font = small_font
        self.title_font = title_font

    def draw_status(
        self, snapshot: GameSnapshot, running: bool,
        selected_speed: float = 1.0, effective_speed: float = 1.0,
    ) -> None:
        """Show snapshot resources and phase alongside frontend pause and speed state."""
        status = snapshot.status
        report = status.power
        activity = (
            "PLANNING" if status.phase == GamePhase.DAY
            else "RUNNING" if running and status.phase == GamePhase.NIGHT
            else "PAUSED" if status.phase == GamePhase.NIGHT
            else "FINISHED"
        )
        pygame.draw.rect(
            self.screen, PANEL, pygame.Rect(18, 16, 1044, 96), border_radius=8
        )
        pygame.draw.rect(self.screen, (63, 88, 99), pygame.Rect(18, 16, 1044, 96), 1, border_radius=8)
        pygame.draw.rect(self.screen, CHARGED_COLOR, pygame.Rect(18, 16, 5, 96), border_radius=2)
        self._text("CRITICAL GRID", 34, 25, font=self.title_font)
        self._text(
            f"Wave {status.wave_index + 1}: {status.current_wave_name}"
            f"   {status.phase.value.upper()}   {activity}",
            339, 26, color=MUTED, font=self.small_font,
        )
        speed = f"Speed {selected_speed:g}x"
        if effective_speed < selected_speed:
            speed += f"   BULLET TIME {effective_speed:g}x"
        self._text(
            f"Time {status.elapsed_seconds:.1f}s   {speed}",
            339, 50, color=MUTED, font=self.small_font,
        )
        resources = (
            ("GOLD", str(status.gold), (245, 198, 105), 130),
            ("DEBT", str(status.debt), LIMITED_COLOR, 130),
            ("CORE HP", str(status.core_hp), UNCHARGED_COLOR, 150),
            ("POWER", f"{report.total_supply}/{report.total_demand}", CHARGED_COLOR, 170),
            ("GRID OUTPUT", f"{report.efficiency:.0%}", CHARGED_COLOR, 170),
        )
        x = 34
        for label, value, color, width in resources:
            pygame.draw.rect(self.screen, BACKGROUND, pygame.Rect(x, 74, width, 32), border_radius=4)
            self._text(label, x + 8, 80, color=MUTED, font=self.small_font)
            self._text(value, x + width - self.small_font.size(value)[0] - 8, 80,
                       color=color, font=self.small_font)
            x += width + 8

    def draw_message(self, message: str) -> None:
        """Wrap the event message by rendered width and show at most two lines."""
        pygame.draw.rect(
            self.screen, PANEL, pygame.Rect(18, 744, 1044, 80), border_radius=8
        )
        pygame.draw.rect(self.screen, (63, 88, 99), pygame.Rect(18, 744, 1044, 80), 1, border_radius=8)
        pygame.draw.rect(self.screen, CHARGED_COLOR, pygame.Rect(18, 744, 4, 80), border_radius=2)
        self._text("EVENT", 34, 753, color=MUTED, font=self.small_font)
        words = message.split()
        lines: list[str] = []
        current = ""
        for word in words:
            candidate = f"{current} {word}".strip()
            # Measure rendered width so variable-width text stays inside the panel.
            if current and self.small_font.size(candidate)[0] > 1000:
                lines.append(current)
                current = word
            else:
                current = candidate
        if current:
            lines.append(current)
        for index, line in enumerate(lines[:2]):
            self._text(line, 34, 776 + index * 22, font=self.small_font)

    def _text(
        self,
        value: str,
        x: int,
        y: int,
        *,
        color: tuple[int, int, int] = TEXT,
        font: pygame.font.Font | None = None,
    ) -> None:
        surface = (font or self.font).render(value, True, color)
        self.screen.blit(surface, (x, y))
