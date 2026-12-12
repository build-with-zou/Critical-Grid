"""Shared layout, color, and building-label constants for the GUI."""

WINDOW_SIZE = (1080, 840)
# Drawing and mouse hit detection share this board origin and cell size.
BOARD_LEFT, BOARD_TOP, CELL = 28, 100, 18
PANEL_LEFT = 708
FPS = 60

# Shared colors for the HUD, power grid, enemies, and charge status.
BACKGROUND = (11, 16, 36)
PANEL = (27, 37, 67)
TEXT = (232, 239, 244)
MUTED = (190, 209, 230)
CHARGED_COLOR = (83, 220, 155)
LIMITED_COLOR = (245, 186, 83)
UNCHARGED_COLOR = (243, 103, 101)
POWER_RANGE_COLOR = (94, 216, 172)
ATTACK_RANGE_COLOR = (111, 214, 228)
ENEMY_COLOR = (235, 105, 91)
ENEMY_COLORS = {
    "Basic": ENEMY_COLOR,
    "Fast": (245, 186, 83),
    "Armored": (162, 173, 203),
    "Saboteur": (197, 113, 206),
}

# Each entry contains the build kind, button label, board symbol, and symbol color.
BUILD_KINDS = (
    ("mine", "Mine", "M", (211, 173, 75)),
    ("power_plant", "Power Plant", "P", (93, 191, 127)),
    ("power_node", "Power Node", "N", (81, 173, 190)),
    ("gun_tower", "Gun Tower", "G", (112, 152, 227)),
    ("cannon_tower", "Cannon Tower", "A", (203, 127, 83)),
    ("slow_tower", "Slow Tower", "S", (167, 126, 213)),
)
SYMBOL_COLORS = {symbol: color for _, _, symbol, color in BUILD_KINDS}
# The core is not buildable but still needs its own board color.
SYMBOL_COLORS["C"] = (94, 216, 172)
