"""Review sheets from ASR segments, and checked-translation import into them.

sheet   build/asr_segments.json + build/review.txt (segment_asr.py) -> build/review/part-NN.tsv, one part per
        episode.json `review_part_seconds`; refuses when sheets exist (they hold review work). Columns: id start end spk mode voice jp en note.
import  build/translation-*.json -> the `en` and `note` cells of rows that are still blank. Entry schema
        {"index": n, "start": s, "end": s, "japanese": "<whisper segment text>", "english": "...", "review_note": "..."}; each entry must match exactly
        one whisper segment by time and text, else nothing is written. A row is filled only when its words equal the entries' words
        exactly; otherwise the entries go into the note as a hint (translate by hand). Speakers are never touched.
"""
import json
import re
import sys

import _bootstrap
from fansub_lib import apply_glossary
from review_rows import COLUMNS, EDGE, asr_words, read_sheet, sheet_paths


def write_sheet(path, rows):
    path.write_text("".join("\t".join(r) + "\n" for r in [COLUMNS, *rows]), encoding="utf-8")


def sheet(ep):
    folder = ep.build / "review"
    if sheet_paths(ep):
        sys.exit(f"{folder} already has sheets; they hold review work and are never regenerated")
    folder.mkdir(exist_ok=True)
    review = ep.path("review.txt").read_text(encoding="utf-8").splitlines()
    parts = {}
    for row, line in zip(ep.read("asr_segments.json"), review, strict=True):
        caption = re.search(r" tel:\S+$", line)
        voice = row["labels"] + (caption.group() if caption else "")
        parts.setdefault(int(row["start"] // ep.cfg["review_part_seconds"]), []).append(
            [row["id"], f"{row['start']:.3f}", f"{row['end']:.3f}", "", "m", voice, row["asr"], "", ""])
    for index, rows in sorted(parts.items()):
        path = folder / f"part-{index:02}.tsv"
        write_sheet(path, rows)
        print(path, len(rows))


def matched_entries(ep):
    segments, _ = asr_words(ep)
    entries, errors = [], []
    for path in sorted(ep.build.glob("translation-*.json")):
        for t in json.loads(path.read_text(encoding="utf-8")):
            found = [s for s in segments if abs(s["start"] - t["start"]) <= EDGE and abs(s["end"] - t["end"]) <= EDGE
                     and s["text"].strip() == t["japanese"].strip()]
            if len(found) != 1:
                errors.append(f"{path.name} #{t['index']} {t['start']:.2f} time/text matches {len(found)} whisper segments")
            else:
                entries.append(([w for w in found[0]["words"] if w["word"].strip()], t))
    if errors or not entries:
        sys.exit("\n".join(errors) + f"\nIMPORT FAILED: {len(errors)} mismatches, {len(entries)} matches, nothing written")
    return segments, sorted(entries, key=lambda e: e[1]["start"])


def import_translations(ep):
    segments, entries = matched_entries(ep)
    filled, hinted, placed = 0, 0, set()
    for path in sheet_paths(ep):
        rows = read_sheet(path)
        for cells in rows:
            row = dict(zip(COLUMNS, cells))
            if len(cells) != len(COLUMNS) or row["en"] or row["spk"] == "-":
                continue
            a, b = float(row["start"]), float(row["end"])
            over = [(words, t) for words, t in entries if any(a - EDGE <= (w["start"] + w["end"]) / 2 <= b + EDGE for w in words)]
            if not over:
                continue
            spoken = [w for words, _ in over for w in words]
            exact = (abs(spoken[0]["start"] - a) <= EDGE and abs(spoken[-1]["end"] - b) <= EDGE
                     and apply_glossary("".join(w["word"] for w in spoken), ep.glossary).strip() == row["jp"])
            if exact:
                cells[7] = " ".join(" ".join(t["english"] for _, t in over).split())
                note = " / ".join(t["review_note"] for _, t in over if t["review_note"])
                placed.update(t["start"] for _, t in over)
                filled += 1
            else:
                note = " / ".join(f"{t['start']:.2f} {t['english']} {t['review_note']}" for _, t in over)
                hinted += 1
            if note and not row["note"]:
                cells[8] = " ".join(f"tl: {note}".split())
        write_sheet(path, rows)
    print(f"{len(entries)}/{len(segments)} whisper segments have a checked translation")
    print(f"filled {filled} rows, hinted {hinted} rows in note (split differs, translate by hand); "
          f"{len(entries) - len(placed)} translations not placed by this run; speakers untouched")
