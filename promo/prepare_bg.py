"""Turn the user's rough piano recording into a clean, looped background track.

Steps: trim leading/trailing silence -> gentle beat quantization via variable-rate
resampling -> gapless loop to video length -> light reverb -> low-pass + gain -> WAV.
"""
import json
import subprocess
from pathlib import Path

import numpy as np
import librosa
import soundfile as sf

SRC = Path(r'E:\Users\Admin\OneDrive\Desktop\Untitled.wav')
OUT = Path(r'E:\Users\Admin\OneDrive\Desktop\LiveINWall\promo')
FF = r'C:\Users\Admin\AppData\Local\PIL Player\_up_\ffmpeg\ffmpeg.exe'
TIMING = json.loads((OUT / 'v2_timing.json').read_text(encoding='utf-8'))
TOTAL = TIMING['total']

y, sr = sf.read(SRC)
mono = y.mean(1) if y.ndim > 1 else y

# ---- 1. trim silence ----
env = np.abs(mono)
w = int(sr * 0.02)
fr = env[:len(env)//w*w].reshape(-1, w).max(1)
thr = fr.max() * 0.02
nz = np.where(fr > thr)[0]
s0, s1 = int(nz[0]*w), int(nz[-1]*w)
clip = mono[s0:s1]
pad0 = int(0.02*sr); pad1 = int(0.15*sr)
clip = np.pad(clip, (pad0, pad1))
print(f'trimmed: {s0/sr:.2f}s..{s1/sr:.2f}s -> {len(clip)/sr:.2f}s')

# ---- 2. gentle beat quantization (variable-rate resample, preserves timbre) ----
ons = librosa.onset.onset_detect(y=clip, sr=sr, units='time',
                                 backtrack=False, delta=0.12)
tempo, _ = librosa.beat.beat_track(y=clip, sr=sr)
bpm = float(np.atleast_1d(tempo)[0])
if bpm < 80: bpm *= 2
if bpm > 180: bpm /= 2
grid = 60.0 / bpm / 4          # 16th-note grid
origin = ons[0] if len(ons) else 0.0
targets = np.array([origin + round((t-origin)/grid)*grid for t in ons])
print(f'bpm={bpm:.1f} grid={grid:.3f}s onsets={len(ons)} '
      f'mean-shift={np.mean(np.abs(targets-ons))*1000:.0f}ms')

n = len(clip)
t_in = np.arange(n)/sr
knots_in = np.concatenate(([0.0], ons, [n/sr]))
knots_out = np.concatenate(([0.0], targets, [n/sr]))
# ensure strictly increasing
for i in range(1, len(knots_out)):
    if knots_out[i] <= knots_out[i-1] + 1e-6:
        knots_out[i] = knots_out[i-1] + 1e-6
t_out = np.arange(int(TOTAL*sr))/sr
t_src = np.interp(t_out, knots_out, knots_in)
idx = np.clip((t_src*sr).astype(int), 0, n-1)
frac = np.clip(t_src*sr - idx, 0, 1)
aligned = clip[idx]*(1-frac) + clip[np.minimum(idx+1, n-1)]*frac

# ---- 3. loop seamlessly with crossfade ----
loop_len = len(aligned)
merged = aligned.copy()
pos = loop_len
seam = int(0.6*sr)
while pos < TOTAL*sr:
    take = min(loop_len, TOTAL*sr - pos)
    seg = aligned[:take].copy()
    fade_n = min(seam, len(merged)-seam, take)
    if fade_n > 4:
        a = np.linspace(0, 1, fade_n)
        # crossfade tail of merged with head of new segment
        merged[-fade_n:] = merged[-fade_n:]*(1-a) + seg[:fade_n]*a
        merged = np.concatenate((merged, seg[fade_n:]))
    else:
        merged = np.concatenate((merged, seg))
    pos += take
merged = merged[:int(TOTAL*sr)]

# ---- 4. reverb (simple multi-tap) + gentle low-pass + fades ----
rev = merged.copy()
for delay_ms, g in [(90, 0.22), (151, 0.16), (233, 0.11), (317, 0.07)]:
    d = int(delay_ms/1000*sr)
    tap = np.zeros_like(rev)
    tap[d:] = merged[:-d]*g
    rev += tap
rev /= np.abs(rev).max()/0.9
# one-pole low-pass to soften
a = 0.34
lp = np.zeros_like(rev); acc = 0.0
for i, v in enumerate(rev):
    acc += a*(v-acc); lp[i] = acc
rev = lp
# fade in/out
fi = int(1.5*sr); fo = int(2.0*sr)
rev[:fi] *= np.linspace(0, 1, fi)
rev[-fo:] *= np.linspace(1, 0, fo)
# background level
rev *= 0.16

bg = OUT/'v2_voice_bg.wav'
sf.write(bg, rev, sr)
print(f'background written: {bg.name} len={len(rev)/sr:.2f}s peak={np.abs(rev).max():.3f}')

# ---- 5. mix narration + background (resample background to voice rate) ----
voice, vsr = sf.read(OUT/'v2_voice_miao_norm.wav')
if sr != vsr:
    rev = librosa.resample(rev, orig_sr=sr, target_sr=vsr)
if len(rev) < len(voice):
    rev = np.pad(rev, (0, len(voice)-len(rev)))
rev = rev[:len(voice)]
# voice may be stereo; add mono background to each channel
if voice.ndim > 1:
    mix = voice + rev[:, None]
else:
    mix = voice + rev
mix /= max(1.0, np.abs(mix).max()/0.95)
final = OUT/'v2_voice_with_bg.wav'
sf.write(final, mix, vsr)
print(f'mixed written: {final.name} len={len(mix)/vsr:.2f}s peak={np.abs(mix).max():.3f}')
