"""Classify every open unit against wider-context and separated-channel transcripts -> <episode>/build/span_match.tsv.

All Japanese is compared as OpenJTalk readings. For each context decode the parts explained by nearby cues are removed;
what remains is a residual. Classes, in order of precedence:
  continuation  a touching cue plus the in-span words reads contiguously in two model families (a cut cue)
  residual    the same residual in two model families, and a timed word inside the span reads as part of it
  unplaced    the same residual in two families, nothing timed places it inside the span
  own_speech  a cue of the same speaker has aligned morae over most of the span
  carried     every timed word inside the span reads as part of a nearby cue
  exhausted   none of the above
Nothing is resolved here; classes only order the review. anime-whisper counts as the Whisper family.
usage: PYTHONPATH=<scripts> uv run --no-project --python 3.12 --with numpy --with pyopenjtalk-plus==0.4.1.post10 python3 span_match.py <episode_dir>
"""
import csv
import difflib
import json
import re
from collections import Counter
from functools import lru_cache

import pyopenjtalk

from fansub_lib import episode_from_argv
from resolve_evidence import FILLER, load_evidence, stem_text

CONTEXT = 2.25
EDGE = 0.2
SAME = 0.75
SHORTEST = 3
OWN = 0.6
TOUCH = 0.35
ANCHOR = 5

ep = episode_from_argv()
evidence = load_evidence(ep)
units = {(u["ids"][0] if len(u["ids"]) == 1 else f"{u['ids'][0]}-{u['ids'][-1][1:]}"): u for u in ep.read("units.json")}
cues = json.loads((ep.root / "cues.json").read_text(encoding="utf-8"))["cues"]
aligned = {t["id"]: t for t in json.loads((ep.path("mora-work") / "results/final/morae.json").read_text(encoding="utf-8"))["turns"]}
with ep.path("unresolved.tsv").open(encoding="utf-8") as f:
    open_rows = list(csv.DictReader(f, delimiter="\t", quoting=csv.QUOTE_NONE))


@lru_cache(maxsize=None)
def reading(text):
    kana = pyopenjtalk.g2p(text, kana=True) if text.strip() else ""
    return re.sub(r"[^ァ-ヺ]", "", kana)


def residuals(text, near):
    heard = reading(text)
    used = [False] * len(heard)
    for cue in near:
        said = reading(cue["source"])
        for block in difflib.SequenceMatcher(None, heard, said, autojunk=False).get_matching_blocks():
            if block.size >= min(SHORTEST, max(len(said), 1)):
                used[block.a:block.a + block.size] = [True] * block.size
    return [m for m in "".join(" " if u else c for c, u in zip(heard, used)).split() if len(m) >= SHORTEST]


def shared(a, b):
    block = difflib.SequenceMatcher(None, a, b, autojunk=False).find_longest_match()
    return a[block.a:block.a + block.size] if block.size >= max(SHORTEST, round(SAME * min(len(a), len(b)))) else ""


def continuations(a, b, timed, decodes, near):
    """(cue id, side, fragment) where a nearby cue plus the in-span words reads contiguously in two model families."""
    found = []
    for c in near:
        side = "tail" if -TOUCH <= a - c["end"] <= TOUCH else "head" if -TOUCH <= c["start"] - b <= TOUCH else ""
        if not side:
            continue
        said = reading(c["source"])
        for piece in dict.fromkeys(reading(t) for t in timed):
            joined = said[-ANCHOR:] + piece if side == "tail" else piece + said[:ANCHOR]
            families = {family for family, text in decodes if text and joined in reading(text)}
            if len(families) > 1 and piece not in said:
                found.append(f"{c['id']}:{side}:{piece}:{'+'.join(sorted(families))}")
    return found


rows, counts = [], Counter()
for row in open_rows:
    key, a, b = row["id"], float(row["start"]), float(row["end"])
    unit = units[key]
    near = [c for c in cues if c["start"] < b + CONTEXT and a - CONTEXT < c["end"]]
    lookup = lambda name: evidence[name].get(key) or evidence[name].get(unit["ids"][0]) or {}
    wide = "".join(w["word"] for w in evidence["words"]["large"] if a - 2 <= (w["start"] + w["end"]) / 2 <= b + 2)
    channels = [c for c in evidence["stems"] if c["start"] <= a + 0.3 and b - 0.3 <= c["end"]]
    decodes = [("whisper", wide), ("whisper", evidence["anime"].get(f"context/{key}", "")), ("parakeet", lookup("parakeet").get("context", "")),
               ("qwen", lookup("qwen").get("context", "")), ("reazon", lookup("reazon").get("context", ""))]
    extra = evidence["extra"].get(unit["ids"][0], {})
    decodes += [("whisper" if n in ("large", "anime") else n, extra.get(f"extra_{n}_ctx", "")) for n in ("large", "anime", "parakeet", "qwen", "reazon")]
    for c in channels:
        decodes += [("qwen", c["qwen"]), ("whisper", evidence["anime"].get(f"stem/{c['region']}:{c['channel']}", "")),
                    ("parakeet", "".join(w["word"] for w in c["words"]))]
    left = [(family, piece) for family, text in decodes if text and not any(f in text for f in FILLER) for piece in residuals(text, near)]
    timed = ["".join(w["word"] for w in evidence["words"][n] if a - EDGE <= (w["start"] + w["end"]) / 2 <= b + EDGE) for n in ("large", "turbo")]
    timed += [stem_text(c, a, b) for c in channels]
    timed = [t for t in dict.fromkeys(timed) if reading(t)]
    agreed = {}
    for i, (fa, x) in enumerate(left):
        for fb, y in left[i + 1:]:
            piece = shared(x, y) if fa != fb else ""
            if piece:
                agreed.setdefault(piece, set()).update((fa, fb))
    placed = [p for p in agreed if any(shared(reading(t), p) for t in timed)]
    cover = {}
    for c in near:
        if c["speaker"] == unit["speaker"] and c["id"] in aligned:
            inside = sum(max(0, min(m["end"], b) - max(m["start"], a)) for m in aligned[c["id"]]["morae"])
            cover[c["id"]] = inside / max(b - a, 0.05)
    own = max(cover, key=cover.get, default="")
    carriers = [c["id"] for c in near if timed and all(reading(t) in reading(c["source"]) for t in timed)]
    joins = continuations(a, b, timed, decodes, near)
    kind = "continuation" if joins else "residual" if placed else "unplaced" if agreed else "own_speech" if cover.get(own, 0) >= OWN else "carried" if carriers else "exhausted"
    best = max(placed or agreed, key=lambda p: (len(agreed[p]), len(p)), default="")
    counts[kind] += 1
    rows.append("\t".join(str(v) for v in (
        key, ep.code[unit["speaker"]], f"{a:.2f}", f"{b - a:.2f}", row["overlap"], kind, best, ",".join(sorted(agreed.get(best, ()))),
        f"{own}:{cover.get(own, 0):.2f}" if own else "", ",".join(carriers), " / ".join(timed), " ; ".join(joins),
        " | ".join(f"{family}:{text}" for family, text in decodes if text), " / ".join(f"{c['id']}[{ep.code[c['speaker']]} {c['start'] - a:+.1f}..{c['end'] - a:+.1f}] {c['source']}" for c in near))))
ep.path("span_match.tsv").write_text("\n".join(["id\tspk\tstart\tdur\toverlap\tclass\tresidual\tfamilies\town_cue\tcarriers\ttimed\tcontinuation\tdecodes\tcues_around", *rows]) + "\n", encoding="utf-8")
print(dict(counts), "of", len(open_rows))
