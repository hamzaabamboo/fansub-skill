"""Benchmark cached speaker embeddings with overlapping source spans held out.

`speakers.<name>.bench: false` keeps that speaker's anchors out of the training data.
usage: uv run --no-project --with numpy --with scikit-learn python3 cached_speaker_bench.py <episode_dir>
"""
import csv
import json
import sys
from pathlib import Path

import numpy as np
from sklearn.linear_model import LogisticRegression

from fansub_lib import WORKSPACE, Episode, episode_from_argv


def normalise(v):
    return v / max(float(np.linalg.norm(v)), 1e-12)


def embedding(cache, episode, start, end):
    key = f"{episode.root.name}:{max(0.0, start):.3f}:{max(end, start + .6):.3f}"
    return cache[key]


def records(ep, ref, cache):
    cues = {c["id"]: c for c in json.loads((ref.root / "cues.json").read_text())["cues"]}
    training = []
    for d in ref.read("speaker_stats.json")["decisions"]:
        if d["why"] != "caption" or d["new"] not in ep.cfg["speakers"]:
            continue
        cue = cues[d["id"]]
        if cue["source"] != d["jp"]:
            raise ValueError(f"changed reference {d['id']}")
        training.append((embedding(cache, ref, cue["start"], cue["end"]), d["new"], None))
    truth = []
    for line in ep.path("speakers/bench_truth.tsv").read_text().splitlines():
        key, a, b, name = line.split("\t")
        a, b = float(a), float(b)
        e = embedding(cache, ep, a, b)
        truth.append((key, a, b, name, e))
    spans = {(name, a, b) for _, a, b, name, _ in truth}
    spans |= {(name, float(a), float(b)) for name, speaker in ep.cfg["speakers"].items()
              if speaker.get("bench", True) for a, b in speaker["anchor"]}
    for name, a, b in sorted(spans):
        training.append((embedding(cache, ep, a, b), name, (a, b)))
    return training, truth


def fit(training, part, c, held=None):
    rows = [(v, name) for v, name, span in training
            if held is None or span is None or span[1] <= held[0] or span[0] >= held[1]]
    x = [normalise(v[part]) for v, _ in rows]
    return LogisticRegression(C=c, max_iter=1500, class_weight="balanced").fit(x, [name for _, name in rows])


def benchmark(training, truth, parts):
    reports = []
    for name, part in parts.items():
        for c in (.3, 1.0, 3.0):
            predictions = []
            for key, a, b, speaker, e in truth:
                model = fit(training, part, c, (a, b))
                p = model.predict_proba([normalise(e[part])])[0]
                order = np.argsort(p)[::-1]
                predictions.append({"id": key, "actual": speaker, "predicted": str(model.classes_[order[0]]),
                                    "p": float(p[order[0]]), "margin": float(p[order[0]] - p[order[1]]),
                                    "duration": b - a})
            hits = sum(x["actual"] == x["predicted"] for x in predictions)
            report = {"model": name, "C": c, "correct": hits, "total": len(truth), "predictions": predictions}
            reports.append(report)
            print(name, c, f"{hits}/{len(truth)}", flush=True)
    return reports


def main():
    ep = episode_from_argv()
    ref = Episode(WORKSPACE / ep.cfg["voice"]["reference"])
    cache = dict(np.load(ep.path("speakers/embeddings.npz")))
    training, truth = records(ep, ref, cache)
    dimensions = truth[0][4].size
    count = len(ep.cfg["voice"]["models"])
    if dimensions % count:
        raise ValueError("embedding dimensions do not match configured models")
    width = dimensions // count
    parts = {name: slice(i * width, (i + 1) * width) for i, name in enumerate(ep.cfg["voice"]["models"])}
    parts["combined"] = slice(None)
    reports = benchmark(training, truth, parts)
    best = max(reports, key=lambda r: (r["correct"], -abs(r["C"] - 1)))
    part = parts[best["model"]]
    model = fit(training, part, best["C"])
    predictions, missing = {}, []
    for path in sorted(ep.path("review").glob("part-*.tsv")):
        for r in csv.DictReader(path.open(), delimiter="\t"):
            if r["spk"] == "-":
                continue
            try:
                e = embedding(cache, ep, float(r["start"]), float(r["end"]))
            except KeyError:
                missing.append(r["id"])
                continue
            p = model.predict_proba([normalise(e[part])])[0]
            order = np.argsort(p)[::-1]
            predictions[r["id"]] = {"current": r["spk"], "speaker": str(model.classes_[order[0]]),
                                     "scores": {str(k): float(v) for k, v in zip(model.classes_, p)},
                                     "margin": float(p[order[0]] - p[order[1]])}
    ep.write("speakers/cached-benchmark.json", {"protocol": "leave-one-out with every overlapping episode training span removed; previous episode caption references retained",
                                               "selection": "best leave-one-out accuracy; same-data model selection is not held-out final evaluation",
                                               "reports": reports, "best": {k: v for k, v in best.items() if k != "predictions"},
                                               "rows": predictions, "missing_cached_rows": missing})
    print("best", best["model"], best["C"], best["correct"], "/", best["total"], "rows", len(predictions), "missing", missing)


if __name__ == "__main__":
    main()
