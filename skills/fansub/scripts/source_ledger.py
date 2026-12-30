"""Source-first coverage ledger over the whole recording -> <episode>/build/ledger/{ledger.tsv,cue_support.tsv,events.tsv,summary.json}.

Rows partition 0-EOF by acoustic state from activity.npz (two voices, speech, sound, quiet). Each row lists what every
text path puts there (full-run Whisper words, context_asr.py words from the window that holds them centrally, a
reference transcript, platform captions), the cues whose voice span covers it, the per-voice opinions for two-voice
stretches, and every open flag. events.tsv groups the ASR words no cue carries and says how many text paths have them.
cue_support.tsv says which paths carry each cue's words; captions alone never support
a cue. Reading-normalised text matching is evidence about words, not proof that a sound was heard.
usage: run.sh source_ledger.py <episode_dir> <reference.json> <captions.json3>
"""
import csv
import difflib
import json
import sys
from collections import Counter

import fugashi
import numpy as np

from fansub_lib import episode_from_argv, kana, norm

ep = episode_from_argv()
folder = ep.path("ledger")
tagger = fugashi.Tagger()
cache = {}


def reading(text):
    if text not in cache:
        cache[text] = norm(kana("".join(getattr(w.feature, "kana", None) or w.surface for w in tagger(text))))
    return cache[text]


def support(want, have):
    if not want or not have:
        return 0.0
    if want in have:
        return 1.0
    return sum(b.size for b in difflib.SequenceMatcher(None, want, have, autojunk=False).get_matching_blocks() if b.size >= 2) / len(want)


activity = np.load(folder / "activity.npz")
duration = float(activity["duration"])
speech_voices = activity["voices"]
speech = (speech_voices > 0) | (activity["silero"] > 0.5)
state = np.where(activity["voices"] == 2, 3, np.where(speech, 2, np.where(activity["energy"] > activity["floor"] + 12, 1, 0)))
NAMES = {0: "quiet", 1: "sound", 2: "speech", 3: "two voices"}
runs = []
for i, s in enumerate(state):
    if runs and runs[-1][2] == s:
        runs[-1][1] = i + 1
    else:
        runs.append([i, i + 1, int(s)])
merged = []
for a, b, s in runs:
    short = b - a < (15 if s == 3 else 20)
    if merged and (short or merged[-1][2] == s):
        merged[-1][1] = b
    else:
        merged.append([a, b, s])
spans = [(a / 100, min(b / 100, duration), NAMES[s]) for a, b, s in merged]
spans[-1] = (spans[-1][0], duration, spans[-1][2])

full = [(w["start"], w["end"], w["word"].strip()) for s in json.loads(ep.words.read_text(encoding="utf-8"))["segments"] for w in s["words"] if w["word"].strip()]
doc = json.loads((folder / "context_asr.json").read_text(encoding="utf-8"))
windows = sorted(doc["windows"], key=lambda w: w["start"])
context = []
for i, w in enumerate(windows):
    lo = 0.0 if i == 0 else w["start"] + 2
    hi = duration + 1 if i == len(windows) - 1 else windows[i + 1]["start"] + 2
    context += [(x["start"], x["end"], x["word"]) for s in w["segments"] for x in s["words"] if x["word"] and lo <= (x["start"] + x["end"]) / 2 < hi]
reference = [(s["start"], s["end"], s["text"]) for s in json.loads(open(sys.argv[2], encoding="utf-8").read())]
captions, tags = [], []
for e in json.loads(open(sys.argv[3], encoding="utf-8").read())["events"]:
    for g in e.get("segs", []):
        text = g["utf8"].strip()
        if text:
            t = (e["tStartMs"] + g.get("tOffsetMs", 0)) / 1000
            (tags if text.startswith("[") else captions).append((t, t, text))

cues = json.loads((ep.root / "cues.json").read_text(encoding="utf-8"))["cues"]
timing = {c["id"]: c for c in json.loads(ep.path("timing_report.json").read_text(encoding="utf-8"))["cues"]}
voice = {c["id"]: (timing[c["id"]]["speech_start"], timing[c["id"]]["speech_end"]) for c in cues if c["id"] in timing}
who = {c["id"]: set(c.get("voices") or [c["speaker"]]) for c in cues}
overlaps = json.loads((folder / "overlap_voices.json").read_text(encoding="utf-8"))
mid = lambda w: (w[0] + w[1]) / 2


def stream(words, tokens):
    """Characters of a run of ASR words, each owned by the words it came from: surface text, or the reading of the joined text."""
    if not tokens:
        return [({i}, ch) for i, w in enumerate(words) for ch in norm(kana(w[2]))]
    edges = np.cumsum([0] + [len(w[2]) for w in words])
    out, at = [], 0
    for token in tagger("".join(w[2] for w in words)):
        a = "".join(w[2] for w in words).find(token.surface, at)
        at = a + len(token.surface)
        owners = {i for i in range(len(words)) if edges[i] < at and a < edges[i + 1]}
        out += [(owners, ch) for ch in norm(kana(getattr(token.feature, "kana", None) or token.surface))]
    return out


def linked(words):
    """Indices of the words whose characters (surface or reading) line up with a cue spoken at that time."""
    seen = set()
    for tokens, shape in ((False, lambda t: norm(kana(t))), (True, reading)):
        total, hit = [set() for _ in words], [set() for _ in words]
        for c in cues:
            if c["id"] not in voice:
                continue
            s, e = voice[c["id"]]
            near = [i for i, w in enumerate(words) if s - 1.0 <= mid(w) <= e + 1.0]
            chars, want = stream([words[i] for i in near], tokens), shape(c["source"])
            keys = [(tuple(sorted(near[j] for j in owners)), k) for k, (owners, _) in enumerate(chars)]
            for owners, k in keys:
                for i in owners:
                    total[i].add((c["id"], k))
            for block in difflib.SequenceMatcher(None, want, "".join(ch for _, ch in chars), autojunk=False).get_matching_blocks():
                if block.size and block.size >= min(2, len(want)):
                    for owners, k in keys[block.b:block.b + block.size]:
                        for i in owners:
                            hit[i].add((c["id"], k))
        for i, w in enumerate(words):
            per_cue = Counter(key[0] for key in total[i])
            if not norm(w[2]) or any(sum(key[0] == c for key in hit[i]) * 2 >= n for c, n in per_cue.items()):
                seen.add(i)
    return seen


unmatched = {}
for name, words in (("full", full), ("context", context)):
    kept = linked(words)
    unmatched[name] = [w for i, w in enumerate(words) if i not in kept]
rows, totals, flags_count = [], {}, {}
for a, b, kind in spans:
    inside = lambda words: [w for w in words if a <= mid(w) < b]
    active = [i for i, (s, e) in voice.items() if min(e, b) - max(s, a) >= min(0.1, (b - a) / 2)]
    speakers = set().union(*(who[i] for i in active), set())
    songs = [c for c in cues if c["id"] in active and c.get("kind") == "song"]
    both = [o for o in overlaps if min(o["end"], b) - max(o["start"], a) > 0.05]
    opinions = " | ".join(f"{o['start']}-{o['end']}: " + (" + ".join(v["speaker"] or f"unidentified (solo {v['solo_seconds']} s)" for v in o["voices"]) or o.get("note", "-")) for o in both)
    f, c, h = inside(full), inside(context), [s for s in reference if a <= mid(s) < b]
    caption, sound_tags = inside(captions), [t for t in tags if a <= t[0] < b]
    flags = []
    if kind in ("speech", "two voices") and not active:
        flags.append("speech without cue" if f or c else "speech without cue, no ASR words: unclear")
    if kind == "two voices" and b - a >= 0.2 and not songs:
        if len(speakers) < 2:
            flags.append("second voice without its own cue")
        named = {v["speaker"] for o in both for v in o["voices"] if v["speaker"]}
        if len(speakers) >= 1 and named - speakers:
            flags.append("voice opinion not on any cue: " + "+".join(sorted(named - speakers)))
        if any(not v["speaker"] for o in both for v in o["voices"]) or any(not o["voices"] for o in both):
            flags.append("a voice unidentified: unclear")
    if kind == "sound" and not songs and not active:
        flags.append("sound without speech model support: unclear (laughter, ad-lib, effect or music)")
    if kind == "quiet" and (f or c) and not active:
        flags.append("ASR words where no activity detected")
    lost = [f"{name}:{w[2]}@{w[0]:.2f}" for name, words in unmatched.items() for w in inside(words)]
    if lost:
        flags.append("unmatched ASR words")
    totals[kind] = totals.get(kind, 0) + b - a
    for flag in flags:
        key = flag.split(":")[0]
        entry = flags_count.setdefault(key, [0, 0.0])
        entry[0] += 1
        entry[1] += b - a
    rows.append([f"{a:.2f}", f"{b:.2f}", kind, " ".join(active) or "-", "+".join(sorted(speakers)) or "-", "".join(w[2] for w in f) or "-", "".join(w[2] for w in c) or "-",
                 " ".join(s[2] for s in h) or "-", "".join(w[2] for w in caption) or "-", " ".join(t[2] for t in sound_tags) or "-", opinions or "-", " ".join(lost) or "-", "; ".join(flags) or "-"])
assert rows[0][0] == "0.00" and all(x[1] == y[0] for x, y in zip(rows, rows[1:])) and abs(float(rows[-1][1]) - duration) < 0.011
head = ["start", "end", "activity", "cues", "cue_speakers", "full_asr", "context_asr", "reference", "platform_caption", "caption_sound_tags", "two_voice_opinions", "unmatched_asr_words", "flags"]
(folder / "ledger.tsv").write_text("".join("\t".join(r) + "\n" for r in [head, *rows]), encoding="utf-8")

table, classes = [["id", "start", "end", "speaker", "jp", "full", "context", "reference", "platform_caption", "speech_activity", "support"]], {}
for cue in cues:
    if cue.get("kind") == "song" or cue["id"] not in voice:
        continue
    s, e = voice[cue["id"]]
    want = reading(cue["source"])
    pad = 0.5 if len(want) <= 4 else 1.0
    near = lambda words: reading("".join(w[2] for w in words if s - pad <= mid(w) <= e + pad))
    scores = {name: support(want, near(words)) for name, words in (("full", full), ("context", context))}
    scores["reference"] = support(want, reading("".join(w[2] for w in reference if w[0] < e + pad and w[1] > s - pad)))
    scores["caption"] = support(want, reading("".join(w[2] for w in captions if s - 6 <= w[0] <= e + 1)))
    frames = slice(int(s * 100), max(int(s * 100) + 1, int(e * 100)))
    heard = float(speech[frames].mean())
    paths = [name for name in ("full", "context", "reference") if scores[name] >= 0.6]
    label = f"{len(paths)} ASR paths" if paths else "caption only" if scores["caption"] >= 0.6 else "no text path carries it"
    if heard < 0.2:
        label += "; little speech activity under cue"
    classes[label] = classes.get(label, 0) + 1
    table.append([cue["id"], f"{s}", f"{e}", cue["speaker"], cue["source"], *(f"{scores[k]:.2f}" for k in ("full", "context", "reference", "caption")), f"{heard:.2f}", label])
(folder / "cue_support.tsv").write_text("".join("\t".join(r) + "\n" for r in table), encoding="utf-8")
clusters = []
for w in sorted((*w, name) for name, words in unmatched.items() for w in words):
    if clusters and w[0] - clusters[-1][0] < 0.6:
        clusters[-1][0] = max(clusters[-1][0], w[1])
        clusters[-1][1].append(w)
    else:
        clusters.append([w[1], [w]])
events, kinds = [["start", "end", "two_voices", "full_unmatched", "context_unmatched", "cues_nearby", "paths_carrying", "class"]], Counter()
for end, words in clusters:
    start = words[0][0]
    heard = {name: "".join(w[2] for w in words if w[3] == name) for name in ("full", "context")}
    want = max((reading(t) for t in heard.values()), key=len)
    if not want:
        continue
    near = [c for c in cues if c["id"] in voice and voice[c["id"]][0] < end + 4 and voice[c["id"]][1] > start - 4]
    window = lambda path, lo, hi: reading("".join(w[2] for w in path if lo <= mid(w) <= hi))
    paths = [name for name, text in (("full", window(full, start - 1, end + 1)), ("context", window(context, start - 1, end + 1)),
                                     ("reference", reading("".join(h[2] for h in reference if h[0] < end + 1 and h[1] > start - 1))),
                                     ("caption", window(captions, start - 6, end + 1))) if support(want, text) >= 0.6]
    if len(want) <= 2:
        label = "fragment or interjection"
    elif max(support(want, reading(c["source"])) for c in near or [{"source": ""}]) >= 0.8 or support(want, reading("".join(c["source"] for c in near))) >= 0.8:
        label = "words present in a nearby cue (timing or spelling)"
    elif len(paths) >= 2:
        label = "not in any nearby cue, two or more text paths"
    else:
        label = "not in any nearby cue, one text path: unclear"
    kinds[label] += 1
    events.append([f"{start:.2f}", f"{end:.2f}", str(int(speech_voices[int(start * 100):int(end * 100) + 1].max() == 2)), heard["full"] or "-", heard["context"] or "-",
                   " ".join(c["id"] for c in near) or "-", "+".join(paths) or "-", label])
(folder / "events.tsv").write_text("".join("\t".join(r) + "\n" for r in events), encoding="utf-8")
summary = {"duration": round(duration, 3), "rows": len(rows), "contiguous_0_to_eof": True, "seconds_by_activity": {k: round(v, 1) for k, v in totals.items()},
           "flags_rows_seconds": {k: [v[0], round(v[1], 1)] for k, v in sorted(flags_count.items())},
           "asr_words": {"full": len(full), "context": len(context)}, "unmatched_asr_words": {k: len(v) for k, v in unmatched.items()},
           "two_voice_stretches": len(overlaps), "two_voice_voices": sum(len(o["voices"]) for o in overlaps), "two_voice_voices_identified": sum(bool(v["speaker"]) for o in overlaps for v in o["voices"]),
           "speech_cues": len(table) - 1, "cue_support": classes, "unmatched_events": dict(kinds)}
(folder / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=1), encoding="utf-8")
print(ep.root.name, json.dumps(summary, ensure_ascii=False))
