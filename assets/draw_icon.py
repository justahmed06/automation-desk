"""Regenerate the multi-resolution Windows and browser icon with Pillow."""
from pathlib import Path

from PIL import Image, ImageDraw


def draw_icon():
    image = Image.new("RGBA", (256, 256))
    draw = ImageDraw.Draw(image)
    draw.rounded_rectangle((8, 8, 248, 248), radius=54, fill="#1D4ED8")
    draw.rounded_rectangle((63, 49, 174, 201), radius=15, fill="#F8FAFC")
    draw.rounded_rectangle((82, 84, 155, 99), radius=7, fill="#1D4ED8")
    draw.rounded_rectangle((82, 113, 143, 128), radius=7, fill="#1D4ED8")
    draw.ellipse((128, 126, 217, 215), fill="#1D4ED8")
    draw.ellipse((138, 136, 207, 205), fill="#BFDBFE")
    points = [(153, 171), (166, 184), (191, 158)]
    draw.line(points, fill="#1E3A8A", width=11, joint="curve")
    for x, y in (points[0], points[-1]):
        draw.ellipse((x - 5, y - 5, x + 5, y + 5), fill="#1E3A8A")
    return image


if __name__ == "__main__":
    icon = draw_icon()
    icon.save(Path(__file__).with_name("automation-desk.ico"),
              sizes=[(n, n) for n in (16, 24, 32, 48, 64, 128, 256)])
    icon.save(Path(__file__).with_name("automation-desk.png"))
