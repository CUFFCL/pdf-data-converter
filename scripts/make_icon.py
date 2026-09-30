"""Regenerate the application icon (PNG + multi-size ICO) with Pillow.

Usage: python scripts/make_icon.py
"""

from pathlib import Path

from PIL import Image, ImageDraw

OUT = Path(__file__).resolve().parents[1] / "src" / "pdf_data_converter" / "resources"
SIZE = 512


def draw_icon() -> Image.Image:
    image = Image.new("RGBA", (SIZE, SIZE), (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)
    draw.rounded_rectangle((16, 16, SIZE - 16, SIZE - 16), radius=110, fill="#2563eb")
    # document sheet
    draw.rounded_rectangle((128, 88, 384, 424), radius=28, fill="#ffffff")
    # spreadsheet grid on the sheet
    left, top, right, bottom = 164, 170, 348, 380
    draw.rectangle((left, top, right, top + 40), fill="#bfdbfe")
    for y in range(top, bottom + 1, 42):
        draw.line((left, y, right, y), fill="#2563eb", width=8)
    for x in (left, left + 61, left + 122, right):
        draw.line((x, top, x, bottom), fill="#2563eb", width=8)
    draw.rectangle((164, 120, 290, 138), fill="#93c5fd")
    return image


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    icon = draw_icon()
    icon.resize((256, 256), Image.LANCZOS).save(OUT / "app.png")
    icon.save(
        OUT / "app.ico",
        sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)],
    )
    print(f"Icons written to {OUT}")


if __name__ == "__main__":
    main()
