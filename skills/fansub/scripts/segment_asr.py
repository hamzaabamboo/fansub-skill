"""Split Whisper words into review lines at pauses and sustained speaker changes.

Reads build/words_spk.json, writes build/asr_segments.json and build/review.txt.
review.txt row: id start-end CODE [per-word codes, lowercase = weak] word|word|...
(CODE = speaker `code` in episode.json, default its first letter; codes must be distinct letters.)
If build/telop_speakers.json exists (telop_colours.py), rows end with `tel:<code><hits>/<frames>`.
usage: segment_asr.py <episode_dir>
"""
import fugashi

from fansub_lib import apply_glossary, episode_from_argv

PAUSE = 0.35
MAX_CHARS = 26
MIN_RUN = 0.6
WEAK = 0.05

ep = episode_from_argv()
words = sorted(ep.read("words_spk.json")["words"], key=lambda w: w["s"])
spk = [s for s in ep.speakers if s in words[0]["score"]]
for i, w in enumerate(words):
    win = words[max(0, i - 2):i + 3]
    med = {k: sorted(x["score"][k] for x in win)[len(win) // 2] for k in spk}
    ranked = sorted(spk, key=lambda k: -med[k])
    w["lab"] = ranked[0]
    w["margin"] = med[ranked[0]] - (med[ranked[1]] if len(ranked) > 1 else 0)

runs = []
for w in words:
    if runs and runs[-1]["lab"] == w["lab"] and w["s"] - runs[-1]["w"][-1]["e"] < PAUSE:
        runs[-1]["w"].append(w)
    else:
        runs.append({"lab": w["lab"], "w": [w]})
changed = True
while changed and len(runs) > 1:
    changed = False
    for i, r in enumerate(runs):
        dur = r["w"][-1]["e"] - r["w"][0]["s"]
        prev_gap = r["w"][0]["s"] - runs[i - 1]["w"][-1]["e"] if i else 9
        next_gap = runs[i + 1]["w"][0]["s"] - r["w"][-1]["e"] if i + 1 < len(runs) else 9
        if dur < MIN_RUN and (prev_gap < PAUSE or next_gap < PAUSE):
            j = i - 1 if (i and (i + 1 >= len(runs) or prev_gap <= next_gap)) else i + 1
            runs[j]["w"] = sorted(runs[j]["w"] + r["w"], key=lambda w: w["s"])
            runs.pop(i)
            changed = True
            break

tagger = fugashi.Tagger()


def boundaries(ws):
    ok, pos = set(), 0
    for t in tagger("".join(w["w"] for w in ws)):
        pos += len(t.surface)
        if t.feature.pos1 in ("助詞", "助動詞", "補助記号") or t.surface in ("ね", "よ", "さ"):
            ok.add(pos)
    cum, out = 0, []
    for k, w in enumerate(ws[:-1]):
        cum += len(w["w"])
        if cum in ok:
            out.append(k + 1)
    return out


lines = []
for r in runs:
    ws, start = r["w"], 0
    while start < len(ws):
        end = start
        while end < len(ws) and len("".join(w["w"] for w in ws[start:end + 1])) <= MAX_CHARS:
            end += 1
        if end >= len(ws):
            lines.append((r["lab"], ws[start:]))
            break
        cands = [b for b in boundaries(ws[start:end + 1]) if b >= 3]
        cut = start + (max(cands) if cands else max(1, end - start))
        lines.append((r["lab"], ws[start:cut]))
        start = cut

telop = ep.read("telop_speakers.json")["hits"] if ep.path("telop_speakers.json").exists() else None


def caption(a, b):
    hits = [h["speaker"] for h in telop if a - 0.3 <= h["t"] <= b + 1.0]
    if not hits:
        return ""
    best = max(set(hits), key=hits.count)
    return f" tel:{ep.code[best]}{hits.count(best)}/{len(hits)}"


out, rows = [], []
for i, (lab, ch) in enumerate(lines):
    text = apply_glossary("".join(w["w"] for w in ch), ep.glossary)
    labels = "".join(ep.code[w["lab"]].lower() if w["margin"] < WEAK else ep.code[w["lab"]] for w in ch)
    out.append({"id": f"A{i:04d}", "start": ch[0]["s"], "end": ch[-1]["e"], "speaker": lab, "asr": text, "labels": labels, "words": ch})
    rows.append(f"{i:04d} {ch[0]['s']:7.2f}-{ch[-1]['e']:7.2f} {ep.code[lab]} [{labels}] {'|'.join(w['w'] for w in ch)}{caption(ch[0]['s'], ch[-1]['e']) if telop is not None else ''}")
ep.write("asr_segments.json", out)
ep.path("review.txt").write_text("\n".join(rows) + "\n", encoding="utf-8")
print(len(out), "review lines;", sum(1 for o in out if o["labels"] != o["labels"].upper()), "with weak labels")
