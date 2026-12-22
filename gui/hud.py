"""One continuous instrument rail and a two-line message channel."""

from __future__ import annotations

import pygame

from grid_td.game_state import GamePhase, GameSnapshot
from gui.pixel_ui import AMBER, ICE, INK, PAPER, icon, lettering
from gui.styles import MUTED, PANEL, TEXT


class HUD:
    """Draw resources, game time, and command feedback from the latest snapshot."""

    def __init__(self, screen: pygame.Surface, font: pygame.font.Font,
                 small_font: pygame.font.Font) -> None:
        self.screen = screen
        self.font = font
        self.small_font = small_font

    def draw_status(
        self, snapshot: GameSnapshot, running: bool,
        selected_speed: float = 1.0, effective_speed: float = 1.0,
    ) -> None:
        """Keep life, money, power, wave and the actual clock readable at a glance."""
        status, report = snapshot.status, snapshot.status.power
        self.screen.fill(PANEL, (0, 0, 1080, 80))
        self.screen.fill("#52688d", (0, 76, 1080, 3))
        self.screen.fill(INK, (0, 79, 1080, 3))
        for x in (151, 294, 504, 646, 845):
            self.screen.fill(INK, (x, 12, 2, 52))
            self.screen.fill("#405073", (x + 2, 12, 2, 52))

        for x, symbol, name, value, color, available in (
            (22, "heart", "Core HP", str(status.core_hp), "#ff9185", 79),
            (169, "coin", "Gold", str(status.gold), AMBER, 78),
            (313, "power", "Supply / Demand", f"{report.total_supply}/{report.total_demand}", PAPER, 140),
            (519, None, "Grid output", f"{report.efficiency:.0%}",
             ICE if report.efficiency >= 1 else AMBER, 116),
            (665, None, "Debt", str(status.debt), AMBER if status.debt else PAPER, 68),
        ):
            if symbol:
                self.screen.blit(icon(symbol, 3), (x, 20))
                x += 43
            self._text(name, x, 9, MUTED, self.small_font)
            digits = lettering(value, 3, color, 1)
            if digits.get_width() > available:
                digits = lettering(value, 2, color)
            if digits.get_width() > available:
                digits = pygame.transform.scale(digits, (available, digits.get_height()))
            self.screen.blit(digits, digits.get_rect(midleft=(x, 47)))

        day = status.phase == GamePhase.DAY
        self.screen.blit(icon("sun" if day else "moon", 3), (862, 19))
        phase = status.phase.value.upper()
        if status.phase == GamePhase.NIGHT and not running:
            phase = "PAUSED"
        wave = status.current_wave_name or f"Wave {status.wave_index + 1}"
        if self.font.size(f"{wave}    {phase}")[0] > 160:
            wave = f"Wave {status.wave_index + 1}"
        label = phase if status.is_finished else f"{wave}    {phase}"
        self._text(label, 910, 12, PAPER, self.font)
        speed = f"{selected_speed:g}x"
        detail = f"{status.elapsed_seconds:.1f}s     {speed}"
        if effective_speed < selected_speed:
            detail = f"{status.elapsed_seconds:.1f}s   {speed}  >  {effective_speed:g}x"
        self._text(detail, 910, 41, ICE, self.small_font)

    def draw_message(self, message: str) -> None:
        """Reserve two lines for rejection reasons, actions and settlement messages."""
        self.screen.fill("#131e38", (20, 754, 664, 70))
        self.screen.fill("#405071", (20, 754, 664, 2))
        for x in (38, 47):
            pygame.draw.lines(self.screen, AMBER, False, [(x, 782), (x + 7, 789), (x, 796)], 3)
        lines = [""]
        for word in message.split():
            candidate = f"{lines[-1]} {word}".strip()
            if lines[-1] and self.small_font.size(candidate)[0] > 587:
                lines.append(word)
            else:
                lines[-1] = candidate
        y = 767 if len(lines) > 1 else 778
        for line in lines[:2]:
            self._text(line, 71, y, TEXT, self.small_font)
            y += 22

    def _text(self, value: str, x: int, y: int, color: pygame.ColorLike,
              font: pygame.font.Font) -> None:
        self.screen.blit(font.render(value, True, color), (x, y))
