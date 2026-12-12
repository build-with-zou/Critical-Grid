"""Paint contiguous terrain at two screen pixels per brush pixel."""

from __future__ import annotations

from functools import lru_cache
from random import Random

import pygame

from grid_td.game_state import GamePhase, GameSnapshot
from gui.styles import CELL


def terrain_art(snapshot: GameSnapshot) -> pygame.Surface:
    """Reuse the landscape across changes to buildings, visitors and the clock."""
    rows = tuple(tuple(cell.terrain for cell in row) for row in snapshot.board)
    return _paint(rows, snapshot.status.phase == GamePhase.NIGHT)


@lru_cache(maxsize=2)
def site_icon(kind: str) -> pygame.Surface:
    """Use the same ore and ridge motifs for the legend and the play field."""
    return pygame.transform.scale(_paint(((kind,) * 3,) * 3, False), (30, 30))


@lru_cache(maxsize=3)
def pool_of_light(radius: int) -> pygame.Surface:
    """Soft bands of blue light on the terrain around an active building."""
    art = pygame.Surface((radius * 2, radius * 2))
    for r in range(radius, 0, -2):
        a = (1 - r / radius) ** 2
        color = (round(32 * a), round(91 * a), round(114 * a))
        pygame.draw.circle(art, color, (radius, radius), r)
    return art


def _pine(art: pygame.Surface, x: int, y: int, size: int, rng: Random) -> None:
    """Layer lit boughs over a dark silhouette, anchored at the tree's base."""
    pygame.draw.ellipse(art, "#183143", (x - 4, y - 2, 11, 3))
    art.fill("#342037", (x - 1, y - 5, 2, 5))
    light = rng.choice(("#427575", "#58847c", "#3f6868", "#477366"))
    for row in range(size - 2, -1, -1):
        width = int(row * .29) + (row % 4) // 2
        py = y - size + row
        art.fill("#101e38", (x - width, py, width * 2 + 1, 2))
        art.fill("#204358", (x - width, py, width + 1, 1))
        if row % 4 != 3:
            art.fill(light, (x - width, py, 1 + width // 2, 1))


def _ore(art: pygame.Surface, x: int, y: int) -> None:
    """A group of gold crystals occupies the middle of a mine deposit."""
    for dx, dy, h in ((-4, 0, 6), (4, 0, 8), (0, 1, 11), (-2, 3, 5), (3, 3, 5)):
        u, v = x + dx, y + dy
        points = [(u - 3, v), (u - 3, v - h + 3), (u, v - h),
                  (u + 3, v - h + 3), (u + 3, v), (u, v + 2)]
        pygame.draw.polygon(art, "#d07b35", points)
        pygame.draw.polygon(art, "#ffce48", [points[0], points[1], points[2], points[5]])
        pygame.draw.polygon(art, "#4c3342", points, 1)
        art.fill("#fff5ac", (u - 1, v - h + 2, 2, 2))


def _edge(art: pygame.Surface, kind: str, colors: tuple[str, ...], rng: Random,
          x: int, y: int, dx: int, dy: int, step: int) -> None:
    """Break up the shoulder of dirt tracks and give stone ledges a lit lip."""
    offset = 0
    for off in range(step):
        if kind in ("route", "mine_site") and rng.randrange(3) == 0:
            offset = rng.choice((-2, -1, 0, 1))
        u = x + (off if dy else step - 1 if dx > 0 else 0)
        v = y + (off if dx else step - 1 if dy > 0 else 0)
        if kind in ("route", "mine_site"):
            for d in range(-2, 3):
                color = colors[2] if d < offset else colors[1] if d == offset else "#456e5c"
                art.set_at((u + d * dx, v + d * dy), color)
            if rng.randrange(5) == 0:
                px, py = u + (offset + 1) * dx, v + (offset + 1) * dy
                art.fill("#2b5756", (px - 1, py, 3, 1))
                art.fill("#72915b", (px, py - 2, 1, 2))
                art.fill("#9aa361", (px + 1, py - 1, 1, 1))
        elif kind == "high_ground":
            art.set_at((u, v), colors[3] if dx + dy < 0 else colors[1])
            if dy > 0:
                art.fill(rng.choice(colors[:3]), (u, v + 1, 1, rng.randint(1, 4)))


@lru_cache(maxsize=6)
def _paint(rows: tuple[tuple[str, ...], ...], night: bool) -> pygame.Surface:
    """Join adjacent terrain cells, roughening exposed edges only."""
    if night:
        art = _paint(rows, False).copy()
        art.fill((125, 155, 210), special_flags=pygame.BLEND_RGB_MULT)
        art.fill((1, 4, 16), special_flags=pygame.BLEND_RGB_ADD)
        return art

    rng = Random(604)
    step = CELL // 2
    w, h = len(rows[0]) * step, len(rows) * step
    art = pygame.Surface((w, h))
    art.fill("#436f68")
    for _ in range(w * h // 95):
        x, y = rng.randrange(w), rng.randrange(h)
        width = rng.randrange(5, 28)
        color = rng.choice(("#48746a", "#3e6966", "#47726a", "#4e786d", "#406b66"))
        for j in range(rng.randrange(2, 8)):
            art.fill(color, (x - j * 2 + rng.randrange(4), y + j, width + rng.randrange(6), 1))
    for _ in range(w * h // 43):
        x, y = rng.randrange(w), rng.randrange(h)
        color = rng.choice(("#355d5b", "#638569", "#597f69", "#4c7665"))
        art.fill(color, (x, y, rng.randrange(1, 4), 1))
        if rng.randrange(4) == 0:
            art.fill(color, (x + 1, y - 1, 1, 2))
            art.fill("#345f58", (x, y + 1, 3, 1))
            if rng.randrange(11) == 0:
                art.fill("#edbb67", (x + 2, y - 1, 1, 1))

    # Draw shared shadows before filling the interior of each continuous patch.
    palette = {
        "route": ("#345654", "#906552", "#c79562", "#deb277"),
        "illegal": ("#30555a", "#274658", "#263d50", "#273e50"),
        "mine_site": ("#345855", "#564149", "#815b47", "#91694c"),
        "high_ground": ("#26384b", "#3c435f", "#697794", "#8796ae"),
    }
    for kind, colors in palette.items():
        cells = [(i * step, j * step) for j, row in enumerate(rows)
                 for i, tile in enumerate(row) if tile == kind]
        for depth, color in zip((2, 1, 0), colors):
            for x, y in cells:
                drop = 2 if kind == "high_ground" and depth > 0 else 0
                art.fill(color, (x - depth, y - depth, step + depth * 2, step + depth * 2 + drop))
        for x, y in cells:
            for _ in range(6):
                color = rng.choice((colors[3], colors[3], colors[1]))
                art.fill(color, (x + rng.randrange(step - 1), y + rng.randrange(step),
                                 rng.randrange(1, 3), 1))
            if kind == "route" and rng.randrange(4) == 0:
                px, py = x + rng.randint(2, 6), y + rng.randint(2, 6)
                art.fill("#96634f", (px - 1, py, 4, 1))
                art.fill("#ebc487", (px, py - 1, 2, 1))
            for dx, dy in ((-1, 0), (0, -1), (1, 0), (0, 1)):
                i, j = x // step + dx, y // step + dy
                if not (0 <= i < len(rows[0]) and 0 <= j < len(rows)) or rows[j][i] == kind:
                    continue
                _edge(art, kind, colors, rng, x, y, dx, dy, step)
            # Stamp one landmark per 3x3 site, keeping its silhouette intact.
            if kind not in ("high_ground", "mine_site"):
                continue
            i, j = x // step, y // step
            if i == 0 or j == 0 or i + 1 >= len(rows[0]) or j + 1 >= len(rows):
                continue
            if all(row[i - 1:i + 2] == (kind,) * 3 for row in rows[j - 1:j + 2]):
                cx, cy = x + step // 2, y + step // 2
                if kind == "mine_site":
                    _ore(art, cx, cy + 4)
                else:
                    for shift in (0, 5):
                        for dy, color in ((1, "#364564"), (0, "#cae5ef")):
                            py = cy + shift + dy
                            pygame.draw.lines(art, color, False,
                                              [(cx - 5, py), (cx, py - 3), (cx + 5, py)], 2)
    for j, row in enumerate(rows):
        for i, tile in enumerate(row):
            if tile == "illegal":
                _pine(art, i * step + rng.randint(2, 6), j * step + rng.randint(6, 9),
                      rng.randint(11, 17), rng)
    return pygame.transform.scale_by(art, 2)
