"""Regenerate the small pixel-art surfaces used by the GUI (requires Pillow)."""

from pathlib import Path
from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parent
BUILDINGS = ROOT / "buildings"
ENEMIES = ROOT / "enemies"
TERRAIN = ROOT / "terrain"
for folder in (BUILDINGS, ENEMIES, TERRAIN):
    folder.mkdir(exist_ok=True)

INK = (7, 20, 31, 255)
STEEL = (68, 102, 116, 255)
LIGHT = (151, 185, 190, 255)
BLUE = (81, 153, 221, 255)
CYAN = (104, 221, 235, 255)
AMBER = (234, 171, 71, 255)


def canvas(size=48):
    im = Image.new("RGBA", (size, size))
    return im, ImageDraw.Draw(im)


def save(im, folder, name):
    im.save(folder / f"{name}.png")


def pedestal(d, accent=BLUE):
    """Draw the shared, compact tower mount without a status border."""
    d.ellipse((9, 36, 39, 46), fill=INK)
    d.ellipse((11, 34, 37, 43), fill=STEEL, outline=INK)
    d.arc((12, 34, 36, 42), 190, 340, fill=LIGHT)
    d.ellipse((18, 35, 30, 40), fill=accent, outline=INK)
    d.rectangle((21, 28, 27, 36), fill=STEEL, outline=INK)


def turret_head(kind):
    """Draw an up-facing head around the 24,24 pivot for runtime rotation."""
    im, d = canvas()
    accent = {"gun_tower": BLUE, "cannon_tower": AMBER,
              "slow_tower": (173, 128, 220, 255)}[kind]
    if kind == "gun_tower":
        d.rectangle((21, 5, 27, 25), fill=STEEL, outline=INK)
        d.rectangle((20, 4, 28, 8), fill=LIGHT, outline=INK)
        d.rectangle((22, 5, 26, 6), fill=INK)
        for y in (11, 15, 19):
            d.line((21, y, 27, y), fill=INK)
        d.rectangle((13, 23, 35, 33), fill=STEEL, outline=INK)
        d.rectangle((18, 25, 30, 29), fill=accent, outline=INK)
        d.rectangle((11, 26, 14, 32), fill=AMBER, outline=INK)
    elif kind == "cannon_tower":
        d.rectangle((19, 7, 29, 26), fill=STEEL, outline=INK)
        d.rectangle((17, 5, 31, 11), fill=LIGHT, outline=INK)
        d.rectangle((20, 6, 28, 8), fill=INK)
        d.polygon(((14, 24), (34, 24), (37, 30), (32, 35), (16, 35), (11, 30)),
                  fill=STEEL)
        d.line(((14, 24), (34, 24), (37, 30), (32, 35), (16, 35), (11, 30), (14, 24)),
               fill=INK, width=2)
        d.rectangle((18, 27, 30, 31), fill=accent, outline=INK)
    else:
        d.rectangle((22, 8, 26, 26), fill=LIGHT, outline=INK)
        d.ellipse((17, 5, 31, 17), fill=accent, outline=INK)
        d.ellipse((21, 9, 27, 15), fill=CYAN, outline=INK)
        d.ellipse((12, 22, 36, 36), fill=STEEL, outline=INK)
        d.ellipse((17, 25, 31, 33), fill=accent, outline=INK)
    save(im, BUILDINGS, f"{kind}-head")


for kind in ("gun_tower", "cannon_tower", "slow_tower"):
    base, d = canvas()
    pedestal(d, {"gun_tower": BLUE, "cannon_tower": AMBER,
                 "slow_tower": (173, 128, 220, 255)}[kind])
    save(base, BUILDINGS, f"{kind}-base")
    turret_head(kind)


im, d = canvas()
d.ellipse((5, 35, 43, 45), fill=INK)
d.rectangle((8, 17, 40, 40), fill=STEEL, outline=INK)
d.rectangle((12, 21, 36, 35), fill=(35, 77, 73, 255), outline=INK)
for x in (14, 20, 26, 32):
    d.line((x, 23, x, 33), fill=(89, 183, 128, 255), width=2)
d.rectangle((15, 10, 20, 19), fill=LIGHT, outline=INK)
d.rectangle((28, 7, 34, 19), fill=LIGHT, outline=INK)
d.line((10, 39, 38, 39), fill=(101, 215, 154, 255), width=2)
save(im, BUILDINGS, "power_plant")

im, d = canvas()
d.ellipse((9, 35, 39, 44), fill=INK)
d.ellipse((12, 33, 36, 41), fill=STEEL, outline=INK)
d.rectangle((21, 12, 27, 36), fill=STEEL, outline=INK)
d.ellipse((17, 7, 31, 19), fill=CYAN, outline=INK)
d.line((12, 15, 19, 19), fill=LIGHT, width=2)
d.line((36, 15, 29, 19), fill=LIGHT, width=2)
d.point((24, 11), fill=(231, 254, 255, 255))
save(im, BUILDINGS, "power_node")

# Four hollow energy halos with type-specific rim details and transparent centers.
for name, accent in (("basic", (232, 105, 91, 255)),
                     ("fast", AMBER),
                     ("armored", (165, 181, 211, 255)),
                     ("saboteur", (199, 113, 208, 255))):
    im, d = canvas(14)
    glow = (*accent[:3], 45)
    d.ellipse((0, 0, 13, 13), fill=glow)
    d.ellipse((2, 2, 11, 11), fill=accent, outline=INK, width=1)
    d.ellipse((4, 4, 9, 9), fill=(0, 0, 0, 0))
    if name == "basic":
        d.arc((3, 3, 10, 10), 200, 305, fill=(255, 200, 184, 255), width=1)
    elif name == "fast":
        d.line((0, 5, 2, 5), fill=accent, width=1)
        d.line((0, 8, 2, 8), fill=accent, width=1)
        d.arc((3, 3, 10, 10), 190, 320, fill=(255, 235, 162, 255), width=1)
    elif name == "armored":
        d.arc((1, 1, 12, 12), 35, 145, fill=(215, 228, 247, 255), width=2)
        d.arc((1, 1, 12, 12), 215, 325, fill=(107, 135, 169, 255), width=2)
        d.point((7, 2), fill=(233, 243, 255, 255))
    else:
        d.line((2, 1, 4, 3), fill=accent, width=1)
        d.line((11, 1, 9, 3), fill=accent, width=1)
        d.point((2, 7), fill=(0, 0, 0, 0))
        d.point((11, 7), fill=(0, 0, 0, 0))
        d.arc((3, 3, 10, 10), 210, 300, fill=(239, 194, 249, 255), width=1)
    save(im, ENEMIES, name)

# Seamless colors with sparse, coordinate-selected detail replace cell outlines.
terrain_colors = {
    "ground": ((42, 58, 68), (48, 66, 74)),
    "route": ((91, 80, 68), (107, 91, 72)),
    "mine_site": ((107, 88, 48), (133, 105, 52)),
    "high_ground": ((50, 76, 94), (65, 94, 111)),
    "illegal": ((28, 39, 53), (35, 46, 59)),
}
for kind, (base, detail) in terrain_colors.items():
    for variant in range(4):
        im = Image.new("RGB", (18, 18), base)
        d = ImageDraw.Draw(im)
        for i in range(5):
            x = (variant * 7 + i * 11 + len(kind)) % 18
            y = (variant * 13 + i * 5 + len(kind) * 2) % 18
            if kind == "route":
                d.line((x, y, min(17, x + 3), y), fill=detail)
            elif kind == "mine_site":
                d.rectangle((x, y, min(17, x + 1), min(17, y + 1)), fill=detail)
            else:
                d.point((x, y), fill=detail)
        im.save(TERRAIN / f"{kind}-{variant}.png")
