"""Label uncaptioned dialogue lines with a classifier trained on caption-confirmed lines.

Ground truth = build/speaker_stats.json decisions whose `why` is "caption" (the video's own
speaker-coloured captions repeat the line). Features = speaker_bench.py embeddings of the models
named with --models (concatenated). For each C in --C (default 0.3,1,3,10) a class-balanced
logistic regression is scored by leave-one-out accuracy on the ground truth; the best C labels
every main line that is neither caption-confirmed nor `Both`. A speaker with `first_seen` (seconds) in
episode.json `speakers` is never assigned to a line that starts before it. Prints the accuracy table and the
lines whose speaker changes; --apply writes them into cues.json. Writes build/speaker_classify.json
(accuracy per C, per-line speaker and probability) so everybody can see which lines are guesses.
usage: uv run --no-project --with numpy --with scikit-learn python3 speaker_classify.py <episode_dir> --models=a,b [--C=1] [--apply]
"""
import json
import sys
from collections import Counter

import numpy as np
from sklearn.linear_model import LogisticRegression

from fansub_lib import episode_from_argv

ep = episode_from_argv()
arg = {a.split("=", 1)[0]: a.split("=", 1)[1] for a in sys.argv[2:] if "=" in a}
models = arg["--models"].split(",")
grid = [float(c) for c in arg.get("--C", "0.3,1,3,10").split(",")]
decisions = ep.read("speaker_stats.json")["decisions"]
truth = {d["id"]: d["new"] for d in decisions if d["why"] == "caption"}
emb = [np.load(ep.path(f"speaker_emb_{m}.npz")) for m in models]


def x(k):
    return np.concatenate([e[k] for e in emb])


def fit(labels, c):
    ks = sorted(labels)
    return LogisticRegression(C=c, max_iter=3000, class_weight="balanced").fit([x(k) for k in ks], [labels[k] for k in ks])


def loo(c):
    return sum(fit({k: v for k, v in truth.items() if k != t}, c).predict([x(t)])[0] == truth[t] for t in truth) / len(truth)


scores = {c: round(loo(c), 3) for c in grid}
best = max(grid, key=lambda c: (scores[c], -abs(c - 1)))
model = fit(truth, best)
first_seen = np.array([ep.cfg["speakers"].get(str(k), {}).get("first_seen", 0) for k in model.classes_])
doc = json.loads((ep.root / "cues.json").read_text(encoding="utf-8"))
lines, changed = {}, []
for c in doc["cues"]:
    if c["role"] != "main" or c["id"] in truth or c["speaker"] == "Both":
        continue
    p = model.predict_proba([x(c["id"])])[0] * (first_seen <= c["start"])
    new = str(model.classes_[p.argmax()])
    lines[c["id"]] = {"speaker": new, "p": round(float(p.max()), 3), "was": c["speaker"]}
    if new != c["speaker"]:
        changed.append(c["id"])
        c["speaker"] = new
ep.write("speaker_classify.json", {"models": models, "leave_one_out_accuracy": scores, "C": best, "caption_confirmed": len(truth), "lines": lines})
print("leave-one-out accuracy by C:", scores, "-> C", best)
print("caption-confirmed", len(truth), "; classified", len(lines), "; changed", len(changed), changed[:30])
print(dict(Counter(c["speaker"] for c in doc["cues"] if c["role"] == "main")))
if "--apply" in sys.argv:
    (ep.root / "cues.json").write_text(json.dumps(doc, ensure_ascii=False, indent=2), encoding="utf-8")
