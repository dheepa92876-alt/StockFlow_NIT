#!/usr/bin/env python3
"""
Generate derived StockFlow logo assets from the master source image (stockflow_master_source.jpg).
Preserves transparency, color fidelity, and aspect ratio.

Derived assets generated:
  - static/img/logo/stockflow_logo_badge.png (1024x1024 circular badge, transparent outside)
  - static/img/logo/stockflow_badge_300.png (300x300 transparent)
  - static/img/logo/stockflow_badge_160.png (160x160 transparent)
  - static/img/logo/stockflow_mark.png (512x512 circular mark, transparent outside)
  - static/img/logo/favicon.ico (16, 32, 48 px sizes)
  - static/img/logo/favicon-32x32.png (32x32 transparent)
  - static/img/logo/favicon-16x16.png (16x16 transparent)
  - static/img/logo/apple-touch-icon.png (180x180, frosted stone #DBD7D5 bg with padding)
  - static/img/logo/pwa-192.png (192x192, frosted stone #DBD7D5 bg with padding)
  - static/img/logo/pwa-512.png (512x512, frosted stone #DBD7D5 bg with padding)
  - static/img/logo/pwa-maskable-512.png (512x512, central 60% safe zone on blue granite #273958 bg)
"""

import os
from pathlib import Path
from PIL import Image, ImageDraw

BASE_DIR = Path(__file__).resolve().parent.parent
STATIC_LOGO_DIR = BASE_DIR / 'static' / 'img' / 'logo'
STATIC_DIR = BASE_DIR / 'static'

# Colors
COLOR_VANILLA = (219, 215, 213, 255)      # #DBD7D5 (Frosted Stone)
COLOR_MATCHA_DARK = (39, 57, 88, 255)     # #273958 (Blue Granite)


def create_anti_aliased_circle_mask(size, padding=20):
    """Generate smooth anti-aliased circular alpha mask via 4x supersampling."""
    w, h = size
    scale = 4
    super_size = (w * scale, h * scale)
    super_mask = Image.new('L', super_size, 0)
    draw = ImageDraw.Draw(super_mask)
    draw.ellipse(
        (padding * scale, padding * scale, (w - padding) * scale, (h - padding) * scale),
        fill=255
    )
    return super_mask.resize((w, h), Image.Resampling.LANCZOS)


def make_assets():
    source_img_path = STATIC_LOGO_DIR / 'stockflow_master_source.jpg'
    if not source_img_path.exists():
        # Fallback to existing stockflow_logo_badge.png
        source_img_path = STATIC_LOGO_DIR / 'stockflow_logo_badge.png'

    print(f"Loading master source logo from {source_img_path}...")
    master = Image.open(source_img_path).convert('RGBA')

    # 1. stockflow_logo_badge.png: 1024x1024 circular badge
    badge_mask = create_anti_aliased_circle_mask((1024, 1024), padding=18)
    badge = Image.new('RGBA', (1024, 1024), (0, 0, 0, 0))
    badge.paste(master.resize((1024, 1024), Image.Resampling.LANCZOS), (0, 0), badge_mask)
    badge_path = STATIC_LOGO_DIR / 'stockflow_logo_badge.png'
    badge.save(badge_path, format='PNG', optimize=True)
    print(f"Saved: {badge_path} (1024x1024 circular badge)")

    # 2. stockflow_badge_300.png and stockflow_badge_160.png
    badge_300 = badge.resize((300, 300), Image.Resampling.LANCZOS)
    badge_300_path = STATIC_LOGO_DIR / 'stockflow_badge_300.png'
    badge_300.save(badge_300_path, format='PNG', optimize=True)
    print(f"Saved: {badge_300_path} (300x300)")

    badge_160 = badge.resize((160, 160), Image.Resampling.LANCZOS)
    badge_160_path = STATIC_LOGO_DIR / 'stockflow_badge_160.png'
    badge_160.save(badge_160_path, format='PNG', optimize=True)
    print(f"Saved: {badge_160_path} (160x160)")

    # 3. stockflow_mark.png: Center icon crop (gear + chart + shield)
    # Mark bounds in 1024 coordinate space: center is approx (520, 534), radius ~295
    cx, cy = 520, 534
    half = 295
    crop_box = (cx - half, cy - half, cx + half, cy + half)
    mark_crop = master.crop(crop_box)
    mark_mask = create_anti_aliased_circle_mask(mark_crop.size, padding=12)
    mark_circular = Image.new('RGBA', mark_crop.size, (0, 0, 0, 0))
    mark_circular.paste(mark_crop, (0, 0), mark_mask)

    mark_512 = mark_circular.resize((512, 512), Image.Resampling.LANCZOS)
    mark_path = STATIC_LOGO_DIR / 'stockflow_mark.png'
    mark_512.save(mark_path, format='PNG', optimize=True)
    print(f"Saved: {mark_path} (512x512 circular mark)")

    # 4. Favicons (16, 32, 48 px sizes)
    ico_path = STATIC_LOGO_DIR / 'favicon.ico'
    mark_512.save(ico_path, format='ICO', sizes=[(16, 16), (32, 32), (48, 48)])
    mark_512.save(STATIC_DIR / 'favicon.ico', format='ICO', sizes=[(16, 16), (32, 32), (48, 48)])
    print(f"Saved: {ico_path} and static/favicon.ico")

    fav_32 = mark_512.resize((32, 32), Image.Resampling.LANCZOS)
    fav_32.save(STATIC_LOGO_DIR / 'favicon-32x32.png', format='PNG', optimize=True)
    fav_16 = mark_512.resize((16, 16), Image.Resampling.LANCZOS)
    fav_16.save(STATIC_LOGO_DIR / 'favicon-16x16.png', format='PNG', optimize=True)
    print("Saved: favicon-32x32.png, favicon-16x16.png")

    # 5. apple-touch-icon.png (180x180)
    apple_canvas = Image.new('RGBA', (180, 180), COLOR_VANILLA)
    mark_apple = mark_512.resize((140, 140), Image.Resampling.LANCZOS)
    offset_apple = ((180 - 140) // 2, (180 - 140) // 2)
    apple_canvas.paste(mark_apple, offset_apple, mark_apple)
    apple_path = STATIC_LOGO_DIR / 'apple-touch-icon.png'
    apple_canvas.save(apple_path, format='PNG', optimize=True)
    apple_canvas.save(STATIC_DIR / 'apple-touch-icon.png', format='PNG', optimize=True)
    print(f"Saved: {apple_path} and static/apple-touch-icon.png")

    # 6. pwa-192.png (192x192)
    pwa_192_canvas = Image.new('RGBA', (192, 192), COLOR_VANILLA)
    mark_192 = mark_512.resize((150, 150), Image.Resampling.LANCZOS)
    offset_192 = ((192 - 150) // 2, (192 - 150) // 2)
    pwa_192_canvas.paste(mark_192, offset_192, mark_192)
    pwa_192_path = STATIC_LOGO_DIR / 'pwa-192.png'
    pwa_192_canvas.save(pwa_192_path, format='PNG', optimize=True)
    print(f"Saved: {pwa_192_path}")

    # 7. pwa-512.png (512x512)
    pwa_512_canvas = Image.new('RGBA', (512, 512), COLOR_VANILLA)
    mark_pwa512 = mark_512.resize((400, 400), Image.Resampling.LANCZOS)
    offset_512 = ((512 - 400) // 2, (512 - 400) // 2)
    pwa_512_canvas.paste(mark_pwa512, offset_512, mark_pwa512)
    pwa_512_path = STATIC_LOGO_DIR / 'pwa-512.png'
    pwa_512_canvas.save(pwa_512_path, format='PNG', optimize=True)
    print(f"Saved: {pwa_512_path}")

    # 8. pwa-maskable-512.png (512x512)
    maskable_canvas = Image.new('RGBA', (512, 512), COLOR_MATCHA_DARK)
    mark_maskable = mark_512.resize((306, 306), Image.Resampling.LANCZOS)
    offset_maskable = ((512 - 306) // 2, (512 - 306) // 2)
    maskable_canvas.paste(mark_maskable, offset_maskable, mark_maskable)
    maskable_path = STATIC_LOGO_DIR / 'pwa-maskable-512.png'
    maskable_canvas.save(maskable_path, format='PNG', optimize=True)
    print(f"Saved: {maskable_path}")

    print("\nAll brand logo assets regenerated successfully from the new logo!")


if __name__ == '__main__':
    make_assets()
