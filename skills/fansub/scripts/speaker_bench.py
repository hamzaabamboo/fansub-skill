"""Benchmark sherpa-onnx speaker-embedding models on caption-labelled lines.

Ground truth = build/speaker_stats.json decisions whose `why` is "caption" (lines the video's own
coloured speech captions repeat). For each model in build/models/*.onnx: embed every dialogue line,
leave-one-out nearest-centroid accuracy per speaker. Writes build/speaker_emb_<model>.npz and
build/speaker_bench.json.
usage: uv run --no-project --with sherpa-onnx --with numpy python3 speaker_bench.py <episode_dir>
"""
import json
from collections import defaultdict

import numpy as np
import sherpa_onnx

from fansub_lib import episode_from_argv, load_audio

SR = 16000
ep = episode_from_argv()
wav = load_audio(ep, SR)
stats = ep.read("speaker_stats.json")
cues = [c for c in json.loads((ep.root / "cues.json").read_text(encoding="utf-8"))["cues"] if c["role"] == "main"]
truth = {d["id"]: d["new"] for d in stats["decisions"] if d["why"] == "caption"}
out = {}
for model in sorted((ep.build / "models").glob("*.onnx")):
    ext = sherpa_onnx.SpeakerEmbeddingExtractor(sherpa_onnx.SpeakerEmbeddingExtractorConfig(model=str(model), num_threads=4))
    emb = {}
    for c in cues:
        st = ext.create_stream()
        seg = wav[int(max(0.0, c["start"]) * SR):int(max(c["end"], c["start"] + 0.6) * SR)]
        st.accept_waveform(SR, seg.astype(np.float32))
        st.input_finished()
        e = np.array(ext.compute(st))
        emb[c["id"]] = e / np.linalg.norm(e)
    np.savez(ep.path(f"speaker_emb_{model.stem}.npz"), **emb)
    by = defaultdict(list)
    for k, s in truth.items():
        by[s].append(k)
    ok, per = 0, {}
    for s, ks in by.items():
        hit = 0
        for k in ks:
            cent = {}
            for s2, ks2 in by.items():
                v = [emb[j] for j in ks2 if j != k]
                if len(v) >= 2:
                    m = np.mean(v, axis=0)
                    cent[s2] = m / np.linalg.norm(m)
            hit += max(cent, key=lambda s2: float(emb[k] @ cent[s2])) == s
        per[s] = round(hit / len(ks), 3)
        ok += hit
    out[model.stem] = {"overall": round(ok / len(truth), 3), "per_speaker": per}
    print(model.stem, out[model.stem], flush=True)
ep.write("speaker_bench.json", out)
