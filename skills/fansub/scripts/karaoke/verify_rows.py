"""Collect every lyric row's timing candidates -> <episode>/build/karaoke/manifest.json.

Sources: whisper_words.json words that reproduce the row exactly (asr), the <id>_words.json alignment (turbo, align_lyrics.py), a
whisper-small alignment (small) and measured repairs from reviewed.json. All model sources are Whisper cross-attention timings, so none
proves another and agreement is not verification.

Staging timing is a preview choice: a reviewed repair, else (segments flagged "prefer_asr") the asr words, else small agreeing within
0.3 s with asr or turbo, neither with zero-length words or over a quarter of words below p 0.1. Those two limits are unvalidated
diagnostics, not acceptance rules. Every row stays status "failed" ("sync not checked") until a row is listed in verified.tsv
("segment<TAB>row<TAB>source<TAB>evidence"); the row then takes that source's timing. reviewed.json repairs enter the manifest only
through --rejudge. Runs without staging timing get one more pass in a window bounded by neighbouring rows. One model is resident at a time.

segments.json (build/karaoke/): {"segments": [{"id", "music": [start, end], "vocal_blocks": [[start, end], ...], "prefer_asr"?: bool}]}.
Segment order is processing order; each id needs lyrics/<id>.tsv and <id>_words.json. Needs build/whisper_words.json and full_16k.wav.
usage: uv run --no-project --no-build --with faster-whisper --with 'av>=15,<17' python3 verify_rows.py <episode_dir> [...] [--small-model NAME] [--online]
       python3 verify_rows.py --rejudge <episode_dir> [...]     # reapplies judging to stored candidates, no model
"""
import argparse
import gc
import json
import sys
from itertools import combinations
from pathlib import Path

sys.path[:0] = [str(Path(__file__).resolve().parents[1])]

from align_lyrics import MODEL, Aligner, blocks
from kf import plain

SMALL = "Systran/faster-whisper-small"
TOLERANCE, MARGIN = 0.3, 0.2
SOURCES = ("asr", "turbo", "small")


def load(path):
    return json.loads(path.read_text(encoding="utf-8"))["segments"]


def heard(ep, span, texts):
    a, b = span
    words = [w for s in load(ep / "build/whisper_words.json") for w in s["words"] if a - 0.5 <= w["start"] < b]
    found, pointer = [], 0
    for text in map(plain, texts):
        match = None
        for i in range(pointer, len(words)):
            joined, j = "", i
            while j < len(words) and len(joined) < len(text):
                joined += plain(words[j]["word"])
                j += 1
            if joined == text:
                match, pointer = words[i:j], j
                break
        found.append(match)
    return found


def candidate(source, window, words):
    zero = sum(w["end"] <= w["start"] for w in words)
    weak = sum(w["p"] < 0.1 for w in words)
    return {"source": source, "window": window, "words": words, "zero_words": zero, "weak_words": weak,
            "collapsed": not words or 2 * zero > len(words) or words[-1]["end"] <= words[0]["start"]}


def usable(c):
    return not c["collapsed"] and not c["zero_words"] and 4 * c["weak_words"] <= len(c["words"])


def boundaries(words):
    out, n = {}, 0
    for w in words:
        n += len(plain(w["word"]))
        out[n] = w["end"]
    return out


def gap(a, b):
    x, y = boundaries(a["words"]), boundaries(b["words"])
    return max([abs(a["words"][0]["start"] - b["words"][0]["start"])] + [abs(x[k] - y[k]) for k in x.keys() & y.keys()])


def across_models(a, b):
    return (a["source"] == "small") != (b["source"] == "small")


def save(out_dir, rows):
    failed = sum(r["status"] == "failed" for r in rows)
    (out_dir / "manifest.json").write_text(json.dumps({"required": len(rows), "failed": failed, "complete": not failed, "rows": rows}, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(out_dir.parents[1].name, "failed", failed, "/", len(rows), flush=True)


def timing(c):
    return {"source": c["source"], "start": c["words"][0]["start"], "end": c["words"][-1]["end"], "words": c["words"]}


def judge(rows, verified, prefer_asr=False):
    previous = 0.0
    for row in rows:
        matching = [c for c in row["candidates"] if plain("".join(w["word"] for w in c["words"])) == plain(row["jp"])]
        good = sorted((c for c in matching if c["source"] in SOURCES and usable(c)), key=lambda c: SOURCES.index(c["source"]))
        agreed = [(a, b) for a, b in combinations(good, 2) if across_models(a, b) and gap(a, b) <= TOLERANCE]
        pick = next((c for c in reversed(matching) if c["source"] == "reviewed"), None)
        why = "measured repair" if pick else ""
        if not pick and prefer_asr:
            pick = next((c for c in matching if c["source"] == "asr"), None)
            why = "existing ASR words" if pick else ""
        if not pick:
            pair = next((p for p in agreed if p[0]["words"][0]["start"] >= previous - 0.05), None)
            if pair:
                pick, why = pair[0], f"{pair[0]['source']} and {pair[1]['source']} within {gap(*pair):.2f} s"
        row.pop("timing", None)
        check = verified.get((row["segment"], row["row"]))
        if check:
            pick = next(c for c in reversed(matching) if c["source"] == check[0])
        if pick:
            previous = pick["words"][0]["start"]
            row.update(status="valid" if check else "failed", reason=check[1] if check else f"sync not checked; staging from {why}", timing=timing(pick))
            continue
        if agreed:
            reason = "agreeing sources start before the previous row"
        elif any(across_models(a, b) for a, b in combinations(good, 2)):
            reason = f"models disagree, closest {min(gap(a, b) for a, b in combinations(good, 2) if across_models(a, b)):.2f} s"
        else:
            reason = "no staging timing: " + ", ".join(
                f"{c['source']} zero {c['zero_words']} weak {c['weak_words']}/{len(c['words'])}{' collapsed' if c['collapsed'] else ''}" for c in row["candidates"])
        row.update(status="failed", reason=reason)


def checks(out_dir):
    path = out_dir / "verified.tsv"
    lines = path.read_text(encoding="utf-8").splitlines() if path.exists() else []
    return {(s, int(n)): (source, evidence) for s, n, source, evidence in (l.split("\t") for l in lines if l.strip())}


def anchored(rows, vocal):
    i = 0
    while i < len(rows):
        if "timing" in rows[i]:
            i += 1
            continue
        j = i
        while j < len(rows) and "timing" not in rows[j]:
            j += 1
        start = rows[i - 1]["timing"]["end"] - MARGIN if i else vocal[0]
        end = rows[j]["timing"]["start"] + MARGIN if j < len(rows) else vocal[1]
        if 0.5 <= end - start <= 30:
            yield round(start, 3), round(end, 3), rows[i:j]
        else:
            print(f"  rows {i + 1}-{j}: anchor window {end - start:.1f} s, not retried", flush=True)
        i = j


def segment_table(out_dir):
    return {s["id"]: s for s in json.loads((out_dir / "segments.json").read_text(encoding="utf-8"))["segments"]}


def judge_all(out_dir, rows, segments):
    verified = checks(out_dir)
    for key, segment in segments.items():
        judge([r for r in rows if r["segment"] == key], verified, segment.get("prefer_asr", False))


def rejudge(ep):
    out_dir = ep / "build/karaoke"
    rows = json.loads((out_dir / "manifest.json").read_text(encoding="utf-8"))["rows"]
    repairs = out_dir / "reviewed.json"
    repairs = json.loads(repairs.read_text(encoding="utf-8")) if repairs.exists() else []
    for row in rows:
        row["candidates"] = [c for c in row["candidates"] if c["source"] != "reviewed"]
        row["candidates"] += [{**candidate("reviewed", None, r["words"]), "evidence": r["evidence"]} for r in repairs if (r["segment"], r["row"]) == (row["segment"], row["row"])]
    judge_all(out_dir, rows, segment_table(out_dir))
    save(out_dir, rows)


def initial(ep):
    out_dir = ep / "build/karaoke"
    segments = segment_table(out_dir)
    rows = []
    for key in segments:
        lines = [l.split("\t") for l in (out_dir / "lyrics" / f"{key}.tsv").read_text(encoding="utf-8").splitlines() if l.strip() and not l.startswith("@")]
        group = [{"segment": key, "row": n, "jp": jp, "en": en, "singer": singer, "candidates": []} for n, (jp, en, singer) in enumerate(lines, 1)]
        for row, asr, first in zip(group, heard(ep, segments[key]["music"], [r["jp"] for r in group]), load(out_dir / f"{key}_words.json")):
            assert first["text"] == row["jp"], (key, row["row"])
            if asr:
                row["candidates"].append(candidate("asr", None, asr))
            row["candidates"].append(candidate("turbo", "block", first["words"]))
        rows += group
    return out_dir, segments, rows


def run(name, jobs, local_only):
    aligner = Aligner(name, local_only)
    for ep, start, end, group, source in jobs:
        for row, words in zip(group, aligner(ep, start, end, [r["jp"] for r in group])):
            row["candidates"].append(candidate(source, [start, end], words))
    del aligner
    gc.collect()


def main():
    p = argparse.ArgumentParser()
    p.add_argument("episodes", type=Path, nargs="+")
    p.add_argument("--rejudge", action="store_true")
    p.add_argument("--model", default=MODEL)
    p.add_argument("--small-model", default=SMALL)
    p.add_argument("--online", action="store_true")
    a = p.parse_args()
    if a.rejudge:
        for ep in a.episodes:
            rejudge(ep.resolve())
        return
    local_only = not a.online
    episodes = [(ep, *initial(ep)) for ep in (e.resolve() for e in a.episodes)]
    jobs = []
    for ep, out_dir, segments, rows in episodes:
        for key in segments:
            pending = iter(r for r in rows if r["segment"] == key)
            jobs += [(ep, start, end, [next(pending) for _ in texts], "small") for start, end, texts in blocks(out_dir / "lyrics" / f"{key}.tsv")]
    run(a.small_model, jobs, local_only)
    windows = []
    for ep, out_dir, segments, rows in episodes:
        judge_all(out_dir, rows, segments)
        for key, segment in segments.items():
            vocal = segment["vocal_blocks"]
            windows += [(ep, start, end, group) for start, end, group in anchored([r for r in rows if r["segment"] == key], (vocal[0][0], vocal[-1][1]))]
    for source, name in (("turbo", a.model), ("small", a.small_model)):
        run(name, [(*w, source) for w in windows], local_only)
    for _, out_dir, segments, rows in episodes:
        judge_all(out_dir, rows, segments)
        save(out_dir, rows)


if __name__ == "__main__":
    main()
