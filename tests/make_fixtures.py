#!/usr/bin/env python3
"""Create the small test fixtures used by the InvoOrbit E2E tests."""
import pathlib
from PIL import Image, ImageDraw, ImageFont

HERE = pathlib.Path(__file__).resolve().parent
FIX = HERE / "fixtures"
FIX.mkdir(parents=True, exist_ok=True)

# 320x120 PNG logo: rounded blue square + "ACME" text
img = Image.new("RGBA", (320, 120), (0, 0, 0, 0))
d = ImageDraw.Draw(img)
d.rounded_rectangle((4, 10, 100, 106), radius=18, fill=(37, 99, 235, 255))
d.ellipse((30, 36, 74, 80), fill=(255, 255, 255, 255))
try:
    f = ImageFont.truetype("/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf", 46)
except Exception:
    f = ImageFont.load_default()
d.text((116, 32), "ACME", font=f, fill=(15, 23, 42, 255))
img.save(FIX / "logo-sample.png", "PNG")

# A small JPEG logo for embedJpg coverage
img2 = img.convert("RGB").resize((220, 82))
img2.save(FIX / "logo-sample.jpg", "JPEG", quality=90)
print("wrote", FIX / "logo-sample.png", FIX / "logo-sample.jpg")
