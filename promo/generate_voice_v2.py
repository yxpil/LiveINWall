"""Generate voice segments for the v2 promo video (no brand info)."""
import asyncio
import json
import re
import subprocess
from pathlib import Path

import edge_tts

OUT = Path(r'E:\Users\Admin\OneDrive\Desktop\LiveINWall\promo')
FF = r'C:\Users\Admin\AppData\Local\PIL Player\_up_\ffmpeg\ffmpeg.exe'

SEGMENTS = [
    ("intro",   "把任意网页，变成你的桌面壁纸。基于 Tauri 与 Rust 自研的动态壁纸引擎，一个控制台，管理你的全部壁纸。"),
    ("effect",  "先看实际效果。壁纸动画在底层流畅运行，桌面图标浮在上方，点击、双击都正常，互不干扰。"),
    ("library", "控制台里可以搜索、平铺、预览、一键应用，还能直接粘贴网页地址。"),
    ("settings","设置页提供开机自启、加速方式和鼠标悬浮感知开关，按需切换，即时生效。"),
    ("status",  "运行状态页实时显示壁纸进程、守护线程、图层修复次数，一切尽在掌握。"),
    ("principle","原理是向 Progman 发送 0x052C 消息，拆出 WorkerW 壁纸层，把窗口挂进去。守护线程盯住图层，资源管理器重启也能自动修复。全屏应用自动避让，鼠标视差让画面随指尖流动。"),
    ("ending",  "想复刻一个？把需求交给 AI，配上一段创建提示词，从零到桌面壁纸，只需要一句话。"),
]

VOICE = "zh-CN-YunxiNeural"
RATE = "+8%"


def duration(path):
    r = subprocess.run([FF, '-i', str(path)], capture_output=True, text=True)
    m = re.search(r'Duration:\s*(\d+):(\d+):(\d+\.\d+)', r.stderr)
    if not m:
        return 8.0
    return int(m.group(1)) * 3600 + int(m.group(2)) * 60 + float(m.group(3))


async def main():
    timing = []
    cursor = 0.0
    GAP = 0.55  # seconds between segments
    for name, text in SEGMENTS:
        mp3 = OUT / f'v2_voice_{name}.mp3'
        await edge_tts.Communicate(text, VOICE, rate=RATE).save(str(mp3))
        d = duration(mp3)
        # small lead-in of 0.35s before speech, gap after
        start = cursor + 0.35
        timing.append({"name": name, "text": text, "start": round(start, 2),
                       "duration": round(d, 2), "end": round(start + d, 2),
                       "file": mp3.name})
        cursor = start + d + GAP
        print(f'{name}: {d:.2f}s @ {start:.2f}s')
    total = cursor + 0.6
    (OUT / 'v2_timing.json').write_text(
        json.dumps({"total": round(total, 2), "segments": timing},
                   ensure_ascii=False, indent=2), encoding='utf-8')
    print(f'TOTAL: {total:.2f}s')


asyncio.run(main())
