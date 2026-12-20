"""Render v2 promo frames: real screenshots, no brand, no arrow, timing from JSON."""
import json
import math
import os
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont

OUT = Path(r'E:\Users\Admin\OneDrive\Desktop\LiveINWall\promo')
W, H = 1920, 1080
FPS = 30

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
    'hero': font(84, True), 'title': font(54, True), 'h2': font(40, True),
    'h3': font(32, True), 'body': font(26), 'small': font(22), 'code': font(23),
}


def text(d, xy, s, f, fill=TEXT, anchor=None):
    d.text(xy, s, font=f, fill=fill, anchor=anchor)


def rounded(d, box, r, fill, outline=None, width=2):
    x0, y0, x1, y1 = box
    if x1 - x0 < 2 or y1 - y0 < 2:
        return
    d.rounded_rectangle(box, radius=max(1, min(r, int((x1-x0)/2), int((y1-y0)/2))),
                        fill=fill, outline=outline, width=width)


def ease(t):
    t = max(0.0, min(1.0, t))
    return t * t * (3 - 2 * t)


def clamp01(x):
    return max(0.0, min(1.0, x))


def alpha_for(local, fade=0.45):
    return ease(clamp01(local / fade))


# ---- video background: user-supplied still, animated with a slow Ken Burns move ----
BG_SOURCE = OUT / 'asset_video_bg.jpg'
BG_BASE = Image.open(BG_SOURCE).convert('RGB') if BG_SOURCE.exists() else None
CURRENT_T = 0.0   # set by main() before each frame


def _background(t):
    """Cover the frame with the still image, slowly zooming/panning (Ken Burns)."""
    if BG_BASE is None:
        img = Image.new('RGB', (W, H), BG)
    else:
        iw, ih = BG_BASE.size
        # full-cycle: zoom 1.00 -> 1.12 and drift the crop centre
        cycle = (math.sin(t * 0.16 - math.pi / 2) + 1) / 2  # 0..1 smooth
        zoom = 1.0 + 0.12 * cycle
        scale = max(W / iw, H / ih) * zoom
        sw, sh = int(iw * scale), int(ih * scale)
        src = BG_BASE.resize((sw, sh), Image.LANCZOS)
        max_dx, max_dy = sw - W, sh - H
        cx = max_dx * (0.5 + 0.32 * math.sin(t * 0.11))
        cy = max_dy * (0.5 + 0.28 * math.cos(t * 0.09))
        x0 = int(max(0, min(max_dx, cx)))
        y0 = int(max(0, min(max_dy, cy)))
        img = src.crop((x0, y0, x0 + W, y0 + H))
    # dark scrim so white text stays readable over the artwork
    scrim = Image.new('RGBA', (W, H), (9, 13, 20, 128))
    img = Image.alpha_composite(img.convert('RGBA'), scrim).convert('RGB')
    return img


def base_frame():
    img = _background(CURRENT_T)
    d = ImageDraw.Draw(img)
    d.rectangle([0, 0, W, 5], fill=ACCENT)
    return img, d


def paste_fit(img, path, box, radius=16):
    """Paste a screenshot fitted into box (no stretch), with rounded mask."""
    try:
        src = Image.open(path).convert('RGB')
    except Exception:
        return
    x0, y0, x1, y1 = box
    bw, bh = x1 - x0, y1 - y0
    if bw < 8 or bh < 8:
        return
    scale = min(bw / src.width, bh / src.height)
    sw, sh = int(src.width * scale), int(src.height * scale)
    if sw < 8 or sh < 8:
        return
    src = src.resize((sw, sh), Image.LANCZOS)
    mask = Image.new('L', (sw, sh), 0)
    md = ImageDraw.Draw(mask)
    md.rounded_rectangle([0, 0, sw-1, sh-1], radius=min(radius, sw//2, sh//2), fill=255)
    px = x0 + (bw - sw) // 2
    py = y0 + (bh - sh) // 2
    img.paste(src, (px, py), mask)
    d = ImageDraw.Draw(img)
    d.rounded_rectangle([px, py, px+sw, py+sh], radius=min(radius, sw//2, sh//2),
                        outline=BORDER, width=3)


def scene_intro(local, dur):
    img, d = base_frame()
    a = alpha_for(local)
    p = ease(clamp01(local / 0.9))
    off = int((1 - p) * 36)
    text(d, (W//2, 210-off), '把任意网页，变成桌面壁纸', F['hero'], WHITE, anchor='mm')
    text(d, (W//2, 312-off), 'Tauri + Rust 自研动态壁纸引擎', F['h2'], MUTED, anchor='mm')
    # real desktop screenshot
    paste_fit(img, OUT/'asset_wallpaper.png', (250, 400, 1670, 950), radius=18)
    if local > 1.2:
        text(d, (W//2, 1000), '动画在底层运行  ·  图标浮在上方  ·  互不干扰',
             F['body'], MUTED, anchor='mm')
    return img


def scene_effect(local, dur):
    """Real desktop screenshot, slow zoom-in for effect showcase."""
    img, d = base_frame()
    text(d, (W//2, 96), '实际效果 · 鼠标视差实时响应', F['title'], WHITE, anchor='mm')
    # gentle zoom using crop of real shot
    src = Image.open(OUT/'asset_wallpaper.png').convert('RGB')
    zoom = 1.0 + 0.06 * ease(clamp01(local / max(0.1, dur)))
    cw, ch = int(W/zoom), int(H/zoom)
    cx, cy = src.width//2, int(src.height*0.46)
    x0 = max(0, min(src.width-cw, cx-cw//2))
    y0 = max(0, min(src.height-ch, cy-ch//2))
    crop = src.crop((x0, y0, x0+cw, y0+ch)).resize((1920, 1080-180), Image.LANCZOS)
    mask = Image.new('L', crop.size, 0)
    ImageDraw.Draw(mask).rounded_rectangle([0,0,crop.width-1,crop.height-1], radius=18, fill=255)
    img.paste(crop, (0, 150), mask)
    d = ImageDraw.Draw(img)
    d.rounded_rectangle([0,150,1919,150+crop.height-1], radius=18, outline=BORDER, width=3)
    # caption pills on bottom
    labels = ['底层动画', '图标可点击', '随鼠标流动']
    bx = 470
    for i, lab in enumerate(labels):
        x = bx + i*340
        rounded(d, [x, 990, x+300, 1048], 29, CARD, BORDER, 2)
        text(d, (x+150, 1019), lab, F['small'], ACCENT, anchor='mm')
    return img


def screenshot_scene(local, dur, title, subtitle, asset):
    img, d = base_frame()
    text(d, (W//2, 92), title, F['title'], WHITE, anchor='mm')
    text(d, (W//2, 148), subtitle, F['body'], MUTED, anchor='mm')
    a = alpha_for(local, 0.5)
    box = (200, 196, 1720, 1000)
    bw = int((box[2]-box[0]) * (0.6 + 0.4*a))
    cx = W//2
    paste_fit(img, asset, (cx-bw//2, box[1], cx+bw//2, box[3]), radius=14)
    return img


def scene_library(local, dur):
    return screenshot_scene(local, dur, '壁纸库 · 搜索 / 平铺 / 预览',
                            '支持本地文件与网址，一键应用到桌面', OUT/'asset_panel_library.png')


def scene_settings(local, dur):
    return screenshot_scene(local, dur, '设置 · 按需调节',
                            '开机自启 · 加速方式 · 鼠标悬浮感知', OUT/'asset_panel_settings.png')


def scene_status(local, dur):
    return screenshot_scene(local, dur, '运行状态 · 一切尽在掌握',
                            '壁纸进程 · 守护线程 · 图层修复次数实时可见', OUT/'asset_panel_status.png')


def scene_principle(local, dur):
    """Layer diagram WITHOUT any arrow — highlight the WorkerW row with a pulsing outline."""
    img, d = base_frame()
    text(d, (W//2, 92), '工作原理 · 壁纸图层注入', F['title'], WHITE, anchor='mm')
    text(d, (W//2, 150), '把窗口挂进 Explorer 的壁纸层，与图标层和平共存', F['body'], MUTED, anchor='mm')
    layers = [
        ('普通应用窗口', '普通 Z 序', BORDER, MUTED),
        ('SHELLDLL_DefView  桌面图标层', 'SysListView32 · 可点击', (46,58,74), TEXT),
        ('WorkerW  壁纸层', '0x052C 消息拆出的层 · 窗口挂载位置', ACCENT, WHITE),
        ('Progman  Program Manager', '桌面根窗口', (40,50,64), MUTED),
    ]
    bx, bw, bh, gap = 260, 1400, 132, 24
    by0 = 220
    for i, (label, sub, color, tcol) in enumerate(layers):
        appear = ease(clamp01((local - 0.15 - i*0.4) / 0.55))
        if appear <= 0:
            continue
        y = by0 + i*(bh+gap)
        h = int(bh*appear)
        is_target = (i == 2)
        # pulsing highlight ring on target row, no arrow
        if is_target:
            pulse = 0.5 + 0.5*math.sin(local*3.2)
            ring = tuple(int(color[k] + (255-color[k])*0.25*pulse) for k in range(3))
            rounded(d, [bx-8, y-8, bx+bw+8, y+h+8], 20, PANEL, ring, 3)
        rounded(d, [bx, y, bx+bw, y+h], 14, CARD, color, 3 if is_target else 2)
        if appear > 0.65:
            rounded(d, [bx+24, y+34, bx+76, y+86], 10, color)
            text(d, (bx+50, y+60), str(i+1), F['h3'], WHITE, anchor='mm')
            text(d, (bx+104, y+38), label, F['h3'], tcol)
            text(d, (bx+104, y+84), sub, F['small'], MUTED)
    if local > 3.0:
        rounded(d, [W//2-330, 928, W//2+330, 992], 12, (24,52,40), GREEN, 2)
        text(d, (W//2, 960), 'SendMessage(Progman, 0x052C)', F['small'], (110,220,130), anchor='mm')
    return img


def scene_ending(local, dur):
    img, d = base_frame()
    a = alpha_for(local)
    p = ease(clamp01(local/0.9))
    off = int((1-p)*30)
    text(d, (W//2, 300-off), '想复刻一个？', F['hero'], WHITE, anchor='mm')
    text(d, (W//2, 430-off), '把需求交给 AI，配上一段创建提示词', F['h2'], MUTED, anchor='mm')
    text(d, (W//2, 520-off), '从零到桌面壁纸，只需要一句话。', F['h2'], ACCENT, anchor='mm')
    # decorative prompt card, no brand / no github
    bx, by, bw, bh = 360, 620, 1200, 330
    rounded(d, [bx, by, bx+bw, by+bh], 18, PANEL, BORDER, 3)
    for i, c in enumerate([(240,90,90),(230,190,90),(90,190,110)]):
        d.ellipse([bx+28+i*32, by+24, bx+48+i*32, by+44], fill=c)
    lines = [
        ('技术栈：Tauri 2 + Rust + 静态 HTML', MUTED),
        ('核心：向 Progman 发送 0x052C，SetParent 到 WorkerW', MUTED),
        ('避坑：排除桌面层窗口 / 禁用遮挡节流 / 清除代理', GREEN),
        ('功能：控制台 · 系统托盘 · 图层守护 · 鼠标感知', TEXT),
    ]
    for i, (line, color) in enumerate(lines):
        if local > 0.8 + i*0.5:
            text(d, (bx+40, by+90+i*56), line, F['code'], color)
    return img


SCENE_FN = {
    'intro': scene_intro, 'effect': scene_effect, 'library': scene_library,
    'settings': scene_settings, 'status': scene_status,
    'principle': scene_principle, 'ending': scene_ending,
}


def main():
    data = json.loads((OUT/'v2_timing.json').read_text(encoding='utf-8'))
    total = data['total']
    segs = data['segments']
    frame_dir = OUT/'v2_frames'
    frame_dir.mkdir(exist_ok=True)
    # scene window: from midpoint between previous end and this start, to midpoint of next gap
    windows = []
    for i, seg in enumerate(segs):
        s = max(0.0, seg['start'] - 0.35)
        if i+1 < len(segs):
            nxt = segs[i+1]
            e = (seg['end'] + nxt['start']) / 2
        else:
            e = total
        windows.append((s, e, seg['name']))

    global CURRENT_T
    nframes = int(total*FPS)
    for i in range(nframes):
        t = i/FPS
        CURRENT_T = t
        img, d = base_frame()
        chosen = None
        for s, e, name in windows:
            if s <= t < e:
                chosen = (name, t-s, e-s)
                break
        if chosen:
            name, local, dur = chosen
            img = SCENE_FN[name](local, max(0.1, dur))
        img.save(frame_dir/f'{i:05d}.png')
        if i % 300 == 0:
            print(f'rendered {i}/{nframes}')
    print('frames done', nframes)


if __name__ == '__main__':
    main()
