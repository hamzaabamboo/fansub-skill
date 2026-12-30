"""Per-word speaker scores from SpeechBrain ECAPA -> <episode>/build/words_spk.json.

Each word gets a 1.2 s embedding scored against one centroid per speaker. Centroids start from
the speakers' `anchor` spans ([a, b] or a list of [a, b]) in episode.json (their own self-introductions) and are refined with
k-means over the episode's long pauses-delimited stretches (`speaker_refine` rounds, default 15;
set 0 when many speakers make k-means drift and the anchors alone separate voices better).
usage: uv run --no-project --with speechbrain --with torch --with torchaudio --with numpy python3 asr_speakers.py <episode_dir>
"""
import json

import numpy as np
import torch
from speechbrain.inference.speaker import EncoderClassifier

from fansub_lib import episode_from_argv, load_audio

SR = 16000
ep = episode_from_argv()
wav = load_audio(ep, SR)
enc = EncoderClassifier.from_hparams(source="speechbrain/spkrec-ecapa-voxceleb", savedir=str(ep.build / "models/ecapa"), run_opts={"device": "cpu"})
torch.set_num_threads(2)


def embed(a, b):
    a = max(0.0, a)
    seg = wav[int(a * SR):int(max(b, a + 0.4) * SR)]
    with torch.no_grad():
        e = enc.encode_batch(torch.from_numpy(seg.copy()).unsqueeze(0)).squeeze().numpy()
    return e / np.linalg.norm(e)


words = [w for s in json.loads(ep.words.read_text(encoding="utf-8"))["segments"] for w in s["words"] if w["word"].strip()]
stretches, cur = [], []
for w in words:
    if cur and w["start"] - cur[-1]["end"] > 0.35:
        stretches.append((cur[0]["start"], cur[-1]["end"]))
        cur = []
    cur.append(w)
if cur:
    stretches.append((cur[0]["start"], cur[-1]["end"]))
L = np.stack([embed(a, b) for a, b in stretches if b - a >= 1.5])


def anchor(spans):
    if isinstance(spans[0], (int, float)):
        return embed(*spans)
    v = np.mean([embed(a, b) for a, b in spans], axis=0)
    return v / np.linalg.norm(v)


cent = {s: anchor(v["anchor"]) for s, v in ep.cfg["speakers"].items() if "anchor" in v}
for _ in range(ep.cfg.get("speaker_refine", 15)):
    lab = [max(cent, key=lambda k: float(e @ cent[k])) for e in L]
    for k in cent:
        sel = [i for i, x in enumerate(lab) if x == k]
        if sel:
            v = L[sel].mean(axis=0)
            cent[k] = v / np.linalg.norm(v)
out = []
for w in words:
    m = (w["start"] + w["end"]) / 2
    e = embed(m - 0.6, m + 0.6)
    out.append({"w": w["word"].strip(), "s": round(w["start"], 3), "e": round(w["end"], 3), "p": round(w["p"], 3),
                "score": {k: round(float(e @ c), 4) for k, c in cent.items()}})
ep.write("words_spk.json", {"model": "speechbrain/spkrec-ecapa-voxceleb", "anchors": {k: v["anchor"] for k, v in ep.cfg["speakers"].items() if "anchor" in v}, "words": out})
print(len(out), "words scored")
