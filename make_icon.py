#!/usr/bin/env python3
"""
ActivityWatch AI 看板图标 V2 — 深色科技风
- 深蓝黑底，抽象柱状图（看板符号）
- 蓝到青渐变色条，简洁几何
- 扁平化、无渐变（纯色块）、无阴影
- 多尺寸 .ico（16/32/48/256）
"""
import struct
import io
from PIL import Image, ImageDraw


def render_icon(size: int) -> Image.Image:
    """深色科技风看板图标"""
    # 深色背景（深蓝黑）
    bg = (15, 23, 42)   # #0f172a slate-900
    accent1 = (59, 130, 246)   # #3b82f6 blue
    accent2 = (99, 102, 241)   # #6366f1 indigo
    accent3 = (6, 182, 212)    # #06b6d4 cyan

    img = Image.new("RGB", (size, size), bg)
    draw = ImageDraw.Draw(img)

    pad = max(4, size // 8)
    bar_w = max(2, size // 12)
    gap = max(2, size // 16)
    base_y = size - pad

    # 3 根柱状图条，高度递增，色条从左到右：蓝→靛→青
    bar_height_1 = size // 3
    bar_height_2 = size // 2
    bar_height_3 = size * 2 // 3

    bars = [
        (accent1, bar_height_1),
        (accent2, bar_height_2),
        (accent3, bar_height_3),
    ]

    total_width = 3 * bar_w + 2 * gap
    start_x = (size - total_width) // 2

    for i, (color, h) in enumerate(bars):
        x0 = start_x + i * (bar_w + gap)
        y0 = base_y - h
        x1 = x0 + bar_w
        y1 = base_y
        # 圆角柱体
        r = max(1, bar_w // 3)
        draw.rounded_rectangle([x0, y0, x1, y1], radius=r, fill=color)

    return img


def build_ico(images_and_sizes) -> bytes:
    """手动构造多尺寸 ICO"""
    entries = []
    for img, sz in images_and_sizes:
        png_buf = io.BytesIO()
        img.save(png_buf, format="PNG")
        entries.append({
            "size": sz,
            "width": sz if sz < 256 else 0,
            "height": sz if sz < 256 else 0,
            "data": png_buf.getvalue(),
        })

    header = struct.pack("<HHH", 0, 1, len(entries))
    offset = 6 + 16 * len(entries)
    dir_entries = b""
    image_data = b""
    for e in entries:
        dir_entries += struct.pack("<BBBBHHII",
            e["width"], e["height"], 0, 0, 1, 32,
            len(e["data"]), offset,
        )
        image_data += e["data"]
        offset += len(e["data"])

    return header + dir_entries + image_data


def main():
    sizes = [16, 32, 48, 256]
    images = [(render_icon(s), s) for s in sizes]
    print(f"  生成 {len(sizes)} 个尺寸")

    images[-1][0].save("icon-preview.png", "PNG")
    print(f"  ✓ icon-preview.png (256x256)")

    ico_bytes = build_ico(images)
    with open("dashboard.ico", "wb") as f:
        f.write(ico_bytes)
    print(f"  ✓ dashboard.ico ({len(ico_bytes)} bytes)")


if __name__ == "__main__":
    main()
