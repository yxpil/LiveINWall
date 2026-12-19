"""Render a 30s 1080p explainer video for LiveINWall using Pillow frame drawing."""
import math
import os
from PIL import Image, ImageDraw, ImageFont

OUT = r'E:\Users\Admin\OneDrive\Desktop\LiveINWall\promo'
W, H = 1920, 1080
FPS = 30
TOTAL_FRAMES = 30 * FPS

# Palette - flat business style, no gradients
BG = (13, 17, 23)
PANEL = (22, 27, 35)
CARD = (28, 34, 44)
BORDER = (48, 58, 74)
TEXT = (233, 238, 245)
MUTED = (139, 152, 171)
ACCENT = (47, 129, 247)
GREEN = (63, 185, 80)
YELLOW = (210, 153, 34)
PURPLE = (163, 113, 247)
WHITE = (255, 255, 255)

FONT_REG = r'C:\Windows\Fonts\msyh.ttc'
FONT_BOLD = r'C:\Windows\Fonts\msyhbd.ttc'


def font(size, bold=False):
    return ImageFont.truetype(FONT_BOLD if bold else FONT_REG, size)


F = {
    'hero': font(96, True),
    'title': font(58, True),
    'h2': font(44, True),
    'h3': font(34, True),
    'body': font(28),
    'small': font(23),
    'code': font(24),
    'tag': font(25, True),
}


def text(draw, xy, s, f, fill=TEXT, anchor=None):
    draw.text(xy, s, font=f, fill=fill, anchor=anchor)


def rounded(draw, box, r, fill, outline=None, width=2):
    x0, y0, x1, y1 = box
    if x1 - x0 < 2 or y1 - y0 < 2:
        return
    draw.rounded_rectangle(box, radius=min(r, int((x1-x0)/2), int((y1-y0)/2)),
                           fill=fill, outline=outline, width=width)


def rect_safe(draw, box, fill, width=1):
    x0, y0, x1, y1 = box
    if x1 - x0 < 1 or y1 - y0 < 1:
        return
    draw.rectangle(box, fill=fill, width=width)


def ease(t):
    t = max(0.0, min(1.0, t))
    return t * t * (3 - 2 * t)


def clamp01(x):
    return max(0.0, min(1.0, x))


def fade_window(t, start, end, fade=0.25):
    """Return alpha based on a segment's local time with fade in/out."""
    if t < start or t > end:
        return 0.0
    a = clamp01((t - start) / fade)
    b = clamp01((end - t) / fade)
    return min(a, b)


def base_frame():
    img = Image.new('RGB', (W, H), BG)
    d = ImageDraw.Draw(img)
    # top accent bar
    d.rectangle([0, 0, W, 6], fill=ACCENT)
    return img, d


def draw_logo(d, x, y, scale=1.0):
    # Simple circular mark: rounded square with an inner wave glyph
    s = int(52 * scale)
    rounded(d, [x, y, x + s, y + s], int(s * 0.28), ACCENT)
    d.arc([x + s * 0.22, y + s * 0.26, x + s * 0.78, y + s * 0.74],
          start=200, end=340, fill=WHITE, width=max(2, int(4 * scale)))
    d.arc([x + s * 0.22, y + s * 0.46, x + s * 0.78, y + s * 0.94],
          start=200, end=340, fill=WHITE, width=max(2, int(4 * scale)))


def scene_intro(t, local):
    """0-7.5s: product intro."""
    img, d = base_frame()
    draw_logo(d, 96, 92, 1.2)
    text(d, (168, 96), 'LiveINWall', F['h3'], TEXT)

    # title reveal
    p = ease(clamp01(local / 0.8))
    off = int((1 - p) * 40)
    title = '把任意网页，变成桌面壁纸'
    text(d, (W // 2, 250 - off), title, F['hero'], WHITE, anchor='mm')

    sub = 'Tauri 2 + Rust 自研动态壁纸引擎  ·  控制台统一管理'
    text(d, (W // 2, 356 - off), sub, F['h2'], MUTED, anchor='mm')

    # feature tags
    tags = [('Tauri 2', ACCENT), ('Rust', GREEN), ('Web Wallpaper', PURPLE), ('Tray Control', YELLOW)]
    tw = [190, 150, 300, 270]
    total = sum(tw) + 20 * (len(tags) - 1)
    x = (W - total) // 2
    for (label, color), width in zip(tags, tw):
        a = ease(clamp01((local - 0.9) / 0.5))
        if a > 0:
            box = [int(x), 438, int(x + width * a), 500]
            rounded(d, box, 31, CARD, BORDER, 2)
            if a > 0.9:
                text(d, (x + width // 2, 469), label, F['tag'], color, anchor='mm')
        x += width + 20

    # mock desktop illustration
    p2 = ease(clamp01((local - 1.2) / 0.9))
    if p2 > 0:
        dw, dh = int(700 * p2), int(394 * p2)
        dx, dy = (W - dw) // 2, 560
        rounded(d, [dx, dy, dx + dw, dy + dh], 16, PANEL, BORDER, 3)
        # wallpaper area (flat blue bands)
        inner = 10
        rounded(d, [dx + inner, dy + inner, dx + dw - inner, dy + dh - inner], 10, (18, 42, 72))
        # wave bands
        for i, c in enumerate([(26, 74, 112), (32, 92, 132), (38, 110, 150)]):
            yy = dy + 120 + i * 62
            rect_safe(d, [dx + inner, yy, dx + dw - inner, yy + 46], fill=c)
        # icon column overlay
        for row in range(4):
            ix = dx + 36
            iy = dy + 48 + row * 84
            rounded(d, [ix, iy, ix + 44, iy + 44], 8, (30, 36, 46), BORDER, 1)
            d.ellipse([ix + 14, iy + 12, ix + 30, iy + 28], fill=(120, 190, 240))
        text(d, (dx + dw // 2, dy + dh + 34), '壁纸动画在下层运行，桌面图标浮在上层',
             F['small'], MUTED, anchor='mm')
    return img


def scene_principle(t, local):
    """7.5-17s: WorkerW layer injection."""
    img, d = base_frame()
    text(d, (W // 2, 100), '工作原理 · 壁纸图层注入', F['title'], WHITE, anchor='mm')
    text(d, (W // 2, 158), '把窗口挂进 Explorer 的壁纸层，与图标层和平共存', F['body'], MUTED, anchor='mm')

    layers = [
        ('普通应用窗口', '普通 Z 序', BORDER, MUTED),
        ('SHELLDLL_DefView  桌面图标层', 'SysListView32 · 可点击', (46, 58, 74), TEXT),
        ('WorkerW  壁纸层  ←  我们的窗口挂在这里', '0x052C 消息拆出的层', ACCENT, WHITE),
        ('Progman  Program Manager', '桌面根窗口', (40, 50, 64), MUTED),
    ]
    bx, bw, bh, gap = 300, 1320, 118, 22
    by0 = 232
    for i, (label, sub, color, tcol) in enumerate(layers):
        appear = ease(clamp01((local - 0.2 - i * 0.35) / 0.5))
        if appear <= 0:
            continue
        y = by0 + i * (bh + gap)
        h = int(bh * appear)
        rounded(d, [bx, y, bx + bw, y + h], 14, CARD, color, 3)
        if appear > 0.7:
            # layer index badge
            rounded(d, [bx + 22, y + 30, bx + 74, y + 82], 10, color)
            text(d, (bx + 48, y + 56), str(i + 1), F['h3'], WHITE, anchor='mm')
            text(d, (bx + 104, y + 36), label, F['h3'], tcol)
            text(d, (bx + 104, y + 78), sub, F['small'], MUTED)

    # arrow animation on the WorkerW layer
    if local > 2.4:
        prog = (local - 2.4) % 2.0 / 2.0
        ax = bx + bw - 120 - int(prog * 260)
        ay = by0 + 2 * (bh + gap) + 58
        d.polygon([(ax + 34, ay), (ax + 34, ay - 22), (ax + 74, ay)], fill=GREEN)
        d.line([ax, ay, ax + 36, ay], fill=GREEN, width=6)

    # message callout
    if local > 3.2:
        a = ease(clamp01((local - 3.2) / 0.5))
        cx, cy = W - 300, 960
        rounded(d, [cx - 250, cy - 40, cx + 250, cy + 40], 12, (24, 52, 40), GREEN, 2)
        text(d, (cx, cy), 'SendMessage(Progman, 0x052C)', F['small'], (110, 220, 130), anchor='mm')
    return img


def scene_features(t, local):
    """16.5-24s: feature grid."""
    img, d = base_frame()
    text(d, (W // 2, 110), '不只是壁纸，是一整套桌面体验', F['title'], WHITE, anchor='mm')

    features = [
        ('图层守护', 'WorkerW 被重建时自动重新挂载\n资源管理器重启无感恢复', ACCENT),
        ('全屏避让', '识别全屏应用自动隐藏\n退出后瞬间恢复', GREEN),
        ('鼠标感知', '全局光标轮询注入\n画面随指尖产生视差', PURPLE),
        ('简约控制台', '搜索 · 平铺 · 预览\n一键应用你的壁纸', YELLOW),
    ]
    cw, ch = 760, 330
    positions = [(180, 210), (980, 210), (180, 580), (980, 580)]
    for (title, desc, color), (x, y) in zip(features, positions):
        a = ease(clamp01((local - 0.15) / 0.5))
        if a <= 0:
            continue
        hh = int(ch * a)
        rounded(d, [x, y, x + cw, y + hh], 18, CARD, BORDER, 3)
        if a > 0.7:
            rounded(d, [x + 28, y + 30, x + 36, y + hh - 30], 4, color)
            text(d, (x + 62, y + 52), title, F['h2'], color)
            for j, line in enumerate(desc.split('\n')):
                text(d, (x + 64, y + 128 + j * 48), line, F['body'], TEXT)
    return img


def scene_prompt(t, local):
    """24-30s: creation prompt."""
    img, d = base_frame()
    text(d, (W // 2, 110), '想复刻一个？交给 AI 就行', F['title'], WHITE, anchor='mm')
    text(d, (W // 2, 170), '一段创建提示词，把踩过的坑全部写清楚', F['body'], MUTED, anchor='mm')

    bx, by, bw, bh = 260, 236, 1400, 720
    rounded(d, [bx, by, bx + bw, by + bh], 18, PANEL, BORDER, 3)
    # window dots
    for i, c in enumerate([(240, 90, 90), (230, 190, 90), (90, 190, 110)]):
        d.ellipse([bx + 30 + i * 34, by + 26, bx + 50 + i * 34, by + 46], fill=c)
    text(d, (bx + bw // 2, by + 36), '创建提示词.md', F['small'], MUTED, anchor='mm')

    lines = [
        ('# LiveINWall 创建提示词', YELLOW),
        ('', TEXT),
        ('技术栈：Tauri 2 + Rust + 静态 HTML', TEXT),
        ('核心：向 Progman 发送 0x052C', TEXT),
        ('      把窗口 SetParent 到 WorkerW', TEXT),
        ('避坑：排除桌面层窗口，否则点击黑屏', GREEN),
        ('避坑：禁用 WebView 遮挡节流', GREEN),
        ('      否则 requestAnimationFrame 暂停', GREEN),
        ('避坑：清除代理，否则 WebView2 卡死', GREEN),
        ('功能：控制台 / 托盘 / 守护 / 鼠标感知', TEXT),
        ('', TEXT),
        ('从零到桌面壁纸，只需要一句话。', ACCENT),
    ]
    # typewriter reveal
    visible = int(clamp01(local / 3.2) * len(lines))
    for i, (line, color) in enumerate(lines[:visible]):
        text(d, (bx + 40, by + 76 + i * 48), line, F['code'], color)

    if local > 4.4:
        a = ease(clamp01((local - 4.4) / 0.5))
        text(d, (W // 2, 1000), 'github.com/yxpil/LiveINWall', F['h3'], ACCENT, anchor='mm')
    return img


def main():
    os.makedirs(OUT, exist_ok=True)
    frame_dir = os.path.join(OUT, 'frames')
    os.makedirs(frame_dir, exist_ok=True)

    scenes = [
        (0.0, 7.5, scene_intro),
        (7.5, 17.0, scene_principle),
        (17.0, 24.0, scene_features),
        (24.0, 30.0, scene_prompt),
    ]
    for i in range(TOTAL_FRAMES):
        t = i / FPS
        img = None
        for start, end, fn in scenes:
            if start <= t < end:
                img = fn(t, t - start)
                break
        if img is None:
            img, _ = base_frame()
        img.save(os.path.join(frame_dir, f'{i:05d}.png'))
        if i % 150 == 0:
            print(f'rendered {i}/{TOTAL_FRAMES}')
    print('frames done')


if __name__ == '__main__':
    main()
