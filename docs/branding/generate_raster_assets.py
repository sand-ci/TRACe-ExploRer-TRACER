#!/usr/bin/env python3
"""Generate TRACER v2 raster branding derivatives from canonical SVG sources.

Requires:
    pip install cairosvg pillow

Run from the repository root:
    python docs/branding/generate_raster_assets.py
"""

from pathlib import Path
import cairosvg
from PIL import Image

ROOT = Path(__file__).resolve().parent

APP_SVG = ROOT / "tracer-v2-app-icon.svg"
SOCIAL_SVG = ROOT / "tracer-v2-social-preview.svg"
README_SVG = ROOT / "tracer-v2-readme-hero.svg"
PRESENTATION_SVG = ROOT / "tracer-v2-presentation-title.svg"

OUT = ROOT / "generated"
OUT.mkdir(exist_ok=True)

for size in (1024, 512, 256, 128, 64, 32):
    cairosvg.svg2png(
        url=str(APP_SVG),
        write_to=str(OUT / f"tracer-v2-app-icon-{size}.png"),
        output_width=size,
        output_height=size,
    )

cairosvg.svg2png(
    url=str(SOCIAL_SVG),
    write_to=str(OUT / "tracer-v2-social-preview.png"),
    output_width=1280,
    output_height=640,
)

cairosvg.svg2png(
    url=str(README_SVG),
    write_to=str(OUT / "tracer-v2-readme-hero.png"),
    output_width=1600,
    output_height=600,
)

cairosvg.svg2png(
    url=str(PRESENTATION_SVG),
    write_to=str(OUT / "tracer-v2-presentation-title.png"),
    output_width=1920,
    output_height=1080,
)

base = Image.open(OUT / "tracer-v2-app-icon-256.png").convert("RGBA")
base.save(
    OUT / "tracer-v2-favicon.ico",
    format="ICO",
    sizes=[(16, 16), (32, 32), (48, 48), (64, 64)],
)

print(f"Generated branding assets in {OUT}")
