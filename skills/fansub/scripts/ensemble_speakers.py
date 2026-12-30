"""Cross-check speakers with several sherpa-onnx embedding models and vote.

Embeds every caption-truth span, configured anchor, reference-episode caption line and current review row
with each model in <episode>/build/models/*.onnx (cached per model in build/speakers/emb-<model>.npz).
Each model gets a held-out logistic-regression benchmark on build/speakers/bench_truth.tsv; models whose
held-out accuracy reaches MIN_ACC vote on every review row. A row is `agree` when every voting model picks
the same speaker with margin >= MARGIN; otherwise it is `split`.
`speakers.<name>.bench: false` keeps that speaker's anchors out of the training data.
Writes build/speakers/ensemble-v1.{json,tsv}; with --self-train, the v1 `agree` rows join the training
labels (still held out around each truth span) and the output is ensemble-v2.{json,tsv}.
usage: uv run --no-project --with sherpa-onnx --with numpy --with scikit-learn --with torch --with torchaudio --with scipy python3 ensemble_speakers.py <episode_dir> [threads]
"""
import csv
import json
import sys
from collections import Counter
from pathlib import Path

import numpy as np
import sherpa_onnx

from cached_speaker_bench import fit, normalise
from fansub_lib import WORKSPACE, Episode, episode_from_argv, load_audio

SR = 16000
MIN_ACC = 0.85
MARGIN = 0.15


def spans(ep, ref):
    ref_cues = {c["id"]: c for c in json.loads((ref.root / "cues.json").read_text())["cues"]}
    reference = [(ref_cues[d["id"]]["start"], ref_cues[d["id"]]["end"], d["new"])
                 for d in ref.read("speaker_stats.json")["decisions"]
                 if d["why"] == "caption" and d["new"] in ep.cfg["speakers"]]
    truth = []
    for line in ep.path("speakers/bench_truth.tsv").read_text().splitlines():
        key, a, b, name = line.split("\t")
        truth.append((key, float(a), float(b), name))
    anchors = [(float(a), float(b), name) for name, s in ep.cfg["speakers"].items()
               if s.get("bench", True) for a, b in s["anchor"]]
    rows = []
    for path in sorted(ep.path("review").glob("part-*.tsv")):
        for r in csv.DictReader(path.open(), delimiter="\t"):
            if r["spk"] != "-":
                rows.append((r["id"], float(r["start"]), float(r["end"]), r["spk"]))
    return reference, truth, anchors, rows


def redimnet_embedder(spec, threads):
    import torch
    torch.set_num_threads(threads)
    name, dataset, train_type = spec.split(":")
    net = torch.hub.load("IDRnD/ReDimNet", "ReDimNet", model_name=name, train_type=train_type,
                         dataset=dataset, trust_repo=True).eval()

    def embed(wav, a, b):
        seg = torch.from_numpy(wav[int(max(0.0, a) * SR):int(max(b, a + .6) * SR)].astype(np.float32))[None]
        with torch.no_grad():
            return normalise(net(seg)[0].numpy())
    return embed


def embedder(model, threads):
    if isinstance(model, str):
        return redimnet_embedder(model, threads)
    ext = sherpa_onnx.SpeakerEmbeddingExtractor(
        sherpa_onnx.SpeakerEmbeddingExtractorConfig(model=str(model), num_threads=threads))

    def embed(wav, a, b):
        st = ext.create_stream()
        st.accept_waveform(SR, wav[int(max(0.0, a) * SR):int(max(b, a + .6) * SR)].astype(np.float32))
        st.input_finished()
        return normalise(np.array(ext.compute(st)))
    return embed


def model_name(model):
    return model.stem if isinstance(model, Path) else "redimnet-" + model.replace(":", "-").replace("+", "")


def model_list(ep):
    models = sorted(ep.path("models").glob("*.onnx"))
    listed = ep.path("models/redimnet.txt")
    if listed.exists():
        models += [s for s in listed.read_text().split() if s]
    return models


def embed_all(ep, model, threads, wavs, reference, truth, anchors, rows):
    cache_path = ep.path(f"speakers/emb-{model_name(model)}.npz")
    cache = dict(np.load(cache_path)) if cache_path.exists() else {}
    embed = embedder(model, threads)
    wanted = [("ref", a, b) for a, b, _ in reference]
    wanted += [("ep", a, b) for _, a, b, _ in truth] + [("ep", a, b) for a, b, _ in anchors]
    wanted += [("ep", a, b) for _, a, b, _ in rows]
    for src, a, b in wanted:
        key = f"{src}:{a:.3f}:{b:.3f}"
        if key not in cache:
            cache[key] = embed(wavs[src], a, b)
    np.savez(cache_path, **cache)
    return lambda src, a, b: cache[f"{src}:{a:.3f}:{b:.3f}"]


def confident(ep):
    path = ep.path("speakers/ensemble-v1.json")
    if "--self-train" not in sys.argv or not path.exists():
        return set()
    return {(r["speaker"], r["start"], r["end"]) for r in json.loads(path.read_text())["rows"].values()
            if r["status"] == "agree"}


def training_set(get, reference, truth, anchors, extra=frozenset()):
    rows = [(get("ref", a, b), name, None) for a, b, name in reference]
    labelled = {(name, a, b) for _, a, b, name in truth} | {(name, a, b) for a, b, name in anchors} | set(extra)
    rows += [(get("ep", a, b), name, (a, b)) for name, a, b in sorted(labelled)]
    return rows


def evaluate(training, get, truth):
    whole = slice(None)
    best = None
    for c in (.3, 1.0, 3.0):
        hits = sum(fit(training, whole, c, (a, b)).predict([get("ep", a, b)])[0] == name
                   for _, a, b, name in truth)
        if best is None or hits > best[1]:
            best = (c, hits)
    return best


def main():
    ep = episode_from_argv()
    threads = int(sys.argv[2]) if len(sys.argv) > 2 and sys.argv[2].isdigit() else 2
    extra = confident(ep)
    stem = "ensemble-v2" if extra else "ensemble-v1"
    ref = Episode(WORKSPACE / ep.cfg["voice"]["reference"])
    wavs = {"ep": load_audio(ep, SR), "ref": load_audio(ref, SR)}
    reference, truth, anchors, rows = spans(ep, ref)
    models, votes, getters = {}, {}, {}

    def vote(name, get):
        training = training_set(get, reference, truth, anchors, extra)
        c, hits = evaluate(training, get, truth)
        models[name] = {"C": c, "correct": hits, "total": len(truth), "votes": hits / len(truth) >= MIN_ACC}
        print(name, c, f"{hits}/{len(truth)}", flush=True)
        if not models[name]["votes"]:
            return
        clf = fit(training, slice(None), c)
        for key, a, b, _ in rows:
            p = clf.predict_proba([get("ep", a, b)])[0]
            order = np.argsort(p)[::-1]
            votes.setdefault(key, {})[name] = (str(clf.classes_[order[0]]), float(p[order[0]] - p[order[1]]))

    for model in model_list(ep):
        name = model_name(model)
        getters[name] = embed_all(ep, model, threads, wavs, reference, truth, anchors, rows)
        vote(name, getters[name])
    strong = [g for n, g in getters.items() if models[n]["correct"] / len(truth) >= MIN_ACC - .05]
    vote("combined", lambda src, a, b: normalise(np.concatenate([g(src, a, b) for g in strong])))
    out = {}
    for key, a, b, current in rows:
        v = votes.get(key, {})
        tally = Counter(s for s, _ in v.values())
        top, count = tally.most_common(1)[0] if tally else ("", 0)
        agree = bool(v) and count == len(v) and min(m for _, m in v.values()) >= MARGIN
        out[key] = {"start": a, "end": b, "current": current, "speaker": top, "count": count, "voters": len(v),
                    "status": "agree" if agree else "split", "votes": v}
    ep.write(f"speakers/{stem}.json", {"min_acc": MIN_ACC, "margin": MARGIN, "models": models, "rows": out})
    with ep.path(f"speakers/{stem}.tsv").open("w") as f:
        f.write("id\tstart\tend\tcurrent\tspeaker\tvotes\tstatus\tdetail\n")
        for key, r in out.items():
            detail = " ".join(f"{m.split('_')[0]}:{s}:{g:.2f}" for m, (s, g) in r["votes"].items())
            f.write(f"{key}\t{r['start']:.3f}\t{r['end']:.3f}\t{r['current']}\t{r['speaker']}\t{r['count']}/{r['voters']}\t{r['status']}\t{detail}\n")
    stats = Counter(r["status"] for r in out.values())
    print("rows", len(out), dict(stats))


if __name__ == "__main__":
    main()
