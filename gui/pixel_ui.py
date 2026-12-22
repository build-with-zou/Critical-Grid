"""Original pixel lettering, instrument icons and stepped metal trim."""

from __future__ import annotations

from functools import lru_cache

import pygame


INK = "#080e26"
PAPER = "#fff1c6"
AMBER = "#ffca5d"
ICE = "#91e8fc"

# Seven scanlines per glyph. Keep small headings on the same pixel grid as the logo.
_GLYPHS = {
    "A": (14, 17, 17, 31, 17, 17, 17), "B": (30, 17, 17, 30, 17, 17, 30),
    "C": (15, 16, 16, 16, 16, 16, 15), "D": (30, 17, 17, 17, 17, 17, 30),
    "E": (31, 16, 16, 30, 16, 16, 31), "F": (31, 16, 16, 30, 16, 16, 16),
    "G": (15, 16, 16, 23, 17, 17, 15), "H": (17, 17, 17, 31, 17, 17, 17),
    "I": (7, 2, 2, 2, 2, 2, 7), "J": (7, 2, 2, 2, 2, 18, 12),
    "K": (17, 18, 20, 24, 20, 18, 17), "L": (16, 16, 16, 16, 16, 16, 31),
    "M": (17, 27, 21, 21, 17, 17, 17), "N": (17, 25, 25, 21, 19, 19, 17),
    "O": (14, 17, 17, 17, 17, 17, 14), "P": (30, 17, 17, 30, 16, 16, 16),
    "Q": (14, 17, 17, 17, 21, 18, 13), "R": (30, 17, 17, 30, 20, 18, 17),
    "S": (15, 16, 16, 14, 1, 1, 30), "T": (31, 4, 4, 4, 4, 4, 4),
    "U": (17, 17, 17, 17, 17, 17, 14), "V": (17, 17, 17, 17, 17, 10, 4),
    "W": (17, 17, 17, 21, 21, 21, 10), "X": (17, 17, 10, 4, 10, 17, 17),
    "Y": (17, 17, 10, 4, 4, 4, 4), "Z": (31, 1, 2, 4, 8, 16, 31),
    "0": (14, 17, 19, 21, 25, 17, 14), "1": (4, 12, 4, 4, 4, 4, 14),
    "2": (14, 17, 1, 6, 8, 16, 31), "3": (30, 1, 1, 14, 1, 1, 30),
    "4": (2, 6, 10, 18, 31, 2, 2), "5": (31, 16, 16, 30, 1, 1, 30),
    "6": (14, 16, 16, 30, 17, 17, 14), "7": (31, 1, 2, 4, 8, 8, 8),
    "8": (14, 17, 17, 14, 17, 17, 14), "9": (14, 17, 17, 15, 1, 1, 14),
    "/": (1, 1, 2, 4, 8, 16, 16), "%": (17, 1, 2, 4, 8, 16, 17),
    "-": (0, 0, 0, 31, 0, 0, 0), " ": (0,) * 7,
}


@lru_cache(maxsize=128)
def lettering(value: str, size: int, color: str, weight: int = 0) -> pygame.Surface:
    """Rasterize short captions once, leaving a clear gap between strokes."""
    width = sum(4 if char in "I " else 6 for char in value) - 1
    result = pygame.Surface((width * size + weight, 7 * size), pygame.SRCALPHA)
    x = 0
    for char in value:
        columns = 3 if char in "I " else 5
        for y, row in enumerate(_GLYPHS[char]):
            for col in range(columns):
                if row & (1 << (columns - col - 1)):
                    result.fill(color, (x + col * size, y * size, size + weight, size))
        x += (columns + 1) * size
    return result


def caption(screen: pygame.Surface, value: str, center: tuple[int, int],
            size: int = 2, color: str = PAPER, weight: int = 0) -> None:
    """Center a pixel label with a one-step shadow."""
    art = lettering(value, size, color, weight)
    rect = art.get_rect(center=center)
    screen.blit(lettering(value, size, INK, weight), rect.move(0, max(2, size // 2)))
    screen.blit(art, rect)


def cut_rect(screen: pygame.Surface, rect: pygame.Rect, color: str, cut: int = 4) -> None:
    """Clip the four corners on a hard pixel boundary."""
    screen.fill(color, rect.inflate(-cut * 2, 0))
    screen.fill(color, rect.inflate(0, -cut * 2))


def bezel(screen: pygame.Surface, rect: pygame.Rect, face: str = "#1b2543") -> None:
    """Inset a field into a blue steel housing."""
    cut_rect(screen, rect, INK, 6)
    cut_rect(screen, rect.inflate(-4, -4), "#7184a0")
    cut_rect(screen, rect.inflate(-4, -8).move(0, 2), "#374669")
    cut_rect(screen, rect.inflate(-12, -12), INK, 2)
    cut_rect(screen, rect.inflate(-16, -16), face, 2)


def keycap(screen: pygame.Surface, rect: pygame.Rect, hot: bool = False,
           pressed: bool = False, primary: bool = False) -> tuple[int, int]:
    """Draw a raised switch and return the center of its moving face."""
    if primary:
        bottom, edge, top = "#893b36", "#ff9939", "#fff5af"
        face = "#ffe585" if hot else "#ffc452"
    else:
        bottom, edge, top = "#17203d", "#4b6590", "#95bcde"
        face = "#526b99" if hot else "#344768"
    cut_rect(screen, rect, INK, 8)
    r = rect.inflate(-6, -6)
    cut_rect(screen, r, bottom, 5)
    r.height -= 5
    if pressed:
        r.y += 4
    cut_rect(screen, r, top, 5)
    cut_rect(screen, r.inflate(0, -6).move(0, 3), edge, 4)
    cut_rect(screen, r.inflate(-8, -8), face, 2)
    return r.center


# Hand-drawn 12-pixel silhouettes with independent light, midtone and shadow.
_ICONS = {
    "heart": (
        "............", "..###..###..", ".#wwr##rrr#.", "#wwrrrrrrrr#",
        "#wrrrrrrrrr#", "#rrrrrrrrrs#", ".#rrrrrrrs#.", "..#rrrrss#..",
        "...#rrss#...", "....#ss#....", ".....##.....", "............",
    ),
    "coin": (
        "...######...", "..#wwwwyy#..", ".#wyyyyyyo#.", "#wyyoooyyyo#",
        "#wyoyyyoyyo#", "#wyooyyoyyo#", "#yyyoyyoyyo#", "#yyyoooyyyo#",
        "#oyyyyyyyoq#", ".#ooyyyyoo#.", "..#ooooqq#..", "...######...",
    ),
    "power": (
        ".....######.", "....#wyyy#..", "....#wyy#...", "...#wyy#....",
        "..#wyyy####.", "..#yyyyyyo#.", ".####yyyq#..", "....#yyq#...",
        "...#yyq#....", "...#yq#.....", "..#yq#......", "..##........",
    ),
    "flag": (
        ".##.........", "#yy#........", ".########...", ".#w#wwrrr##.",
        ".#w#rrrrrrr#", ".#w#rrrss##.", ".#w#####s#..", ".#w#...##...",
        ".#w#........", ".#w#........", ".#y#........", ".###........",
    ),
    "sun": (
        ".....yy.....", "..y..oo..y..", "...o....o...", "....yyyy....",
        "...ywwwyo...", "yo.ywwyyo.oy", "yo.yyyyyo.oy", "...oyyyoo...",
        "....oooo....", "...o....o...", "..y..oo..y..", ".....yy.....",
    ),
    "moon": (
        "....#####...", "..##wwb#....", ".#wwwb#.....", ".#wwbb#..w..",
        "#wwbb#..www.", "#wbbb#...w..", "#wbbbb#.....", "#bbbbb####w#",
        ".#bbbbbbbbb#", ".##bbbbbba#.", "...#aaaa##..", "....####....",
    ),
}


@lru_cache(maxsize=24)
def icon(kind: str, scale: int = 2) -> pygame.Surface:
    """Return a nearest-neighbor resource or time icon."""
    palette = dict(w="#fff8d8", y="#ffcc49", o="#ed8636", q="#aa5034",
                   r="#ff6060", s="#ae3451", b="#85defe", a="#5181dc")
    palette["#"] = INK
    art = pygame.Surface((12, 12), pygame.SRCALPHA)
    for y, row in enumerate(_ICONS[kind]):
        for x, code in enumerate(row):
            if code != ".":
                art.set_at((x, y), palette[code])
    return pygame.transform.scale_by(art, scale)
