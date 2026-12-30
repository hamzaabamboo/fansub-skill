"""Three-model speaker ranking of every separated channel -> <episode>/build/stem_speakers.json.

Channels have no identity of their own. Each channel is embedded with the vote models against the episode's anchor
centroids (centred on the cached row embeddings, as vote_speakers.py does); ranks are summed with equal weight.
usage: uv run --no-project --with sherpa-onnx==2.0.3 --with numpy python3 stem_speakers.py <model,model,model> <episode_dir> <stems_dir>
"""
import json
import sys
import wave
from pathlib import Path

import numpy as np
import sherpa_onnx

from fansub_lib import Episode

SR = 16000
models, ep, folder = sys.argv[1].split(","), Episode(sys.argv[2]), Path(sys.argv[3])
stems = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))["stems"]
names = ep.speakers


def unit(v):
    return v / np.linalg.norm(v)


ranks = {s["path"]: {n: 0 for n in names} for s in stems}
picks = {s["path"]: [] for s in stems}
for m in models:
    cache = np.load(ep.path(f"rows_emb_{Path(m).stem}.npz"))
    centre = np.mean([cache[k] for k in cache.files], axis=0)
    centroid = {n: unit(np.mean([cache[f"{a:.3f}:{b:.3f}"] for a, b in ep.cfg["speakers"][n]["anchor"]], axis=0) - centre) for n in names}
    ext = sherpa_onnx.SpeakerEmbeddingExtractor(sherpa_onnx.SpeakerEmbeddingExtractorConfig(model=m, num_threads=2))
    for i, s in enumerate(stems, 1):
        with wave.open(str(folder / s["path"])) as w:
            audio = np.frombuffer(w.readframes(w.getnframes()), np.int16).astype(np.float32) / 32768
        stream = ext.create_stream()
        stream.accept_waveform(SR, audio)
        stream.input_finished()
        v = unit(unit(np.array(ext.compute(stream))) - centre)
        order = sorted(names, key=lambda n: -float(v @ centroid[n]))
        picks[s["path"]].append(order[0])
        for k, n in enumerate(order):
            ranks[s["path"]][n] += k
        if i % 100 == 0 or i == len(stems):
            print(f"{Path(m).stem[:20]} {i}/{len(stems)}", flush=True)
out = [{"region": s["region"], "channel": s["channel"], "speaker": min(names, key=ranks[s["path"]].get), "picks": picks[s["path"]], "rank_sums": ranks[s["path"]]} for s in stems]
ep.write("stem_speakers.json", {"models": [Path(m).name for m in models], "channels": out})
print("channels", len(out), "unanimous", sum(len(set(c["picks"])) == 1 for c in out))
