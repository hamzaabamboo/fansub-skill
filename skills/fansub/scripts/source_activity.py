"""Acoustic activity over the whole source, independent of any transcript -> <episode>/build/ledger/activity.npz.

Per 10 ms: Silero speech probability, pyannote segmentation-3.0 voice count and two-voice probability (10 s windows,
5 s apart, each time read from the window that holds it most centrally) and speech-band energy against a local floor.
The raw per-window pyannote classes are kept so overlap_voices.py can find each voice's solo frames.
usage: uv run --no-project --no-build --with faster-whisper --with 'av>=15,<17' python3 source_activity.py <segmentation.onnx> <episode_dir>...
"""
import sys
import wave

import numpy as np
import onnxruntime
from faster_whisper.vad import get_vad_model

from fansub_lib import Episode

SR = 16000
HOP = 160
WINDOW = 10 * SR
STEP = 5 * SR
FIRST, SHIFT = 991 / 2, 270
VOICES = np.array([0, 1, 1, 1, 2, 2, 2])

options = onnxruntime.SessionOptions()
options.intra_op_num_threads = 2
options.inter_op_num_threads = 1
segmenter = onnxruntime.InferenceSession(sys.argv[1], sess_options=options, providers=["CPUExecutionProvider"])
silero = get_vad_model()
for root in sys.argv[2:]:
    ep = Episode(root)
    with wave.open(str(ep.wav)) as wav:
        x = np.frombuffer(wav.readframes(wav.getnframes()), np.int16).astype(np.float32) / 32768
    grid = np.arange(0, len(x), HOP) / SR
    vad = np.asarray(silero(np.pad(x, (0, -len(x) % 512)))).reshape(-1)
    speech = vad[np.minimum((grid * SR / 512).astype(int), len(vad) - 1)]
    starts = list(range(0, max(1, len(x) - STEP), STEP))
    classes, voices, overlap = [], np.zeros(len(grid), np.int8), np.zeros(len(grid), np.float32)
    for k, a in enumerate(starts):
        chunk = x[a:a + WINDOW]
        logits = segmenter.run(None, {"x": np.pad(chunk, (0, WINDOW - len(chunk)))[None, None].astype(np.float32)})[0][0]
        p = np.exp(logits - logits.max(1, keepdims=True))
        p /= p.sum(1, keepdims=True)
        classes.append(p.argmax(1).astype(np.int8))
        lo = 0.0 if k == 0 else a / SR + 2.5
        hi = len(x) / SR + 1 if k == len(starts) - 1 else a / SR + 7.5
        inside = (grid >= lo) & (grid < hi)
        frame = np.clip(np.round(((grid[inside] * SR - a) - FIRST) / SHIFT).astype(int), 0, len(p) - 1)
        voices[inside] = VOICES[classes[-1][frame]]
        overlap[inside] = p[frame, 4:].sum(1)
    freqs = np.fft.rfftfreq(512, 1 / SR)
    band = (freqs > 150) & (freqs < 3800)
    padded = np.pad(x, (0, 320))
    energy = np.concatenate([10 * np.log10((np.abs(np.fft.rfft(np.stack([padded[i * HOP:i * HOP + 320] for i in range(s, min(s + 4000, len(grid)))]) * np.hanning(320), 512))[:, band] ** 2).sum(1) + 1e-9)
                             for s in range(0, len(grid), 4000)])
    floor = np.concatenate([np.full(len(block), np.percentile(energy[max(0, s - 1500):s + 4500], 5)) for s, block in ((s, energy[s:s + 3000]) for s in range(0, len(grid), 3000))])
    out = ep.path("ledger") / "activity.npz"
    out.parent.mkdir(exist_ok=True)
    np.savez_compressed(out, time=grid, silero=speech.astype(np.float32), voices=voices, overlap=overlap, energy=energy.astype(np.float32), floor=floor.astype(np.float32),
                        window_starts=np.array(starts) / SR, window_classes=np.stack(classes), duration=len(x) / SR)
    print(ep.root.name, f"duration {len(x) / SR:.3f} | silero speech {np.mean(speech > 0.5) * len(x) / SR:.1f}s | pyannote speech {np.mean(voices > 0) * len(x) / SR:.1f}s two voices {np.mean(voices == 2) * len(x) / SR:.1f}s")
