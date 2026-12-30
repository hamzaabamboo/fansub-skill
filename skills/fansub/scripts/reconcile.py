"""Source speech and overlap ledger against the final cues -> <episode>/build/ledger.tsv.

Voice activity is the diarization voice count per frame (build/diar_probs.npz, probability > ACTIVE); covered voices are
the distinct cue speakers whose speech span includes the frame (PAD s tolerance). Every stretch of at least MIN_S where
fewer voices are covered than heard is one row: `missing` (no cue at all) or `second_voice` (a simultaneous voice
without its own cue), with the overlapping unresolved units. Counts are machine evidence, not listening.
usage: run.sh reconcile.py <episode_dir>
"""
import csv
import json

import numpy as np

from fansub_lib import episode_from_argv

ACTIVE = 0.5
MIN_S = 0.3
PAD = 0.15

ep = episode_from_argv()
z = np.load(ep.path("diar_probs.npz"))
probs, offset, hop = z["probs"], float(z["offset"]), float(z["hop"])
cut = ep.cfg["cut"]
heard = (probs > ACTIVE).sum(axis=1)
cues = json.loads((ep.root / "cues.json").read_text(encoding="utf-8"))["cues"]
speakers = ep.speakers
covered = np.zeros((len(heard), len(speakers)), bool)
for c in cues:
    i, j = max(0, int((c["start"] - PAD - offset) / hop)), int(np.ceil((c["end"] + PAD - offset) / hop))
    for v in c.get("voices") or [c["speaker"]]:
        covered[i:j, speakers.index(v)] = True
shown = covered.sum(axis=1)
with ep.path("unresolved.tsv").open(encoding="utf-8") as f:
    unresolved = list(csv.DictReader(f, delimiter="\t", quoting=csv.QUOTE_NONE))
rows = ["id\tstart\tend\tkind\theard\tshown\tunresolved"]
inside = (np.arange(len(heard)) * hop + offset >= cut["in"]) & (np.arange(len(heard)) * hop + offset < cut["out"])
totals = {}
for kind, mask in (("missing", (heard >= 1) & (shown == 0) & inside), ("second_voice", (heard >= 2) & (shown >= 1) & (shown < heard) & inside)):
    edges = np.flatnonzero(np.diff(np.concatenate([[0], mask.astype(np.int8), [0]])))
    for i, j in zip(edges[::2], edges[1::2]):
        if (j - i) * hop < MIN_S:
            continue
        a, b = offset + i * hop, offset + j * hop
        near = [r["id"] for r in unresolved if float(r["start"]) < b and a < float(r["end"])]
        rows.append(f"L{len(rows):04d}\t{a:.2f}\t{b:.2f}\t{kind}\t{int(heard[i:j].max())}\t{int(shown[i:j].min())}\t{','.join(near)}")
        t = totals.setdefault(kind, [0, 0.0, 0])
        t[0] += 1
        t[1] = round(t[1] + b - a, 1)
        t[2] += bool(near)
ep.path("ledger.tsv").write_text("\n".join(rows) + "\n", encoding="utf-8")
voice_s = float((heard * inside).sum() * hop)
shown_s = float((np.minimum(heard, shown) * inside).sum() * hop)
print(json.dumps({"heard_voice_s": round(voice_s, 1), "covered_voice_s": round(shown_s, 1), "coverage": round(shown_s / voice_s, 4),
                  "rows": {k: {"count": v[0], "seconds": v[1], "with_unresolved": v[2]} for k, v in totals.items()}}))
