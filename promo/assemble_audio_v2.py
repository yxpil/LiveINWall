"""Assemble v2 raw audio track from per-segment TTS, then generate SRT."""
import json
import subprocess
from pathlib import Path

OUT = Path(r'E:\Users\Admin\OneDrive\Desktop\LiveINWall\promo')
FF = r'C:\Users\Admin\AppData\Local\PIL Player\_up_\ffmpeg\ffmpeg.exe'

data = json.loads((OUT / 'v2_timing.json').read_text(encoding='utf-8'))
total = data['total']
segs = data['segments']

# build filter: each segment delayed to its start time, then mixed over silence
parts = []
inputs = []
for i, seg in enumerate(segs):
    inputs += ['-i', str(OUT / seg['file'])]
    delay = int(seg['start'] * 1000)
    parts.append(f'[{i}:a]adelay={delay}|{delay},volume=1.0[a{i}]')
inputs += ['-f', 'lavfi', '-t', f'{total:.2f}', '-i', 'anullsrc=r=44100:cl=stereo']
mix = ''.join(f'[a{i}]' for i in range(len(segs)))
parts.append(f'{mix}[{len(segs)}:a]amix=inputs={len(segs)+1}:duration=longest:normalize=0[outa]')
filtr = ';'.join(parts)

raw = OUT / 'v2_voice_raw.wav'
subprocess.run([FF, '-y', *inputs, '-filter_complex', filtr, '-map', '[outa]',
                '-t', f'{total:.2f}', '-ac', '2', '-ar', '44100', str(raw)],
               capture_output=True)
print(f'raw audio: {raw.name}')

# subtitles: one line per segment, wrapped by length
def wrap(text, maxlen=30):
    lines, cur = [], ''
    for ch in text:
        cur += ch
        if len(cur) >= maxlen and ch in '，。！？、；：':
            lines.append(cur)
            cur = ''
    if cur:
        lines.append(cur)
    return '\n'.join(lines)


def ts(t):
    h = int(t // 3600); m = int((t % 3600) // 60)
    s = int(t % 60); ms = int(round((t - int(t)) * 1000))
    if ms == 1000:
        s += 1; ms = 0
    return f'{h:02d}:{m:02d}:{s:02d},{ms:03d}'


srt = []
for i, seg in enumerate(segs, 1):
    srt += [str(i), f'{ts(seg["start"])} --> {ts(seg["end"])}', wrap(seg['text']), '']
(OUT / 'v2_subtitles.srt').write_text('\n'.join(srt), encoding='utf-8')
print('subtitles written')
