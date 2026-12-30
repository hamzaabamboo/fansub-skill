"""Measure and fix dialogue speakers with ground truth from the video's own speech captions.

Speech captions are filled in the speaker's colour, so every dialogue line that a caption repeats
has a known speaker. This embeds every dialogue line (SpeechBrain ECAPA over its speech span),
trains a nearest-centroid classifier on the caption-labelled lines, reports its leave-one-out
accuracy per speaker, then labels every line:
  caption-labelled -> caption speaker; otherwise the classifier's speaker when its margin over the
  runner-up is >= MARGIN and leave-one-out accuracy for that speaker is >= 0.8; else unchanged.
Writes build/speaker_stats.json (accuracy table, confusion, per-line decision) and, with --apply,
updates cues.json speakers (`Both` lines are kept: unison is not one voice).
--models=a,b uses speaker_bench.py embeddings (concatenated) instead of ECAPA; pick the best
combination from build/speaker_bench.json. --fill also labels every Unknown/Staff line (and ids in build/unknown_ids.json, so a rerun with a
better model relabels lines an earlier fill guessed) with the voice model's best speaker (no margin gate).
usage: uv run --no-project --with speechbrain --with torch --with torchaudio --with numpy python3 speaker_stats.py <episode_dir> [--apply]
"""
import json
import re
import sys
from collections import Counter, defaultdict
from difflib import SequenceMatcher

import numpy as np
import torch
from speechbrain.inference.speaker import EncoderClassifier

from fansub_lib import episode_from_argv, load_audio

SR = 16000
MARGIN = 0.05
ep = episode_from_argv()
alias = ep.cfg.get("speaker_alias", {})
doc = json.loads((ep.root / "cues.json").read_text(encoding="utf-8"))
cues = [c for c in doc["cues"] if c["role"] == "main"]
tel = [t for t in ep.read("telops_tracked.json") if t["kind"] == "talk" and t["read"]]
wav = load_audio(ep, SR)
enc = EncoderClassifier.from_hparams(source="speechbrain/spkrec-ecapa-voxceleb", savedir=str(ep.build / "models/ecapa"), run_opts={"device": "cpu"})
torch.set_num_threads(4)


def norm(s):
    return re.sub(r"\W", "", s)


def embed(a, b):
    seg = wav[int(max(0.0, a) * SR):int(max(b, a + 0.6) * SR)]
    with torch.no_grad():
        e = enc.encode_batch(torch.from_numpy(seg.copy()).unsqueeze(0)).squeeze().numpy()
    return e / np.linalg.norm(e)


truth = {}
for t in tel:
    best, score = None, 0.0
    for c in cues:
        if c["end"] < t["start"] - 1.5 or c["start"] > t["end"] + 1.5:
            continue
        m = sum(b.size for b in SequenceMatcher(None, norm(t["jp"]), norm(c["source"])).get_matching_blocks()) / max(1, len(norm(t["jp"])))
        if m > score:
            best, score = c, m
    if best and score >= 0.6:
        truth[best["id"]] = alias.get(t["speaker"], t["speaker"])

models = next((a.split("=", 1)[1].split(",") for a in sys.argv if a.startswith("--models=")), None)
cache = ep.path("speaker_emb.npz")
if models:
    zs = [np.load(ep.path(f"speaker_emb_{m}.npz")) for m in models]
    emb = {k: np.concatenate([z[k] for z in zs]) / np.sqrt(len(zs)) for k in zs[0].files}
elif cache.exists():
    z = np.load(cache)
    emb = {k: z[k] for k in z.files}
else:
    emb = {c["id"]: embed(c["start"], c["end"]) for c in cues}
    np.savez(cache, **emb)
for c in cues:
    if c["id"] not in emb:
        emb[c["id"]] = embed(c["start"], c["end"])
labelled = [k for k in truth if truth[k] in ep.speakers]
by = defaultdict(list)
for k in labelled:
    by[truth[k]].append(k)


def centroids(skip=None):
    out = {}
    for s, ks in by.items():
        v = [emb[k] for k in ks if k != skip]
        if len(v) >= 2:
            m = np.mean(v, axis=0)
            out[s] = m / np.linalg.norm(m)
    return out


def classify(e, cent, skip=None):
    cent = centroids(skip=skip) if skip else cent
    sc = sorted(((float(e @ v), s) for s, v in cent.items()), reverse=True)
    return sc[0][1], sc[0][0] - (sc[1][0] if len(sc) > 1 else 0.0)


refill = set(json.loads(ep.path("unknown_ids.json").read_text()) if ep.path("unknown_ids.json").exists() else [])
conf, hits = Counter(), Counter()
for k in labelled:
    p, _ = classify(emb[k], None, skip=k)
    conf[(truth[k], p)] += 1
acc = {s: round(sum(v for (a, b), v in conf.items() if a == s and b == s) / max(1, len(by[s])), 3) for s in by}
cent = centroids()
before = Counter(c["speaker"] for c in cues)
decisions = []
for c in cues:
    old = c["speaker"]
    if c["id"] in truth:
        new, why = truth[c["id"]], "caption"
    elif old == "Both":
        new, why = old, "unison kept"
    else:
        p, m = classify(emb[c["id"]], cent)
        if "--fill" in sys.argv and (old in ("Unknown", "Staff") or c["id"] in refill):
            new, why = p, f"voice kNN margin {m:.3f} (filled)"
        else:
            new, why = (p, f"voice margin {m:.3f}") if m >= MARGIN and acc.get(p, 0) >= 0.9 else (old, f"kept (voice {p} margin {m:.3f})")
    decisions.append({"id": c["id"], "t": round(c["start"], 2), "old": old, "new": new, "why": why, "jp": c["source"]})
    c["speaker"] = new
report = {"labelled_lines": len(labelled), "per_speaker_lines": {s: len(v) for s, v in by.items()},
          "leave_one_out_accuracy": acc, "overall_accuracy": round(sum(v for (a, b), v in conf.items() if a == b) / max(1, len(labelled)), 3),
          "confusion": [[a, b, v] for (a, b), v in conf.most_common() if a != b],
          "speakers_before": dict(before), "speakers_after": dict(Counter(d["new"] for d in decisions)),
          "changed": sum(d["old"] != d["new"] for d in decisions), "decisions": decisions}
ep.write("speaker_stats.json", report)
if "--apply" in sys.argv:
    (ep.root / "cues.json").write_text(json.dumps(doc, ensure_ascii=False, indent=2), encoding="utf-8")
print(json.dumps({k: v for k, v in report.items() if k != "decisions"}, ensure_ascii=False))
