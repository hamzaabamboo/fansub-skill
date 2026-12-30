"""Second-model decode of unresolved and uncued spans with the local ReazonSpeech zipformer (`$FANSUB_ASR_MODEL_DIR`, default <workspace>/models/sherpa-onnx-zipformer-ja-en-reazonspeech-2025-01-17) -> build/resolve_reazon.json.

Reads build/resolve_windows.tsv (id, start, end). Each span is decoded twice: tight (TIGHT s padding) and with CONTEXT s
on both sides (that text includes neighbouring speech). Evidence for review, not final text.
usage: uv run --no-project --with sherpa-onnx==2.0.3 --with numpy python3 resolve_decode.py <episode_dir>
"""
import csv
import json
import os
import wave
from pathlib import Path

import numpy as np
import sherpa_onnx

from fansub_lib import WORKSPACE, episode_from_argv

SR = 16000
TIGHT = 0.25
CONTEXT = 3.0
MODEL = Path(os.environ.get("FANSUB_ASR_MODEL_DIR", WORKSPACE / "models/sherpa-onnx-zipformer-ja-en-reazonspeech-2025-01-17"))

ep = episode_from_argv()
pick = lambda part: str(next(MODEL.glob(f"{part}-*.int8.onnx")))
recognizer = sherpa_onnx.OfflineRecognizer.from_transducer(encoder=pick("encoder"), decoder=pick("decoder"), joiner=pick("joiner"),
                                                           tokens=str(MODEL / "tokens.txt"), num_threads=2, decoding_method="greedy_search", modeling_unit="cjkchar")
with ep.path("resolve_windows.tsv").open(encoding="utf-8") as f:
    rows = list(csv.DictReader(f, delimiter="\t"))
with wave.open(str(ep.wav)) as wav:
    audio = np.frombuffer(wav.readframes(wav.getnframes()), np.int16).astype(np.float32) / 32768


def decode(a, b, pad):
    lo = max(0.0, a - pad)
    stream = recognizer.create_stream()
    stream.accept_waveform(SR, np.concatenate([audio[int(lo * SR):int((b + pad) * SR)], np.zeros(SR // 2, np.float32)]))
    recognizer.decode_stream(stream)
    return stream.result.text.strip()


out = {}
for i, r in enumerate(rows, 1):
    a, b = float(r["start"]), float(r["end"])
    out[r["id"]] = {"tight": decode(a, b, TIGHT), "context": decode(a, b, CONTEXT)}
    if i % 100 == 0 or i == len(rows):
        print(f"reazon {i}/{len(rows)}", flush=True)
ep.write("resolve_reazon.json", out)
