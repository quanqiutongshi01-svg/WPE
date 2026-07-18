"""生成 WPE 应用图标 v2（macOS 26/27 风格：squircle + 渐变玻璃 + 几何 W 字标）.

设计：靛蓝→紫罗兰对角渐变底板，左上柔光、底部暗角；居中几何白 W（圆角笔画、
柔影、纵向微渐变）；字标下方三色圆点 W·P·E（蓝/橙/绿）；顶部玻璃高光带 + 内沿光。

用法: uv run --with pillow python assets/make_icon.py
产出: assets/icon/WPE-1024.png
"""

from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter

SIZE = 1024
PLATE = 832
RADIUS = 187
OUT = Path(__file__).parent / "icon"

DOT_BLUE = (96, 165, 250)
DOT_ORANGE = (251, 146, 60)
DOT_GREEN = (74, 222, 128)


def _plate_mask() -> Image.Image:
    m = Image.new("L", (SIZE, SIZE), 0)
    o = (SIZE - PLATE) // 2
    ImageDraw.Draw(m).rounded_rectangle((o, o, o + PLATE, o + PLATE), RADIUS, fill=255)
    return m


def _gradient_plate() -> Image.Image:
    """对角渐变 + 左上柔光 + 底部暗角."""
    top, bottom = (43, 60, 235), (124, 74, 245)  # 靛蓝 → 紫罗兰
    # 用小图插值再放大，避免逐像素循环慢
    small = Image.new("RGB", (64, 64))
    px = small.load()
    for y in range(64):
        for x in range(64):
            t = (x + y) / 126
            px[x, y] = tuple(int(top[i] + (bottom[i] - top[i]) * t) for i in range(3))
    g = small.resize((SIZE, SIZE), Image.BICUBIC).convert("RGBA")
    # 左上柔光
    glow = Image.new("RGBA", (SIZE, SIZE), (0, 0, 0, 0))
    ImageDraw.Draw(glow).ellipse((-260, -300, 700, 520), fill=(255, 255, 255, 58))
    g.alpha_composite(glow.filter(ImageFilter.GaussianBlur(120)))
    # 底部暗角
    vig = Image.new("RGBA", (SIZE, SIZE), (0, 0, 0, 0))
    ImageDraw.Draw(vig).ellipse((-200, 660, 1224, 1520), fill=(20, 16, 70, 88))
    g.alpha_composite(vig.filter(ImageFilter.GaussianBlur(130)))
    return g


def _w_layer(color=(255, 255, 255, 255), stroke=92) -> Image.Image:
    """几何 W：圆角笔画（joint=curve）+ 两端圆帽."""
    layer = Image.new("RGBA", (SIZE, SIZE), (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    cx, cy = SIZE // 2, 464
    w2, h2 = 258, 162
    pts = [
        (cx - w2, cy - h2),
        (cx - w2 * 0.52, cy + h2),
        (cx, cy - h2 * 0.40),
        (cx + w2 * 0.52, cy + h2),
        (cx + w2, cy - h2),
    ]
    d.line(pts, fill=color, width=stroke, joint="curve")
    r = stroke // 2 - 1
    for p in (pts[0], pts[-1]):
        d.ellipse((p[0] - r, p[1] - r, p[0] + r, p[1] + r), fill=color)
    return layer


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    img = Image.new("RGBA", (SIZE, SIZE), (0, 0, 0, 0))
    o = (SIZE - PLATE) // 2

    # 底板投影（很轻，系统还会加一层）
    sh = Image.new("RGBA", (SIZE, SIZE), (0, 0, 0, 0))
    ImageDraw.Draw(sh).rounded_rectangle((o, o + 16, o + PLATE, o + PLATE + 16), RADIUS, fill=(18, 20, 80, 90))
    img.alpha_composite(sh.filter(ImageFilter.GaussianBlur(26)))

    # 渐变底板（squircle 裁形）
    plate = _gradient_plate()
    plate.putalpha(_plate_mask())
    img.alpha_composite(plate)

    # W 柔影
    shadow = _w_layer(color=(10, 12, 60, 115))
    img.alpha_composite(shadow.filter(ImageFilter.GaussianBlur(16)), (0, 20))

    # W 本体：白色，纵向微渐变（底部带一点淡蓝紫，显玻璃质感）
    w_mask = _w_layer().split()[3]
    grad = Image.new("L", (1, SIZE), 255)
    for y in range(SIZE):
        t = max(0.0, min(1.0, (y - 290) / 380))
        grad.putpixel((0, y), int(255 - t * 22))
    grad_full = grad.resize((SIZE, SIZE))
    w_tinted = Image.merge("RGBA", [
        grad_full,
        grad_full.point(lambda v: min(255, v + 4)),
        Image.new("L", (SIZE, SIZE), 255),
        w_mask,
    ])
    img.alpha_composite(w_tinted)

    # 三色圆点 W·P·E（蓝/橙/绿），各带同色柔光
    dot_r, gap, dy = 30, 112, 726
    for i, c in enumerate((DOT_BLUE, DOT_ORANGE, DOT_GREEN)):
        x = SIZE // 2 + (i - 1) * gap
        halo = Image.new("RGBA", (SIZE, SIZE), (0, 0, 0, 0))
        ImageDraw.Draw(halo).ellipse((x - dot_r * 2, dy - dot_r * 2, x + dot_r * 2, dy + dot_r * 2),
                                     fill=(*c, 95))
        img.alpha_composite(halo.filter(ImageFilter.GaussianBlur(18)))
        ImageDraw.Draw(img).ellipse((x - dot_r, dy - dot_r, x + dot_r, dy + dot_r), fill=(*c, 255))

    # 顶部玻璃高光：柔和的纵向渐隐白带（避免弧形切片的生硬痕迹）
    gloss = Image.new("RGBA", (SIZE, SIZE), (0, 0, 0, 0))
    gd = ImageDraw.Draw(gloss)
    band_h = int(PLATE * 0.30)
    for y in range(band_h):
        a = int(30 * (1 - y / band_h) ** 1.6)
        gd.line([(o, o + y), (o + PLATE, o + y)], fill=(255, 255, 255, a))
    gloss_alpha = Image.composite(gloss.split()[3], Image.new("L", (SIZE, SIZE), 0), _plate_mask())
    gloss.putalpha(gloss_alpha)
    img.alpha_composite(gloss)

    # 内沿光
    rim = Image.new("RGBA", (SIZE, SIZE), (0, 0, 0, 0))
    ImageDraw.Draw(rim).rounded_rectangle((o + 2, o + 2, o + PLATE - 2, o + PLATE - 2), RADIUS - 2,
                                          outline=(255, 255, 255, 68), width=4)
    img.alpha_composite(rim.filter(ImageFilter.GaussianBlur(2)))

    out = OUT / "WPE-1024.png"
    img.save(out)
    print(f"已生成 {out}")


if __name__ == "__main__":
    main()
