"""Split word-timed ASR into turns -> <episode>/build/turns.tsv, rows_spk.tsv and gaps.tsv.

Reads build/whisper_words.json and build/diar_probs.npz (`probs` frames x slots, `offset`, `hop` seconds).
whisper_words.json is the authoritative transcript; whisper_turbo.json fills the `alt` column. Diarization slots are
split hints and overlap diagnostics, never speaker identity (vote_speakers.py decides that). A turn is cut at an ASR
segment end, a slot change, a pause of PAUSE s, at sentence punctuation once longer than SOFT_CHARS, and before MAX_CHARS.
A cut inside a word (no morpheme boundary or a small kana/long mark after it, gap under MID_WORD_GAP) is undone; the
merged turn keeps the first id and the dropped ids go to merged_turns.tsv, so other ids stay stable.
`other` lists further slots active on at least half of a word (simultaneous speech). gaps.tsv lists every stretch of
a slot's activity (>= GAP_MIN s) that no word of that slot covers: backchannels or overlapped speech the single
transcript stream lost.
usage: run.sh diar_turns.py <episode_dir>
"""
import fugashi
import numpy as np

from fansub_lib import episode_from_argv

PAUSE = 0.5
SOFT_CHARS = 22
MAX_CHARS = 40
ACTIVE = 0.5
GAP_MIN = 0.25
ENDS = "。？！?!"
SMALL = "ぁぃぅぇぉゃゅょっァィゥェォャュョッー"
MID_WORD_GAP = 0.1

ep = episode_from_argv()
z = np.load(ep.path("diar_probs.npz"))
probs, offset, hop = z["probs"].astype(np.float32), float(z["offset"]), float(z["hop"])
slots = [k for k in range(probs.shape[1]) if (probs[:, k] > ACTIVE).sum() * hop >= 1.0]


def frames(a, b):
    i = max(0, int((a - offset) / hop))
    return probs[i:max(i + 1, int(np.ceil((b - offset) / hop)))]


cut = ep.cfg.get("cut", {"in": 0.0, "out": float("inf")})
words = []
for n, seg in enumerate(ep.read("whisper_words.json")["segments"]):
    for w in seg["words"]:
        if not w["word"].strip() or not ep.cfg.get("speech_from", cut["in"]) <= w["start"] < cut["out"]:
            continue
        mean = frames(w["start"], max(w["end"], w["start"] + 0.08)).mean(axis=0)
        best = max(slots, key=lambda k: mean[k])
        words.append({"w": w["word"].strip(), "s": w["start"], "e": w["end"], "p": w["p"], "seg": n, "slot": best, "prob": float(mean[best]),
                      "other": [k for k in slots if k != best and mean[k] >= ACTIVE]})

turns = []
for w in words:
    t = turns[-1] if turns else None
    if t:
        text = "".join(x["w"] for x in t)
        if (w["slot"] != t[-1]["slot"] or w["seg"] != t[-1]["seg"] or w["s"] - t[-1]["e"] >= PAUSE or len(text) + len(w["w"]) > MAX_CHARS
                or text[-1] in ENDS and (len(text) >= SOFT_CHARS or w["s"] - t[-1]["e"] >= 0.2)):
            t = None
    if t:
        t.append(w)
    else:
        turns.append([w])

tagger = fugashi.Tagger()


def mid_word(a, b):
    head, tail = "".join(w["w"] for w in a), "".join(w["w"] for w in b)
    if b[0]["s"] - a[-1]["e"] >= MID_WORD_GAP:
        return False
    cuts, pos = set(), 0
    for token in tagger(head + tail):
        pos = (head + tail).find(token.surface, pos) + len(token.surface)
        cuts.add(pos)
    return tail[0] in SMALL or len(head) not in cuts


merged = []
for n, t in enumerate(turns, 1):
    if merged and mid_word(merged[-1][1], t):
        merged[-1][1].extend(t)
        merged[-1][2].append(f"T{n:04d}")
    else:
        merged.append([f"T{n:04d}", t, []])
ep.path("merged_turns.tsv").write_text("".join(f"{key}\t{','.join(gone)}\n" for key, _, gone in merged if gone), encoding="utf-8")

alt_path = ep.path("whisper_turbo.json")
alt = [w for s in ep.read(alt_path.name)["segments"] for w in s["words"]] if alt_path.exists() else []
head = "id\tstart\tend\tslot\tprob\tmin_p\toverlap\tjp\talt"
rows = [head]
used = 0
for n, (key, t, _) in enumerate(merged, 1):
    other = sorted({k for w in t for k in w["other"]} - {max((w["slot"] for w in t), key=[w["slot"] for w in t].count)})
    limit = merged[n][1][0]["s"] if n < len(merged) else float("inf")
    second = []
    while used < len(alt) and (alt[used]["start"] + alt[used]["end"]) / 2 < min(limit, t[-1]["e"] + 0.5):
        second.append(alt[used]["word"].strip())
        used += 1
    rows.append(f"{key}\t{t[0]['s']:.2f}\t{max(t[-1]['e'], t[0]['s'] + 0.1):.2f}\t{max((w['slot'] for w in t), key=[w['slot'] for w in t].count)}\t{np.mean([w['prob'] for w in t]):.2f}\t"
                f"{min(w['p'] for w in t):.2f}\t{','.join(map(str, other))}\t{''.join(w['w'] for w in t)}\t{''.join(second)}")
ep.path("turns.tsv").write_text("\n".join(rows) + "\n", encoding="utf-8")
spans = [r.split("\t") for r in rows[1:]]
ep.path("rows_spk.tsv").write_text("\n".join(["id\tstart\tend\tflags", *(f"{r[0]}\t{r[1]}\t{r[2]}\t{'overlap' if r[6] else ''}" for r in spans)]) + "\n", encoding="utf-8")

gaps = ["id\tstart\tend\tslot\tprob\tothers_active\tnear_turns"]
for k in slots:
    covered = np.zeros(len(probs), bool)
    for w in words:
        if w["slot"] == k:
            covered[max(0, int((w["s"] - 0.15 - offset) / hop)):int(np.ceil((w["e"] + 0.15 - offset) / hop))] = True
    free = (probs[:, k] > ACTIVE) & ~covered
    edges = np.flatnonzero(np.diff(np.concatenate([[0], free.astype(np.int8), [0]])))
    for i, j in zip(edges[::2], edges[1::2]):
        if (j - i) * hop < GAP_MIN:
            continue
        a, b = offset + i * hop, offset + j * hop
        near = [key for key, t, _ in merged if t[0]["s"] < b and a < t[-1]["e"]]
        others = sorted(x for x in slots if x != k and (probs[i:j, x] > ACTIVE).mean() > 0.3)
        gaps.append((a, f"{a:.2f}\t{b:.2f}\t{k}\t{probs[i:j, k].mean():.2f}\t{','.join(map(str, others))}\t{','.join(near)}"))
body = [f"G{n:04d}\t{g[1]}" for n, g in enumerate(sorted(gaps[1:]), 1)]
ep.path("gaps.tsv").write_text("\n".join([gaps[0], *body]) + "\n", encoding="utf-8")
print("slots", {k: round(float((probs[:, k] > ACTIVE).sum() * hop), 1) for k in slots}, "words", len(words), "turns", len(merged), "mid-word merges", len(turns) - len(merged), "gaps", len(body))
