"""Multi-model speaker vote over the cues of episodes that share a cast -> <episode>/build/rows_vote.tsv.

Needs <episode>/build/rows_spk.tsv (asr_speakers_onnx.py --rows); `recovered` rows of cue_map.recovered are voted on
their recovered spans and rows listed in cue_map.bounds on their corrected spans. With --keep-unchanged, a row whose
span equals the one in the existing rows_vote.tsv keeps that line, so only moved spans get a new vote. Rows listed in
cue_map.read_hold are always scored on their own speech, without the SHORT floor that would reach into the next turn. Models load one at a time; embeddings are
cached in build/rows_emb_<model>.npz. Each model's mean cue embedding across the given episodes is subtracted from
every cue and anchor before cosine scoring, so a speaker whose anchors sit close to all audio cannot absorb
uncertain cues.

Every timed cue gets the closest ensemble speaker: each model ranks the speakers by cosine score, the ranks are
summed with equal weight, and the lowest sum wins (summed cosine orders a tie). Status is `assigned`, or `tie` when
rank sums tie or every model's first pick differs, which needs a context decision. `low_margin` (mean margin below
MARGIN) and `short` (span below SHORT) are only written to `flags`. Every model's pick, margin and score for each
speaker is kept; margins are not calibrated probabilities. A speaker with `first_seen` (seconds) is never picked on an
earlier cue. Checks printed: `speaker_holdout` {speaker: [a, b]} spans for each model and the ensemble, and how often
an earlier cue would get the absent speaker without that bar.
usage: uv run --no-project --with sherpa-onnx --with numpy python3 vote_speakers.py <model.onnx,model.onnx[,model.onnx]> <episode_dir>... [--keep-unchanged]
"""
import csv
import sys
import wave
from collections import Counter
from pathlib import Path

import numpy as np
import sherpa_onnx

from fansub_lib import Episode

SR = 16000
MARGIN = 0.07
SHORT = 0.8


def unit(v):
    return v / np.linalg.norm(v)


def embeddings(model, ep, spans, exact):
    cache = ep.path(f"rows_emb_{Path(model).stem}.npz")
    done = dict(np.load(cache)) if cache.exists() else {}
    name = lambda s: f"{s[0]:.3f}:{s[1]:.3f}" + (":speech" if s in exact else "")
    missing = [s for s in spans if name(s) not in done]
    if missing:
        ext = sherpa_onnx.SpeakerEmbeddingExtractor(sherpa_onnx.SpeakerEmbeddingExtractorConfig(model=model, num_threads=1))
        with wave.open(str(ep.wav)) as wav:
            for i, (a, b) in enumerate(missing, 1):
                wav.setpos(int(a * SR))
                end = b if (a, b) in exact else max(b, a + 0.4)
                seg = np.frombuffer(wav.readframes(int(end * SR) - int(a * SR)), np.int16)
                stream = ext.create_stream()
                stream.accept_waveform(SR, seg.astype(np.float32) / 32768)
                stream.input_finished()
                done[name((a, b))] = unit(np.array(ext.compute(stream)))
                if i % 100 == 0 or i == len(missing):
                    np.savez(cache, **done)
                    print(f"{Path(model).stem[:24]} {ep.root.name} {i}/{len(missing)}", flush=True)
    return {s: done[name(s)] for s in spans}


def span(r):
    return float(r["start"]), float(r["end"])


models = sys.argv[1].split(",")
keep = "--keep-unchanged" in sys.argv
episodes = [Episode(p) for p in sys.argv[2:] if p != "--keep-unchanged"]
names = episodes[0].speakers
rows, anchors, holdout, held, exact = {}, {}, {}, {}, {}
for ep in episodes:
    with ep.path("rows_spk.tsv").open(encoding="utf-8") as f:
        rows[ep.root] = list(csv.DictReader(f, delimiter="\t"))
    recovered = ep.cfg.get("cue_map", {}).get("recovered")
    if recovered:
        with (ep.root / recovered).open(encoding="utf-8") as f:
            spans = {r["id"]: {"id": r["id"], "start": r["start"], "end": r["end"], "flags": "recovered"}
                     for r in csv.DictReader(f, delimiter="\t", quoting=csv.QUOTE_NONE) if r["class"] == "recovered"}
        rows[ep.root] = [r for r in rows[ep.root] if r["id"] not in spans] + list(spans.values())
    bounds = ep.cfg.get("cue_map", {}).get("bounds")
    if bounds:
        with (ep.root / bounds).open(encoding="utf-8") as f:
            moved = {r["id"]: {"start": r["start"], "end": r["end"]} for r in csv.DictReader(f, delimiter="\t", quoting=csv.QUOTE_NONE)}
        rows[ep.root] = [r | moved.get(r["id"], {}) for r in rows[ep.root]]
    held[ep.root] = ep.cfg.get("cue_map", {}).get("read_hold", {})
    exact[ep.root] = {span(r) for r in rows[ep.root] if r["id"] in held[ep.root] and r["start"]}
    anchors[ep.root] = {s: [tuple(a) for a in ep.cfg["speakers"][s]["anchor"]] for s in names}
    holdout[ep.root] = {s: tuple(v) for s, v in ep.cfg.get("speaker_holdout", {}).items()}

vectors, centre, centroid = {}, {}, {}
for m in models:
    for ep in episodes:
        cues = [span(r) for r in rows[ep.root] if r["start"]]
        vectors[m, ep.root] = embeddings(m, ep, cues + [a for v in anchors[ep.root].values() for a in v] + list(holdout[ep.root].values()), exact[ep.root])
    centre[m] = np.mean([vectors[m, ep.root][span(r)] for ep in episodes for r in rows[ep.root] if r["start"]], axis=0)
    for n in names:
        centroid[m, n] = unit(np.mean([vectors[m, ep.root][a] for ep in episodes for a in anchors[ep.root][n]], axis=0) - centre[m])


def present(ep, s):
    return [n for n in names if s[0] >= ep.cfg["speakers"][n].get("first_seen", 0)]


def vote(ep, s, allowed):
    picks, margins, scores = [], [], []
    for m in models:
        v = unit(vectors[m, ep.root][s] - centre[m])
        score = {n: float(v @ centroid[m, n]) for n in names}
        first, second = sorted(allowed, key=score.get, reverse=True)[:2]
        picks.append(first)
        margins.append(score[first] - score[second])
        scores.append([score[n] for n in names])
    return picks, margins, scores


def ensemble(allowed, scores):
    ranks = {n: sum(sorted(allowed, key=lambda x: -model[names.index(x)]).index(n) for model in scores) for n in allowed}
    cosine = {n: sum(model[names.index(n)] for model in scores) for n in allowed}
    order = sorted(allowed, key=lambda n: (ranks[n], -cosine[n]))
    return order[0], ranks, len(order) > 1 and ranks[order[0]] == ranks[order[1]]


label = [Path(m).stem[:24] for m in models]
hits = [vote(ep, s, present(ep, s))[0] for ep in episodes for s in holdout[ep.root].values()]
truth = [who for ep in episodes for who in holdout[ep.root]]
print("holdout", {name: f"{sum(p[i] == who for p, who in zip(hits, truth))}/{len(truth)}" for i, name in enumerate(label)})
best = [ensemble(present(ep, s), vote(ep, s, present(ep, s))[2])[0] for ep in episodes for s in holdout[ep.root].values()]
print("holdout ensemble", f"{sum(p == who for p, who in zip(best, truth))}/{len(truth)}")
early = [(ep, span(r), set(names) - set(present(ep, span(r)))) for ep in episodes for r in rows[ep.root] if r["start"]]
unbarred = [(absent, ensemble(names, vote(ep, s, names)[2])[0]) for ep, s, absent in early if absent]
print("absent speaker picked ensemble", f"{sum(p in absent for absent, p in unbarred)}/{len(unbarred)}")
early = [(absent, vote(ep, s, names)[0]) for ep, s, absent in early if absent]
print("absent speaker picked", {name: f"{sum(p[i] in absent for absent, p in early)}/{len(early)}" for i, name in enumerate(label)})

columns = ["votes", "rank_sums", *(f"{kind}{i + 1}" for i in range(len(models)) for kind in ("pick", "margin")),
           *(f"score{i + 1}_{n}" for i in range(len(models)) for n in names)]
print("model columns", {i + 1: name for i, name in enumerate(label)})
for ep in episodes:
    out = ["\t".join(["id", "start", "end", "speaker", "status", *columns, "flags"])]
    counts = Counter()
    result = ep.path("rows_vote.tsv")
    previous = {line.split("\t")[0]: line for line in result.read_text(encoding="utf-8").splitlines()[1:]} if keep and result.exists() else {}
    for r in rows[ep.root]:
        old = previous.get(r["id"], "").split("\t")
        if r["start"] and r["id"] not in held[ep.root] and len(old) > 4 and old[1] and (float(old[1]), float(old[2])) == span(r):
            counts["kept"] += 1
            out.append(previous[r["id"]])
            continue
        if not r["start"]:
            counts["untimed"] += 1
            out.append("\t".join([r["id"], "", "", "", "untimed", *[""] * len(columns), r["flags"]]))
            continue
        s = span(r)
        picks, margins, scores = vote(ep, s, present(ep, s))
        leader, ranks, tied = ensemble(present(ep, s), scores)
        agree = picks.count(leader)
        status = "tie" if tied or (len(models) > 2 and len(set(picks)) == len(models)) else "assigned"
        notes = [n for n, on in (("low_margin", np.mean(margins) < MARGIN), ("short", s[1] - s[0] < SHORT and "short" not in r["flags"])) if on]
        flags = ",".join(filter(None, [r["flags"], *notes]))
        counts[status] += 1
        detail = [*(x for p, g in zip(picks, margins) for x in (p, f"{g:.3f}")), *(f"{x:.3f}" for model in scores for x in model)]
        out.append("\t".join([r["id"], r["start"], r["end"], leader, status, f"{agree}/{len(models)}", " ".join(f"{n}:{v}" for n, v in ranks.items()), *detail, flags]))
    result.write_text("\n".join(out) + "\n", encoding="utf-8")
    print(ep.root.name, dict(counts))
