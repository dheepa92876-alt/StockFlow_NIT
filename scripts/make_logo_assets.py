#!/usr/bin/env python3
"""
Generate derived StockFlow logo assets from the master source image (stockflow_master_source.jpg).
Preserves transparency, color fidelity, zero clipping, and aspect ratio.

Derived assets generated:
  - static/img/logo/stockflow_logo_badge.png (1024x1024 transparent badge)
  - static/img/logo/stockflow_badge_300.png (300x300 transparent)
  - static/img/logo/stockflow_badge_160.png (160x160 transparent)
  - static/img/logo/stockflow_mark.png (512x512 transparent mark with subtle white contour for dark navbars)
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
import numpy as np
from PIL import Image, ImageDraw, ImageFilter

BASE_DIR = Path(__file__).resolve().parent.parent
STATIC_LOGO_DIR = BASE_DIR / 'static' / 'img' / 'logo'
STATIC_DIR = BASE_DIR / 'static'

# Colors
COLOR_VANILLA = (219, 215, 213, 255)      # #DBD7D5 (Frosted Stone)
COLOR_MATCHA_DARK = (39, 57, 88, 255)     # #273958 (Blue Granite)


def make_assets():
    source_img_path = STATIC_LOGO_DIR / 'stockflow_master_source.jpg'
    if not source_img_path.exists():
        raise FileNotFoundError(f"Master source image not found at {source_img_path}")

    print(f"Loading master source logo from {source_img_path}...")
    master = Image.open(source_img_path).convert('RGBA')
    w, h = master.size

    # 1. stockflow_logo_badge.png: Full transparent badge with zero clipping
    # Remove outer background (241, 244, 249) using smooth floodfill & alpha
    badge_arr = np.array(master)
    bg = np.array([241, 244, 249, 255])
    diff_badge = np.max(np.abs(badge_arr.astype(int) - bg), axis=2)
    badge_content = (diff_badge > 14).astype(np.uint8) * 255
    pil_badge_content = Image.fromarray(badge_content, mode='L')
    dilated_badge = pil_badge_content.filter(ImageFilter.MaxFilter(3))
    smooth_badge_alpha = dilated_badge.filter(ImageFilter.GaussianBlur(0.8))

    badge = master.copy()
    badge.putalpha(smooth_badge_alpha)
    badge_path = STATIC_LOGO_DIR / 'stockflow_logo_badge.png'
    badge.save(badge_path, format='PNG', optimize=True)
    print(f"Saved: {badge_path} (1024x1024 transparent badge)")

    # 2. Scaled badges: 300x300 and 160x160
    badge_300 = badge.resize((300, 300), Image.Resampling.LANCZOS)
    badge_300_path = STATIC_LOGO_DIR / 'stockflow_badge_300.png'
    badge_300.save(badge_300_path, format='PNG', optimize=True)
    print(f"Saved: {badge_300_path} (300x300)")

    badge_160 = badge.resize((160, 160), Image.Resampling.LANCZOS)
    badge_160_path = STATIC_LOGO_DIR / 'stockflow_badge_160.png'
    badge_160.save(badge_160_path, format='PNG', optimize=True)
    print(f"Saved: {badge_160_path} (160x160)")

    # 3. stockflow_mark.png: Exact crop of gear + chart + sparkles + shield (zero clipping)
    # Mark content is x: 238..802, y: 256..811
    # Crop a 600x600 square centered at (520, 534)
    cx, cy = 520, 534
    size = 600
    half = size // 2
    crop_box = (cx - half, cy - half, cx + half, cy + half)  # (220, 234, 820, 834)
    mark_crop = master.crop(crop_box)

    arr = np.array(mark_crop)
    diff = np.max(np.abs(arr.astype(int) - bg), axis=2)
    content_mask = (diff > 14).astype(np.uint8) * 255
    pil_content = Image.fromarray(content_mask, mode='L')

    # Anti-aliased alpha
    dilated = pil_content.filter(ImageFilter.MaxFilter(3))
    smooth_alpha = dilated.filter(ImageFilter.GaussianBlur(0.8))
    mark_clean = mark_crop.copy()
    mark_clean.putalpha(smooth_alpha)

    # Add crisp white contour/halo so the dark gear teeth pop on dark navy headers
    halo_mask = pil_content.filter(ImageFilter.MaxFilter(7)).filter(ImageFilter.GaussianBlur(1.0))
    white_halo = Image.new('RGBA', mark_crop.size, (255, 255, 255, 255))
    final_mark = Image.new('RGBA', mark_crop.size, (0, 0, 0, 0))
    final_mark.paste(white_halo, (0, 0), halo_mask)
    final_mark.paste(mark_clean, (0, 0), mark_clean)

    mark_512 = final_mark.resize((512, 512), Image.Resampling.LANCZOS)
    mark_path = STATIC_LOGO_DIR / 'stockflow_mark.png'
    mark_512.save(mark_path, format='PNG', optimize=True)
    print(f"Saved: {mark_path} (512x512 unclipped mark with white contour)")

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

    print("\nAll brand logo assets regenerated successfully with zero clipping!")


if __name__ == '__main__':
    make_assets()
