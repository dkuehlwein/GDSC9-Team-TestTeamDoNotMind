"""Deterministic synth for the GDSC 2026 showcase film music bed (and optional soft SFX).

Run:  uv run --with numpy==2.1.3 --with soundfile==0.12.1 python make_music.py
Out:  music.wav (120.0 s, 48 kHz, stereo, 24-bit) and sfx/*.wav next to this file.

120 BPM in 4/4: one bar = 2.0 s, so every scene seam (0, 8, 22, 36, 50, 62, 74, 86, 98, 110 s)
is a bar line. Felt in half time (chords hold 2 bars = 4 s). Key D major / B minor.
No drums. Pads, a soft plucked arpeggio and a sine bass; harmonics kept low so 1-4 kHz stays light.
"""
import os
import numpy as np
import soundfile as sf

SR = 48000
DUR = 120.0
N = int(SR * DUR)
BPM = 120
BEAT = 60 / BPM          # 0.5 s
BAR = 4 * BEAT           # 2.0 s
SEED = 20261215
OUT = os.path.dirname(os.path.abspath(__file__))
rng = np.random.default_rng(SEED)

L = np.zeros(N)
R = np.zeros(N)


def hz(m):
    return 440.0 * 2 ** ((m - 69) / 12)


def add(sig, start, pan=0.0, gain=1.0, bufs=None):
    """Mix a mono signal into the stereo buffers at `start` seconds (equal-power pan -1..1)."""
    l, r = bufs if bufs else (L, R)
    i = int(round(start * SR))
    j = min(N, i + len(sig))
    if j <= i:
        return
    s = sig[: j - i] * gain
    a = (pan + 1) * np.pi / 4
    l[i:j] += s * np.cos(a)
    r[i:j] += s * np.sin(a)


# --- harmony -------------------------------------------------------------------------------
CH = {  # pad voicings (MIDI)
    "D": [50, 57, 62, 66, 69], "Bm": [47, 54, 59, 62, 66], "G": [43, 55, 59, 62, 67],
    "A": [45, 57, 61, 64, 69], "Asus": [45, 57, 62, 64, 69], "Em": [40, 55, 59, 64, 67],
}
ROOT = {"D": 38, "Bm": 35, "G": 43, "A": 45, "Asus": 45, "Em": 40}  # bass (D2 .. A2)

# One chord per 2-s bar, bars 0..59. Each section restarts its own progression at its seam.
SECTIONS = [  # (name, first bar, chords per bar)
    ("build",    0,  ["D", "D", "Bm", "Bm", "G", "G", "A", "A", "D", "D", "A"]),           # 0-22
    ("pulse",    11, ["D", "D", "Bm", "Bm", "G", "G", "A", "A", "D", "D", "Bm", "Bm", "G", "A"]),  # 22-50
    ("lift",     25, ["G", "G", "A", "A", "Bm", "A"]),                                      # 50-62
    ("evidence", 31, ["Bm", "Bm", "G", "G", "D", "D", "A", "A", "Bm", "Bm", "G", "G",
                      "D", "D", "Em", "Em", "G", "A"]),                                     # 62-98
    ("return",   49, ["D", "D", "Bm", "Bm", "G", "A"]),                                     # 98-110
    ("resolve",  55, ["G", "Asus", "A"]),                                                   # 110-116
]
bars = []
for name, b0, chords in SECTIONS:
    for k, c in enumerate(chords):
        bars.append((b0 + k, c, name))
assert [b for b, _, _ in bars] == list(range(58))
FINAL_T = 116.5  # final D chord lands on the end card


# --- instruments ---------------------------------------------------------------------------
def pad_note(m, length, attack=1.2, release=2.2, harm=(1.0, 0.33, 0.12, 0.05)):
    n = int((length + release) * SR)
    t = np.arange(n) / SR
    sig = np.zeros(n)
    for cents in (-5.0, 0.0, 5.0):  # three detuned voices = soft chorus
        f = hz(m) * 2 ** (cents / 1200)
        ph = rng.uniform(0, 2 * np.pi)
        for h, a in enumerate(harm, start=1):
            sig += a * np.sin(2 * np.pi * f * h * t + ph * h)
    env = np.clip(t / attack, 0, 1) ** 2
    rel = t > length
    env[rel] *= np.exp(-(t[rel] - length) / (release / 4))
    lfo = 1 + 0.08 * np.sin(2 * np.pi * 0.15 * t + rng.uniform(0, 6.28))
    return sig * env * lfo / 3


def pluck(m, tau=0.35, length=1.6, bright=0.28):
    n = int(length * SR)
    t = np.arange(n) / SR
    f = hz(m)
    sig = np.sin(2 * np.pi * f * t) + bright * np.sin(4 * np.pi * f * t) * np.exp(-t / (tau / 3)) \
        + 0.08 * np.sin(6 * np.pi * f * t) * np.exp(-t / (tau / 5))
    env = np.minimum(t / 0.006, 1) * np.exp(-t / tau)
    return sig * env


def bass_note(m, length, pulse=False):
    n = int((length + 0.6) * SR)
    t = np.arange(n) / SR
    f = hz(m)
    sig = np.sin(2 * np.pi * f * t) + 0.22 * np.sin(4 * np.pi * f * t)  # 2nd harmonic: audible on phones
    if pulse:
        env = np.minimum(t / 0.012, 1) * (0.45 + 0.55 * np.exp(-t / 0.18))
    else:
        env = np.clip(t / 0.6, 0, 1)
    env[t > length] *= np.exp(-(t[t > length] - length) / 0.15)
    return sig * env


# --- pads: merge equal consecutive bars into one held chord --------------------------------
runs = []
for b, c, sec in bars:
    if runs and runs[-1][1] == c and runs[-1][2] == sec:
        runs[-1][3] += 1
    else:
        runs.append([b, c, sec, 1])
for b, c, sec, nb in runs:
    start, length = b * BAR, nb * BAR
    for k, m in enumerate(CH[c]):
        add(pad_note(m, length), start, pan=(k - 2) * 0.25, gain=0.11)
    if sec in ("lift", "return"):  # brighter upper octave for the lift and the warm return
        for k, m in enumerate(CH[c][2:]):
            add(pad_note(m + 12, length, harm=(1.0, 0.15)), start, pan=(k - 1) * 0.5, gain=0.045)

# --- arpeggio ------------------------------------------------------------------------------
ARP = {"build": (4, 0.30), "pulse": (8, 0.34), "lift": (8, 0.40), "evidence": (4, 0.24),
       "return": (8, 0.34), "resolve": (4, 0.26)}  # (notes per bar, gain)
for b, c, sec in bars:
    if sec == "build" and b < 4:
        continue  # first 8 s: pads only
    per_bar, g = ARP[sec]
    tones = [m + 12 for m in CH[c][1:]]
    order = [0, 1, 2, 3, 2, 1, 3, 1] if per_bar == 8 else [0, 2, 1, 3]
    step = BAR / per_bar
    for k in range(per_bar):
        t0 = b * BAR + k * step
        if sec == "build":
            g_k = g * (0.5 + 0.5 * (b - 4) / 6)  # arpeggio fades in over the build
        elif sec == "resolve":
            g_k = g * (1 - 0.25 * (b - 55))
        else:
            g_k = g
        accent = 1.0 if k % (per_bar // 4) == 0 else 0.7
        add(pluck(tones[order[k % len(order)]]), t0, pan=0.35 * np.sin(k * 1.3 + b), gain=g_k * accent * 0.5)
    if sec == "lift" and b % 2 == 0:  # one soft high sparkle per chord in the lift
        add(pluck(CH[c][-1] + 24, tau=0.6, bright=0.05), b * BAR, pan=-0.4, gain=0.06)

# --- bass ----------------------------------------------------------------------------------
for b, c, sec in bars:
    m = ROOT[c]
    if sec in ("pulse", "lift", "return"):
        for k in range(4):  # quarter-note pulse
            add(bass_note(m, BEAT * 0.9, pulse=True), b * BAR + k * BEAT, gain=0.17 if k == 0 else 0.12)
    elif sec in ("evidence", "resolve") or (sec == "build" and b >= 4):
        if b == 0 or bars[b - 1][1] != c or bars[b - 1][2] != sec:
            nb = 1
            while b + nb < 58 and bars[b + nb][1] == c and bars[b + nb][2] == sec:
                nb += 1
            add(bass_note(m, nb * BAR), b * BAR, gain=0.13 if sec == "evidence" else 0.15)

# --- final chord at 116.5 s, rings out to 120 s ----------------------------------------------
for k, m in enumerate(CH["D"]):
    add(pluck(m + 12, tau=1.4, length=3.5, bright=0.12), FINAL_T + 0.05 * k, pan=(k - 2) * 0.3, gain=0.16)
    add(pad_note(m, 1.2, attack=0.25, release=2.6), FINAL_T, pan=(k - 2) * 0.25, gain=0.11)
add(bass_note(38, 1.6), FINAL_T, gain=0.18)

# --- reverb: decaying, low-passed noise IR (seeded), stereo decorrelated ---------------------
def ir(seed, secs=2.8, tau=0.55):
    g = np.random.default_rng(seed)
    n = int(secs * SR)
    x = g.standard_normal(n) * np.exp(-np.arange(n) / SR / tau)
    x = np.convolve(x, np.ones(10) / 10, mode="same")  # box low-pass keeps the tail dark
    return x / np.sqrt(np.sum(x ** 2))


def conv(x, h):
    m = len(x) + len(h) - 1
    nfft = 1 << (m - 1).bit_length()
    return np.fft.irfft(np.fft.rfft(x, nfft) * np.fft.rfft(h, nfft), nfft)[: len(x)]


wetL, wetR = conv(L, ir(SEED + 1)), conv(R, ir(SEED + 2))
L, R = L + 0.32 * wetL, R + 0.32 * wetR

# --- section dynamics (master gain), ramps arrive on the seams -------------------------------
pts = [(0, 0.55), (22, 0.80), (22.5, 0.85), (48, 0.88), (50, 1.0), (61.5, 1.0), (63, 0.62),
       (96, 0.66), (98, 0.92), (110, 0.92), (116, 0.80), (120, 0.80)]
t = np.arange(N) / SR
gain = np.interp(t, [p[0] for p in pts], [p[1] for p in pts])
fade_in = np.clip(t / 0.4, 0, 1)                                   # 0.4 s fade in
fade_out = np.where(t > 119.3, np.cos((t - 119.3) / 0.7 * np.pi / 2) ** 2, 1.0)  # no click at 120 s
env = gain * fade_in * fade_out
L, R = L * env, R * env

st = np.stack([L, R], axis=1)
st *= 10 ** (-1.5 / 20) / np.max(np.abs(st))  # sample peak -1.5 dBFS (true peak checked with ffmpeg)
assert st.shape[0] == N
sf.write(os.path.join(OUT, "music.wav"), st, SR, subtype="PCM_24")


# --- optional soft SFX ---------------------------------------------------------------------
def write_sfx(name, sig):
    sig = sig / np.max(np.abs(sig)) * 10 ** (-6 / 20)
    sf.write(os.path.join(OUT, "sfx", name + ".wav"), np.stack([sig, sig], axis=1), SR, subtype="PCM_24")


def tt(secs):
    return np.arange(int(secs * SR)) / SR


def dark_noise(n, k):
    return np.convolve(rng.standard_normal(n), np.ones(k) / k, mode="same")


os.makedirs(os.path.join(OUT, "sfx"), exist_ok=True)
x = tt(0.9)  # ring draws: airy swell + soft rising tone
write_sfx("ring_draw", dark_noise(len(x), 24) * np.sin(np.pi * x / 0.9) ** 2
          + 0.25 * np.sin(2 * np.pi * np.cumsum(np.linspace(294, 440, len(x))) / SR) * np.sin(np.pi * x / 0.9) ** 2)
x = tt(1.3)  # map dive: dark whoosh, low glide down
write_sfx("map_dive", dark_noise(len(x), 40) * np.sin(np.pi * (x / 1.3) ** 0.7) ** 2
          + 0.3 * np.sin(2 * np.pi * np.cumsum(np.linspace(180, 80, len(x))) / SR) * np.exp(-x / 0.6) * np.minimum(x / 0.3, 1))
x = tt(0.35)  # rows reorder: two soft wooden ticks 80 ms apart
tick = lambda f, tau: np.sin(2 * np.pi * f * x) * np.exp(-x / tau) * np.minimum(x / 0.001, 1)
write_sfx("rows_reorder", tick(820, 0.014) + np.concatenate([np.zeros(int(0.08 * SR)), tick(660, 0.014)])[: len(x)])
x = tt(0.25)  # chip drops: soft pop, pitch falls
write_sfx("chip_drop", np.sin(2 * np.pi * np.cumsum(np.linspace(520, 260, len(x))) / SR) * np.exp(-x / 0.04) * np.minimum(x / 0.002, 1))
x = tt(0.2)  # check ticks: very short soft tick
write_sfx("check_tick", (np.sin(2 * np.pi * 1100 * x) + 0.2 * np.sin(2 * np.pi * 2200 * x)) * np.exp(-x / 0.009) * np.minimum(x / 0.0008, 1))
x = tt(1.6)  # logo lands: low soft thud + short dark air
write_sfx("logo_land", (np.sin(2 * np.pi * 73.4 * x) + 0.3 * np.sin(2 * np.pi * 146.8 * x)) * np.exp(-x / 0.35) * np.minimum(x / 0.004, 1)
          + 0.25 * dark_noise(len(x), 60) * np.exp(-x / 0.25))
print("wrote", os.path.join(OUT, "music.wav"))
