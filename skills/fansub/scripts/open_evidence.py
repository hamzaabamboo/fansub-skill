"""Per-ID account of what was checked for every open unit, and every three-voice span.

<episode>/build/unresolved_evidence.tsv lists each open unit with the decodes that returned text, the separated channels
covering it and why those outputs do not settle it. <episode>/build/three_voice.tsv lists each span where the diarizer
hears three voices, with the cues, open units and two-channel separation outputs on it.
usage: run.sh open_evidence.py <episode_dir>   (after span_match.py)
"""
import csv
import json
from collections import Counter

import numpy as np

from fansub_lib import episode_from_argv
from resolve_evidence import candidates, load_evidence

ACTIVE = 0.5
SHORTEST = 0.2
WHY = {"continuation": "words read as part of a touching cue; a separate utterance is unproven",
       "residual": "two families place words in the span that nearby cues do not explain; reviewed as echo, fragment or speaker conflict",
       "unplaced": "two families agree on words outside every nearby cue but no timed word puts them in the span",
       "own_speech": "aligned morae of the same speaker's cue cover the span; forced alignment is not proof",
       "carried": "every timed word reads inside a nearby cue; the strict duplicate rule is not met",
       "exhausted": "no two families agree on words beyond the nearby cues"}

ep = episode_from_argv()
evidence = load_evidence(ep)
units = {(u["ids"][0] if len(u["ids"]) == 1 else f"{u['ids'][0]}-{u['ids'][-1][1:]}"): u for u in ep.read("units.json")}
cues = json.loads((ep.root / "cues.json").read_text(encoding="utf-8"))["cues"]


def table(name):
    with ep.path(name).open(encoding="utf-8") as f:
        return list(csv.DictReader(f, delimiter="\t", quoting=csv.QUOTE_NONE))


def covering(a, b):
    return [c for c in evidence["stems"] if c["start"] <= a + 0.3 and b - 0.3 <= c["end"]]


matched = {r["id"]: r for r in table("span_match.tsv")}
open_rows = table("unresolved.tsv")
stale = {r["id"] for r in open_rows} ^ set(matched)
if stale:
    raise SystemExit(f"span_match.tsv does not match unresolved.tsv, rerun span_match.py: {sorted(stale)[:8]}")
rows = ["id\tspeaker\tstart\tend\toverlap\tclass\twhy_open\tdecodes_with_text\tseparated_channels\tnearby_cues_matched"]
for row in open_rows:
    key, a, b = row["id"], float(row["start"]), float(row["end"])
    found, m = candidates(evidence, key, units[key]), matched[key]
    rows.append("\t".join((key, row["speaker"], row["start"], row["end"], row["overlap"], m["class"], WHY[m["class"]],
                           ",".join(n for n, text in found.items() if text),
                           ",".join(f"{c['region']}/{c['channel']}" for c in covering(a, b)) or "none covers the span",
                           m["continuation"] or m["carriers"] or m["own_cue"])))
ep.path("unresolved_evidence.tsv").write_text("\n".join(rows) + "\n", encoding="utf-8")

diar = np.load(ep.path("diar_probs.npz"))
three = (diar["probs"] > ACTIVE).sum(axis=1) >= 3
offset, hop = float(diar["offset"]), float(diar["hop"])
edges = np.flatnonzero(np.diff(np.r_[0, three.astype(np.int8), 0]))
spans = [(offset + i * hop, offset + j * hop) for i, j in zip(edges[::2], edges[1::2])]
cut = ep.cfg["cut"]
spans = [(float(a), float(b)) for a, b in spans if b - a >= SHORTEST - 1e-6 and cut["in"] <= a and b <= cut["out"]]
lines = ["start\tend\tcued_speakers\tcues\topen_units\tchannels"]
voices = Counter()
for a, b in spans:
    on = [c for c in cues if c["start"] < b and a < c["end"]]
    speakers = {v for c in on for v in c.get("voices") or [c["speaker"]]}
    waiting = [r["id"] for r in open_rows if float(r["start"]) < b and a < float(r["end"])]
    heard = [f"{c['region']}/{c['channel']}[{ep.code[c['speaker']]}] parakeet:{''.join(w['word'] for w in c['words'] if c['start'] <= w['start'] and a - 0.2 <= w['end'] and w['start'] <= b + 0.2)} qwen:{c['qwen']}"
             for c in evidence["stems"] if c["start"] < b and a < c["end"]]
    voices[len(speakers)] += 1
    lines.append("\t".join((f"{a:.2f}", f"{b:.2f}", "".join(sorted(ep.code[s] for s in speakers)),
                            " / ".join(f"{c['id']}[{ep.code[c['speaker']]}] {c['source']}" for c in on), ",".join(waiting), " | ".join(heard) or "no separation region")))
ep.path("three_voice.tsv").write_text("\n".join(lines) + "\n", encoding="utf-8")
print("open", len(open_rows), dict(Counter(matched[r["id"]]["class"] for r in open_rows)))
print("three-voice spans", len(spans), "by number of cued speakers", dict(sorted(voices.items())))
