"""Generates assets/icon.ico and assets/icon.png (needs Pillow). Run: python tools/make_icon.py"""
from pathlib import Path

from PIL import Image, ImageDraw

S = 1024
OUT = Path(__file__).resolve().parent.parent / "assets"


def draw() -> Image.Image:
    img = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.rounded_rectangle((0, 0, S - 1, S - 1), radius=230, fill=(9, 9, 11, 255))
    # shield
    cx = S // 2
    shield = [(cx, 170), (790, 270), (790, 520), (cx, 860), (234, 520), (234, 270)]
    d.polygon(shield, fill=(250, 250, 250, 255))
    # inner cut-out
    inner = [(cx, 270), (690, 340), (690, 510), (cx, 740), (334, 510), (334, 340)]
    d.polygon(inner, fill=(9, 9, 11, 255))
    # eraser slash across the shield
    d.line((330, 700, 700, 330), fill=(250, 250, 250, 255), width=78)
    return img


if __name__ == "__main__":
    OUT.mkdir(exist_ok=True)
    big = draw()
    big.resize((256, 256), Image.LANCZOS).save(OUT / "icon.png")
    big.save(OUT / "icon.ico", sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])
    print("wrote", OUT / "icon.ico")
