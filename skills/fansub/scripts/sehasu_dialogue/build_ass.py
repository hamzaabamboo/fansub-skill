"""Reviewed row sheets -> dialogue cues -> merged ASS + dialogue SRT, behind fail-closed gates.

usage (from the skill's scripts directory or through run.sh):
  run.sh sehasu_dialogue/build_ass.py <episode_dir> asr      ASR sanity flags (seams, overlaps, hallucination hints); prints only
  run.sh sehasu_dialogue/build_ass.py <episode_dir> sheet    build/review/part-NN.tsv from asr_segments.json + review.txt (never over existing sheets)
  run.sh sehasu_dialogue/build_ass.py <episode_dir> import   build/translation-*.json into blank `en` cells (sheets.py documents the schema)
  run.sh sehasu_dialogue/build_ass.py <episode_dir> check    every gate, writes nothing
  run.sh sehasu_dialogue/build_ass.py <episode_dir> build    check, then <stem>.ass, <stem>.srt, build/timing_report.json
Gates in order (exit 1 on the first failing group, listing every error in it): row gate (review_rows.check_rows: ASR word edges, segment
ownership, cast evidence, English charset); speaker evidence gate (build/speakers/decisions.tsv from decision_ledger.py: every kept row has
a decision with equal speaker code and level C/S/M); dialogue gate (cue timing, cps, layout fit); graphics gate (graphics_gate.check
through merge.py); yield gate (merge.yield_errors). `build` refuses to overwrite an ASS changed outside the build (hash in
timing_report.json): move such edits into the sheets or the graphics source.
Needs episode.json keys: video, size, layout, speakers (code, fill, edge, deep, confirmed), both, graphics, review_part_seconds.
"""
import hashlib
import json
import statistics
import sys
from collections import Counter

import _bootstrap
from cues import events, place, style_lines, time_cues
from kit import duration as media_duration
from kit import episode
from merge import merge, script, yield_errors
from review_rows import EDGE, asr_words, check_rows, load
from sheets import import_translations, sheet


def check_asr(ep):
    segments, words = asr_words(ep)
    flags = []
    for s in segments:
        joined = "".join(w["word"] for w in s["words"]).strip()
        if joined != s["text"].strip():
            flags.append(f"{s['start']:8.2f} words differ from text: {s['text']}")
        if s.get("compression_ratio", 0) > 2.4 or s.get("no_speech_prob", 0) > 0.6 or s.get("avg_logprob", 0) < -1:
            flags.append(f"{s['start']:8.2f} possible hallucination: {s['text']}")
    for w in words:
        if w["end"] - w["start"] <= 0:
            flags.append(f"{w['start']:8.2f} zero-length word {w['word']}")
    for a, b in zip(words, words[1:]):
        if b["start"] < a["end"] - EDGE:
            flags.append(f"{b['start']:8.2f} overlaps previous word: {a['word']} / {b['word']}")
        if b["start"] - a["end"] > 4:
            flags.append(f"{a['end']:8.2f}-{b['start']:.2f} no words, listen for dropped speech")
    for edge in range(300, int(words[-1]["end"]) + 1, 300):
        flags.append(f"{edge:8.2f} chunk seam: " + "".join(w["word"] for w in words if abs(w["start"] - edge) < 6))
    print(f"{len(segments)} segments, {len(words)} words, last word ends {words[-1]['end']:.2f}")
    print("\n".join(flags))


def guard_output(ep):
    if not ep.ass.exists():
        return
    built = ep.read("timing_report.json").get("ass_sha256") if ep.path("timing_report.json").exists() else None
    if hashlib.sha256(ep.ass.read_bytes()).hexdigest() != built:
        sys.exit(f"{ep.ass} was changed outside this build; move those edits into the review sheets or the graphics ass")


def speaker_errors(ep, rows):
    path = ep.path("speakers/decisions.tsv")
    if not path.exists():
        return ["speaker evidence decisions missing (decision_ledger.py build)"]
    decisions = {parts[0]: parts[1:] for line in path.read_text(encoding="utf-8").splitlines() if (parts := line.split("\t", 3)) and len(parts) == 4}
    errors = []
    for row in rows:
        if row["spk"] == "-":
            continue
        decision = decisions.get(row["id"])
        if decision is None:
            errors.append(f"{row['id']} speaker evidence missing")
        elif decision[0] != row["spk"]:
            errors.append(f"{row['id']} speaker differs from evidence decision")
        elif decision[1] not in ("C", "S", "M") or not decision[2].strip():
            errors.append(f"{row['id']} unresolved speaker: {decision[2]}")
    return errors


def fail(errors, label, total=None):
    if errors:
        sys.exit("\n".join(errors) + f"\n{label} FAILED: {len(errors)} errors" + (f" over {total} rows" if total else ""))


def gates(ep):
    duration = media_duration(ep)
    rows, errors = load(ep)
    errors += check_rows(ep, rows)
    fail(errors, "ROW GATE", len(rows))
    fail(speaker_errors(ep, rows), "SPEAKER EVIDENCE GATE", len(rows))
    cues, errors = time_cues(rows, duration)
    place(ep, cues)
    styles, dialogue, srt, layout_errors = events(ep, cues)
    fail(errors + layout_errors, "DIALOGUE GATE")
    report = {"rows": len(rows), "cues": len(cues), "omitted": {r["id"]: r["note"] for r in rows if r["spk"] == "-"},
              "max_cps": round(max(r["cps"] for r in cues), 2), "median_cps": round(statistics.median(r["cps"] for r in cues), 2),
              "under_1.2s": {r["id"]: (r["off"] - r["on"]) / 100 for r in cues if r["off"] - r["on"] < 120},
              "zoned": [r["id"] for r in cues if r["zone"]], "speakers": dict(Counter(r["spk"] for r in cues))}
    print(json.dumps(report, ensure_ascii=False, indent=1))
    print(f"DIALOGUE GATE PASSED: {len(cues)}/{len(cues)} cues")
    graphic_styles, graphic_events, errors = merge(ep, style_lines(ep), duration)
    fail(errors, "GRAPHICS GATE")
    print(f"GRAPHICS GATE PASSED: {len(graphic_events)} events")
    fail(yield_errors(ep, cues, graphic_events), "YIELD GATE")
    print(f"YIELD GATE PASSED: {len(ep.cfg['layout'].get('yield_to', {}))} yields")
    return report, styles + graphic_styles, dialogue + graphic_events, srt, len(graphic_events)


def main():
    ep = episode()
    command = sys.argv[2] if len(sys.argv) > 2 else ""
    if command == "asr":
        return check_asr(ep)
    if command == "sheet":
        return sheet(ep)
    if command == "import":
        return import_translations(ep)
    if command not in ("check", "build"):
        sys.exit(__doc__)
    report, styles, lines, srt, graphic_count = gates(ep)
    if command == "build":
        guard_output(ep)
        ep.ass.write_text(script(ep.cfg["size"], styles, lines), encoding="utf-8")
        ep.root.joinpath(f"{ep.stem}.srt").write_text(srt, encoding="utf-8")
        ep.write("timing_report.json", report | {"graphics_events": graphic_count, "ass_sha256": hashlib.sha256(ep.ass.read_bytes()).hexdigest()})


if __name__ == "__main__":
    main()
