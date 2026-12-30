"""Stability of every two-voice detection -> <episode>/build/ledger/persistence.npz.

Re-runs the same segmentation model with 10 s windows 1 s apart and records, per 10 ms, the share of windows (central
8 s only) that put two voices there. A detection that most shifted windows do not repeat is not an established second
voice; a repeated one is still a detector opinion, not proof.
usage: uv run --no-project --no-build --with onnxruntime --with numpy python3 overlap_persistence.py <segmentation.onnx> <episode_dir>...
"""
import sys
import wave

import numpy as np
import onnxruntime

from fansub_lib import Episode

SR = 16000
HOP = 160
WINDOW = 10 * SR
STEP = SR
FIRST, SHIFT = 991 / 2, 270

options = onnxruntime.SessionOptions()
options.intra_op_num_threads = 2
options.inter_op_num_threads = 1
segmenter = onnxruntime.InferenceSession(sys.argv[1], sess_options=options, providers=["CPUExecutionProvider"])
for root in sys.argv[2:]:
    ep = Episode(root)
    with wave.open(str(ep.wav)) as wav:
        x = np.frombuffer(wav.readframes(wav.getnframes()), np.int16).astype(np.float32) / 32768
    grid = np.arange(0, len(x), HOP) / SR
    two, seen = np.zeros(len(grid)), np.zeros(len(grid))
    for a in range(0, max(1, len(x) - STEP), STEP):
        chunk = x[a:a + WINDOW]
        logits = segmenter.run(None, {"x": np.pad(chunk, (0, WINDOW - len(chunk)))[None, None].astype(np.float32)})[0][0]
        found = logits.argmax(1) >= 4
        lo = 0.0 if a == 0 else a / SR + 1
        inside = np.flatnonzero((grid >= lo) & (grid < a / SR + 9))
        frame = np.clip(np.round(((grid[inside] * SR - a) - FIRST) / SHIFT).astype(int), 0, len(found) - 1)
        two[inside] += found[frame]
        seen[inside] += 1
    np.savez_compressed(ep.path("ledger") / "persistence.npz", time=grid, two=(two / np.maximum(seen, 1)).astype(np.float32), windows=seen.astype(np.int16))
    print(ep.root.name, f"frames uncovered {int((seen == 0).sum())} | seconds with two voices in at least half the windows {np.mean(two >= np.maximum(seen, 1) / 2) * len(x) / SR:.1f}")
