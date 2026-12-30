"""Identify each voice of every two-voice stretch on its own -> <episode>/build/ledger/overlap_voices.json.

For each run of two voices in activity.npz, the two pyannote local speakers of the window that holds it are scored
separately, each from the frames where only that speaker talks in the same window (never from the mixed audio), with
the same three embedding models, centring and anchors as vote_speakers.py. A voice with less than MIN_SOLO s of solo
audio stays unidentified. The scores are model opinions, not confirmed identities.
usage: uv run --no-project --with sherpa-onnx --with numpy python3 overlap_voices.py <model.onnx,...> <episode_dir>...
(every listed episode shares the cast; rows_vote.tsv and the rows_emb caches must exist)
"""
import csv
import json
import sys
import wave
from collections import Counter

import numpy as np
import sherpa_onnx

from fansub_lib import Episode

SR = 16000
MIN_RUN = 0.15
MIN_SOLO = 0.5
MAX_SOLO = 6.0
PAIRS = {4: (0, 1), 5: (0, 2), 6: (1, 2)}
FIRST, SHIFT = 991 / 2, 270

models = sys.argv[1].split(",")
episodes = [Episode(p) for p in sys.argv[2:]]
names = episodes[0].speakers
unit = lambda v: v / np.linalg.norm(v)
key = lambda a, b: f"{a:.3f}:{b:.3f}"
caches = {(m, ep.root): dict(np.load(ep.path(f"rows_emb_{m.rsplit('/', 1)[-1][:-5]}.npz"))) for m in models for ep in episodes}
with_votes = {ep.root: [r for r in csv.DictReader(ep.path("rows_vote.tsv").open(encoding="utf-8"), delimiter="\t") if r["start"]] for ep in episodes}
centre = {m: np.mean([caches[m, ep.root][k] for ep in episodes for r in with_votes[ep.root] if (k := key(float(r["start"]), float(r["end"]))) in caches[m, ep.root]], axis=0) for m in models}
centroid = {(m, n): unit(np.mean([caches[m, ep.root][key(*a)] for ep in episodes for a in ep.cfg["speakers"][n]["anchor"]], axis=0) - centre[m]) for m in models for n in names}
extractors = {m: sherpa_onnx.SpeakerEmbeddingExtractor(sherpa_onnx.SpeakerEmbeddingExtractorConfig(model=m, num_threads=2)) for m in models}


def embed(model, audio):
    stream = extractors[model].create_stream()
    stream.accept_waveform(SR, audio)
    stream.input_finished()
    return unit(np.array(extractors[model].compute(stream)))


def runs(mask, times):
    edges = np.flatnonzero(np.diff(np.r_[0, mask.astype(np.int8), 0]))
    return [(float(times[i]), float(times[j - 1]) + 0.01) for i, j in zip(edges[::2], edges[1::2])]


for ep in episodes:
    data = np.load(ep.path("ledger") / "activity.npz")
    times, voices, starts, classes = data["time"], data["voices"], data["window_starts"], data["window_classes"]
    with wave.open(str(ep.wav)) as wav:
        audio = np.frombuffer(wav.readframes(wav.getnframes()), np.int16).astype(np.float32) / 32768
    out = []
    found = [r for r in runs(voices == 2, times) if r[1] - r[0] >= MIN_RUN]
    for i, (a, b) in enumerate(found, 1):
        w = int(np.argmin(np.abs(starts + 5 - (a + b) / 2)))
        centres = starts[w] + (FIRST + SHIFT * np.arange(classes.shape[1])) / SR
        inside = classes[w][(centres >= a) & (centres < b)]
        pair = Counter(int(c) for c in inside if c >= 4)
        if not pair:
            out.append({"start": round(a, 2), "end": round(b, 2), "voices": [], "note": "central window shows no stable speaker pair"})
            continue
        entry = {"start": round(a, 2), "end": round(b, 2), "voices": []}
        for local in PAIRS[pair.most_common(1)[0][0]]:
            solo = [(max(s, 0.0), min(e, len(audio) / SR)) for s, e in runs(classes[w] == local + 1, centres) if e - s >= 0.1]
            solo.sort(key=lambda r: abs((r[0] + r[1]) / 2 - (a + b) / 2))
            used, total = [], 0.0
            for s, e in solo:
                if total >= MAX_SOLO:
                    break
                used.append((round(s, 2), round(e, 2)))
                total += e - s
            voice = {"solo_seconds": round(total, 2), "solo": used, "speaker": None, "votes": []}
            if total >= MIN_SOLO:
                clip = np.concatenate([audio[int(s * SR):int(e * SR)] for s, e in sorted(used)])
                allowed = [n for n in names if a >= ep.cfg["speakers"][n].get("first_seen", 0)]
                scores = [{n: float(unit(embed(m, clip) - centre[m]) @ centroid[m, n]) for n in allowed} for m in models]
                ranks = {n: sum(sorted(allowed, key=lambda x: -s[x]).index(n) for s in scores) for n in allowed}
                order = sorted(allowed, key=lambda n: (ranks[n], -sum(s[n] for s in scores)))
                voice.update(speaker=order[0], votes=[max(s, key=s.get) for s in scores], rank_sums={n: ranks[n] for n in order})
            entry["voices"].append(voice)
        out.append(entry)
        if i % 25 == 0 or i == len(found):
            print(f"{ep.root.name} two-voice stretch {i}/{len(found)}", flush=True)
    (ep.path("ledger") / "overlap_voices.json").write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
