"""Pitch-preserving background track from the user's piano recording.

Unlike prepare_bg.py (variable-rate resample -> changed pitch), this version:
  1. trims silence
  2. detects note onsets and quantizes them by TIME-STRETCHING each inter-onset
     slice with ffmpeg rubberband (preserves pitch)
  3. loops seamlessly to video length
  4. light reverb + low-pass + fades, low gain under narration
"""
import json
import subprocess
import tempfile
from pathlib import Path

import numpy as np
import librosa
import soundfile as sf

SRC = Path(r'E:\Users\Admin\OneDrive\Desktop\Untitled.wav')
OUT = Path(r'E:\Users\Admin\OneDrive\Desktop\LiveINWall\promo')
FF = r'C:\Users\Admin\AppData\Local\PIL Player\_up_\ffmpeg\ffmpeg.exe'
TIMING = json.loads((OUT / 'v2_timing.json').read_text(encoding='utf-8'))
TOTAL = TIMING['total']
SR = 48000

y, sr = sf.read(SRC)
mono = y.mean(1) if y.ndim > 1 else y

# ---- 1. trim silence ----
env = np.abs(mono)
w = int(sr * 0.02)
fr = env[:len(env)//w*w].reshape(-1, w).max(1)
nz = np.where(fr > fr.max()*0.02)[0]
clip = mono[nz[0]*w:nz[-1]*w]
clip = np.pad(clip, (int(0.02*sr), int(0.15*sr)))
print(f'trim: {len(clip)/sr:.2f}s')

# ---- 2. detect onsets, quantize by per-slice time stretch (pitch preserved) ----
ons = librosa.onset.onset_detect(y=clip, sr=sr, units='time', backtrack=False, delta=0.12)
tempo, _ = librosa.beat.beat_track(y=clip, sr=sr)
bpm = float(np.atleast_1d(tempo)[0])
while bpm < 90: bpm *= 2
while bpm > 180: bpm /= 2
grid = 60.0/bpm/4
origin = ons[0]
targets = np.array([origin + round((t-origin)/grid)*grid for t in ons])
# ensure strictly increasing targets
for i in range(1, len(targets)):
    if targets[i] <= targets[i-1]+1e-4:
        targets[i] = targets[i-1]+1e-4
edges = np.concatenate(([0.0], ons, [len(clip)/sr]))
edited_edges = np.concatenate(([0.0], targets, [targets[-1] + (edges[-1]-edges[-2])]))

tmpdir = Path(tempfile.mkdtemp(prefix='bgq_', dir=str(OUT)))
pieces = []
for i in range(len(edges)-1):
    a, b = edges[i], edges[i+1]
    ta, tb = edited_edges[i], edited_edges[i+1]
    seg = clip[int(a*sr):int(b*sr)]
    if len(seg) < 256:
        continue
    src_len = b-a
    tgt_len = tb-ta
    rate = tgt_len/src_len if src_len > 0 else 1.0
    rate = max(0.5, min(2.0, rate))
    segf = tmpdir/f'seg_{i:03d}.wav'
    sf.write(segf, seg, sr)
    outf = tmpdir/f'out_{i:03d}.wav'
    if abs(rate-1.0) < 0.01:
        outf = segf
    else:
        subprocess.run([FF, '-y', '-i', str(segf), '-filter:a',
                        f'rubberband=tempo={rate:.5f}:pitch=1:channels=1',
                        '-ar', str(sr), str(outf)], capture_output=True)
    s, _ = sf.read(outf)
    pieces.append(s)
    # trim tiny overlaps
aligned = np.concatenate(pieces)
# pad/crop to quantized length
target_n = int(edited_edges[-1]*sr)
if len(aligned) < target_n:
    aligned = np.pad(aligned, (0, target_n-len(aligned)))
aligned = aligned[:target_n]
print(f'quantized {bpm:.1f}bpm grid={grid:.3f}s '
      f'mean-shift={np.mean(np.abs(targets-ons))*1000:.0f}ms -> {len(aligned)/sr:.2f}s')

# ---- 3. seamless loop to video length ----
# Rotate the loop so the seam lands on a strong note onset instead of a
# decayed gap. Otherwise both sides of the crossfade are near silence and
# the join sounds like the music abruptly cuts out.
loop = aligned.copy()
look = int(min(4.0, len(loop)/sr - 1)*sr)
hop = 512
fr = loop[:look][:look//hop*hop].reshape(-1, hop)
rms = np.sqrt((fr**2).mean(1))
cand = np.arange(4, len(rms)-4)
score = rms[cand]*0.5 + rms[cand+1]*0.3 + rms[cand+2]*0.2
start_idx = int(cand[np.argmax(score)]*hop)
loop = np.roll(loop, -start_idx)
loop_len = len(loop)

total_n = int(TOTAL*sr)
merged = loop.copy()
xf = int(1.5*sr)  # long equal-power crossfade
while len(merged) < total_n:
    seg = loop.copy()                      # always append a full loop
    fn = min(xf, len(merged)-1, len(seg)-1)
    a = np.linspace(0, 1, fn)
    w1 = np.cos(a*np.pi/2)   # equal-power fade out
    w2 = np.sin(a*np.pi/2)   # equal-power fade in
    merged[-fn:] = merged[-fn:]*w1 + seg[:fn]*w2
    merged = np.concatenate((merged, seg[fn:]))
merged = merged[:total_n]
print(f'loop seam at {start_idx/sr:.2f}s, xfade=1.5s, total={len(merged)/sr:.2f}s')

# ---- 4. reverb + low-pass + fades + gain ----
rev = merged.copy()
for dms, g in [(90,0.22),(151,0.16),(233,0.11),(317,0.07)]:
    d = int(dms/1000*sr)
    tap = np.zeros_like(rev)
    tap[d:] = merged[:-d]*g
    rev += tap
rev /= max(1e-9, np.abs(rev).max()/0.9)
from scipy.signal import lfilter
a = 0.34
rev = lfilter([a], [1.0, -(1.0-a)], rev)
fi, fo = int(1.5*sr), int(2.0*sr)
rev[:fi] *= np.linspace(0,1,fi)
rev[-fo:] *= np.linspace(1,0,fo)
rev *= 0.11

bg = OUT/'v2_voice_bg.wav'
sf.write(bg, rev, sr)
print(f'background: {len(rev)/sr:.2f}s peak={np.abs(rev).max():.3f}')

# ---- 5. mix with narration (resample to voice rate) ----
voice, vsr = sf.read(OUT/'v2_voice_miao_norm.wav')
if sr != vsr:
    rev = librosa.resample(rev, orig_sr=sr, target_sr=vsr)
if len(rev) < len(voice):
    rev = np.pad(rev, (0, len(voice)-len(rev)))
rev = rev[:len(voice)]
mix = voice + rev[:, None] if voice.ndim > 1 else voice + rev
mix /= max(1.0, np.abs(mix).max()/0.95)
final = OUT/'v2_voice_with_bg.wav'
sf.write(final, mix, vsr)
print(f'mix: {len(mix)/vsr:.2f}s peak={np.abs(mix).max():.3f}')
