import asyncio
import edge_tts
from pathlib import Path

OUT = Path(r'E:\Users\Admin\OneDrive\Desktop\LiveINWall\promo')

# 精简文案，目标每段约 7 / 9 / 8 / 6 秒
SEGMENTS = [
    ("intro", "把网页变成桌面壁纸。LiveINWall，Tauri 加 Rust 自研壁纸引擎，一个控制台管理全部壁纸。"),
    ("principle", "向 Progman 发送 0x052C 消息，拆出 WorkerW 壁纸层，把窗口挂进去。动画在底层运行，图标浮在上面，互不干扰。"),
    ("features", "守护线程自动修复图层，全屏应用智能避让，鼠标视差让画面随指尖流动。搜索、预览、一键应用。"),
    ("prompt", "想复刻一个？把需求交给 AI，配上创建提示词，一句话就能从零开始。"),
]

VOICE = "zh-CN-YunxiNeural"
RATE = "+12%"

async def main():
    for name, text, in SEGMENTS:
        mp3 = OUT / f"voice_{name}.mp3"
        comm = edge_tts.Communicate(text, VOICE, rate=RATE)
        await comm.save(str(mp3))
        print(f"saved {mp3.name}: {mp3.stat().st_size} bytes")

asyncio.run(main())
