"""Compose audio + frames + subtitles into the final 30s MP4."""
import os
import re
import subprocess
from pathlib import Path

PROMO = Path(r'E:\Users\Admin\OneDrive\Desktop\LiveINWall\promo')
FF = r'C:\Users\Admin\AppData\Local\PIL Player\_up_\ffmpeg\ffmpeg.exe'
os.chdir(PROMO)

SEGMENTS = [
    ('intro', 0.3, 7.8),
    ('principle', 8.5, 8.3),
    ('features', 17.2, 6.6),
    ('prompt', 24.2, 5.6),
]


def duration(path):
    r = subprocess.run([FF, '-i', str(path)], capture_output=True, text=True)
    m = re.search(r'Duration:\s*(\d+):(\d+):(\d+\.\d+)', r.stderr)
    if not m:
        return 8.0
    return int(m.group(1)) * 3600 + int(m.group(2)) * 60 + float(m.group(3))


# audio filter
parts = []
for i, (name, start, target) in enumerate(SEGMENTS):
    d = duration(PROMO / f'voice_{name}.mp3')
    tempo = max(0.5, min(2.0, d / target))
    delay = int(start * 1000)
    parts.append(f'[{i}:a]atempo={tempo:.4f},adelay={delay}|{delay}[a{i}]')
    print(f'{name}: {d:.2f}s -> {target}s (tempo {tempo:.3f}, delay {delay}ms)')

mix = ''.join(f'[a{i}]' for i in range(len(SEGMENTS)))
parts.append(f'{mix}[4:a]amix=inputs=5:duration=longest:normalize=0[outa]')
filtr = ';'.join(parts)

inputs = []
for name, _, _ in SEGMENTS:
    inputs += ['-i', f'voice_{name}.mp3']
inputs += ['-f', 'lavfi', '-t', '30', '-i', 'anullsrc=r=44100:cl=stereo']

print('mixing audio...')
subprocess.run([FF, '-y', *inputs, '-filter_complex', filtr, '-map', '[outa]',
                '-t', '30', '-ac', '2', '-ar', '44100', 'voice_mixed.wav'],
               capture_output=True)

vf = ("subtitles=subtitles.srt:force_style='FontName=Microsoft YaHei,"
      "FontSize=20,PrimaryColour=&H00FFFFFF,OutlineColour=&H00000000,"
      "BorderStyle=1,Outline=2,Shadow=0,MarginV=16,Alignment=2'")

print('encoding video...')
r = subprocess.run([FF, '-y', '-framerate', '30', '-i', 'frames/%05d.png',
                    '-i', 'voice_mixed.wav', '-vf', vf,
                    '-c:v', 'libx264', '-preset', 'medium', '-crf', '20',
                    '-pix_fmt', 'yuv420p', '-c:a', 'aac', '-b:a', '192k',
                    '-t', '30', '-movflags', '+faststart', 'LiveINWall_30s.mp4'],
                   capture_output=True, text=True)
if r.returncode != 0:
    print('FFMPEG ERROR:')
    print(r.stderr[-3000:])
else:
    out = PROMO / 'LiveINWall_30s.mp4'
    print(f'OUTPUT: {out}')
    print(f'SIZE: {out.stat().st_size} bytes')
