#!/usr/bin/env python3
"""
Generate derived StockFlow logo assets from the master 1024x1024 badge PNG.
Preserves transparency, color fidelity, and aspect ratio.

Derived assets generated:
  - static/img/logo/stockflow_mark.png (512x512 transparent)
  - static/img/logo/favicon.ico (16, 32, 48 px sizes)
  - static/img/logo/favicon-32x32.png (32x32 transparent)
  - static/img/logo/favicon-16x16.png (16x16 transparent)
  - static/img/logo/apple-touch-icon.png (180x180, vanilla #F8EFDA bg with padding)
  - static/img/logo/pwa-192.png (192x192, vanilla #F8EFDA bg with padding)
  - static/img/logo/pwa-512.png (512x512, vanilla #F8EFDA bg with padding)
  - static/img/logo/pwa-maskable-512.png (512x512, central 60% safe zone on matcha-dark #5C6638 bg)
  - static/img/logo/stockflow_badge_300.png (300x300 transparent)
  - static/img/logo/stockflow_badge_160.png (160x160 transparent)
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


def make_assets():
    master_badge_path = STATIC_LOGO_DIR / 'stockflow_logo_badge.png'
    if not master_badge_path.exists():
        raise FileNotFoundError(f"Master badge not found at {master_badge_path}")

    print(f"Loading master badge from {master_badge_path}...")
    badge = Image.open(master_badge_path).convert('RGBA')

    # 1. stockflow_mark.png: Crop box (300, 125, 760, 585) -> save at 512x512
    crop_box = (300, 125, 760, 585)
    print(f"Cropping shield mark with box {crop_box}...")
    mark_cropped = badge.crop(crop_box)

    # Convert the paper background (#FFFDF6) outside the shield to transparent
    # so the mark can cleanly sit on any background (vanilla, paper, matcha-dark)
    # as specified in "Keep transparency" and "crop only the shield mark"
    arr = mark_cropped.copy()
    # Floodfill transparent from the 4 corners to remove background without affecting inner light elements
    ImageDraw.floodfill(arr, (0, 0), (0, 0, 0, 0), thresh=20)
    ImageDraw.floodfill(arr, (mark_cropped.width - 1, 0), (0, 0, 0, 0), thresh=20)
    ImageDraw.floodfill(arr, (0, mark_cropped.height - 1), (0, 0, 0, 0), thresh=20)
    ImageDraw.floodfill(arr, (mark_cropped.width - 1, mark_cropped.height - 1), (0, 0, 0, 0), thresh=20)

    mark_512 = arr.resize((512, 512), Image.Resampling.LANCZOS)
    mark_path = STATIC_LOGO_DIR / 'stockflow_mark.png'
    mark_512.save(mark_path, format='PNG', optimize=True)
    print(f"Saved: {mark_path} ({mark_512.size})")

    # 2. favicon.ico with 16, 32 and 48 px sizes
    ico_path = STATIC_LOGO_DIR / 'favicon.ico'
    # Generate multi-size ICO from mark
    mark_512.save(ico_path, format='ICO', sizes=[(16, 16), (32, 32), (48, 48)])
    print(f"Saved: {ico_path} (sizes 16, 32, 48)")

    # Also save standard root static/favicon.ico
    mark_512.save(STATIC_DIR / 'favicon.ico', format='ICO', sizes=[(16, 16), (32, 32), (48, 48)])

    # Standalone 32x32 and 16x16 PNG favicons
    fav_32 = mark_512.resize((32, 32), Image.Resampling.LANCZOS)
    fav_32.save(STATIC_LOGO_DIR / 'favicon-32x32.png', format='PNG', optimize=True)
    fav_16 = mark_512.resize((16, 16), Image.Resampling.LANCZOS)
    fav_16.save(STATIC_LOGO_DIR / 'favicon-16x16.png', format='PNG', optimize=True)
    print("Saved: favicon-32x32.png, favicon-16x16.png")

    # 3. apple-touch-icon.png: 180x180, mark centred on vanilla (#F8EFDA) with padding
    apple_canvas = Image.new('RGBA', (180, 180), COLOR_VANILLA)
    # Mark sized to ~140x140 (padding ~20px each side)
    mark_apple = mark_512.resize((140, 140), Image.Resampling.LANCZOS)
    offset_apple = ((180 - 140) // 2, (180 - 140) // 2)
    apple_canvas.paste(mark_apple, offset_apple, mark_apple)
    apple_path = STATIC_LOGO_DIR / 'apple-touch-icon.png'
    apple_canvas.save(apple_path, format='PNG', optimize=True)
    # Also save to root static for standard browser resolution
    apple_canvas.save(STATIC_DIR / 'apple-touch-icon.png', format='PNG', optimize=True)
    print(f"Saved: {apple_path} ({apple_canvas.size})")

    # 4. pwa-192.png: 192x192 on vanilla (#F8EFDA) background with padding
    pwa_192_canvas = Image.new('RGBA', (192, 192), COLOR_VANILLA)
    mark_192 = mark_512.resize((150, 150), Image.Resampling.LANCZOS)
    offset_192 = ((192 - 150) // 2, (192 - 150) // 2)
    pwa_192_canvas.paste(mark_192, offset_192, mark_192)
    pwa_192_path = STATIC_LOGO_DIR / 'pwa-192.png'
    pwa_192_canvas.save(pwa_192_path, format='PNG', optimize=True)
    print(f"Saved: {pwa_192_path} ({pwa_192_canvas.size})")

    # 5. pwa-512.png: 512x512 on vanilla (#F8EFDA) background with padding
    pwa_512_canvas = Image.new('RGBA', (512, 512), COLOR_VANILLA)
    mark_pwa512 = mark_512.resize((400, 400), Image.Resampling.LANCZOS)
    offset_512 = ((512 - 400) // 2, (512 - 400) // 2)
    pwa_512_canvas.paste(mark_pwa512, offset_512, mark_pwa512)
    pwa_512_path = STATIC_LOGO_DIR / 'pwa-512.png'
    pwa_512_canvas.save(pwa_512_path, format='PNG', optimize=True)
    print(f"Saved: {pwa_512_path} ({pwa_512_canvas.size})")

    # 6. pwa-maskable-512.png: 512x512, mark inside central 60% safe zone on matcha-dark #5C6638 background
    # 60% safe zone = 512 * 0.60 = 307.2 -> 306x306
    maskable_canvas = Image.new('RGBA', (512, 512), COLOR_MATCHA_DARK)
    mark_maskable = mark_512.resize((306, 306), Image.Resampling.LANCZOS)
    offset_maskable = ((512 - 306) // 2, (512 - 306) // 2)
    maskable_canvas.paste(mark_maskable, offset_maskable, mark_maskable)
    maskable_path = STATIC_LOGO_DIR / 'pwa-maskable-512.png'
    maskable_canvas.save(maskable_path, format='PNG', optimize=True)
    print(f"Saved: {maskable_path} ({maskable_canvas.size}, central safe zone 306px on #5C6638)")

    # 7. stockflow_badge_300.png and stockflow_badge_160.png
    badge_300 = badge.resize((300, 300), Image.Resampling.LANCZOS)
    badge_300_path = STATIC_LOGO_DIR / 'stockflow_badge_300.png'
    badge_300.save(badge_300_path, format='PNG', optimize=True)
    print(f"Saved: {badge_300_path} ({badge_300.size})")

    badge_160 = badge.resize((160, 160), Image.Resampling.LANCZOS)
    badge_160_path = STATIC_LOGO_DIR / 'stockflow_badge_160.png'
    badge_160.save(badge_160_path, format='PNG', optimize=True)
    print(f"Saved: {badge_160_path} ({badge_160.size})")

    print("\nAll logo assets created successfully!")


if __name__ == '__main__':
    make_assets()
