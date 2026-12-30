"""Row-ledger gates for reviewed dialogue sheets: build/review/part-NN.tsv against the ASR segments and cast.

Every ASR segment must be owned by a row (kept, split with lowercase suffixes, or omitted with a reason), so speech cannot
vanish between ASR and cues. Sheet header: id start end spk mode voice jp en note.
  spk    speaker `code` of episode.json; `A/B` two voices each in own colour; `B:A+C` unison naming every verified voice; `-` omitted
  mode   m main line, o overlapping reply shown below it
  note   evidence; starts with `@` for speech the ASR missed. Omitted rows (spk `-`) carry exactly nonspeech, hallucination,
         duplicate or merged:<kept id>, optionally followed by `; detail`
Checks (exit 1 on any): ids unique and [A-Za-z0-9_]; start/end on ASR word edges (+-0.05 s) unless the note starts `@`; end > start;
omission notes valid and merge targets are kept rows; no repeated voice in one row; every voice code is in episode.json and
has non-empty `confirmed` evidence (on-video identification); mode m|o; unison needs two named voices; a shared cue has two
codes and two ' / ' separated English lines; English limited to printable ASCII plus accented Latin, curly quotes and `…♪♡♥☆★`
(no Japanese, fullwidth, dashes, brackets or ASS markup); asr_segments.json holds exactly whisper_words.json's words; every
segment id is owned by a row; every segment word lies inside one of its own split rows or its merge target (time coverage by an
unrelated row does not count).
The sheets are review work and are never regenerated over; edit them in place and rerun this check.
usage: uv run --no-project python3 review_rows.py <episode_dir>
"""
import re
import sys
from collections import Counter
from pathlib import Path

from fansub_lib import Episode

COLUMNS = ["id", "start", "end", "spk", "mode", "voice", "jp", "en", "note"]
EDGE = 0.05
OMISSION = re.compile(r"(?:nonspeech|hallucination|duplicate|merged:([A-Za-z0-9_]+))(?:; .*)?")
ENGLISH = re.compile(r"[ -Z^-z|~¡-ɏ‘’“”…♪♡♥☆★]+")


def asr_words(ep):
    import json
    segments = json.loads(ep.words.read_text(encoding="utf-8"))["segments"]
    return segments, [w for s in segments for w in s["words"] if w["word"].strip()]


def sheet_paths(ep):
    return sorted((ep.build / "review").glob("part-*.tsv"))


def read_sheet(path):
    header, *lines = Path(path).read_text(encoding="utf-8").splitlines()
    if header.split("\t") != COLUMNS:
        sys.exit(f"{Path(path).name}: header must be {COLUMNS}")
    return [[c.strip() for c in line.split("\t")] for line in lines]


def load(ep):
    rows, errors = [], []
    for path in sheet_paths(ep):
        for number, cells in enumerate(read_sheet(path), 2):
            if len(cells) != len(COLUMNS):
                errors.append(f"{path.name}:{number} needs {len(COLUMNS)} tab-separated cells")
                continue
            row = dict(zip(COLUMNS, cells))
            row["start"], row["end"] = float(row["start"]), float(row["end"])
            rows.append(row)
    if not rows:
        sys.exit("no review rows")
    errors += [f"{i} duplicate id" for i, n in Counter(r["id"] for r in rows).items() if n > 1]
    return sorted(rows, key=lambda r: (r["start"], r["id"])), errors


def check_rows(ep, rows):
    names = {v["code"]: k for k, v in ep.cfg["speakers"].items()}
    _, words = asr_words(ep)
    by_id = {r["id"]: r for r in rows}
    errors = []
    for r in rows:
        where = f"{r['id']} {r['start']:.2f}"
        if not re.fullmatch(r"[A-Za-z0-9_]+", r["id"]):
            errors.append(f"{where} id may only hold letters, digits and _")
        if r["end"] <= r["start"]:
            errors.append(f"{where} end before start")
        if not r["note"].startswith("@"):
            if min(abs(w["start"] - r["start"]) for w in words) > EDGE or min(abs(w["end"] - r["end"]) for w in words) > EDGE:
                errors.append(f"{where} start/end not on ASR word edges (note @... for speech ASR missed)")
        if r["spk"] == "-":
            omission = OMISSION.fullmatch(r["note"])
            if not omission:
                errors.append(f"{where} omitted row note must be nonspeech, hallucination, duplicate or merged:<id>, then optional '; detail'")
            elif omission[1]:
                target = by_id.get(omission[1])
                if not target or target["spk"] == "-":
                    errors.append(f"{where} merged into '{omission[1]}', which is not a kept row")
                else:
                    r["merged"] = target
            continue
        if r["spk"] == "B" or r["spk"].startswith("B:"):
            codes, voices = ["B"], r["spk"][2:].split("+") if ":" in r["spk"] else []
            if len(voices) < 2:
                errors.append(f"{where} unison is B:<code>+<code> naming the verified voices")
        else:
            codes = voices = r["spk"].split("/")
        if len(set(voices)) != len(voices):
            errors.append(f"{where} repeats a voice: {r['spk']}")
        for code in voices:
            if code not in names:
                errors.append(f"{where} unresolved speaker '{code}' in '{r['spk']}'")
            elif not ep.cfg["speakers"][names[code]].get("confirmed"):
                errors.append(f"{where} {names[code]} has no on-video evidence in episode.json `confirmed`")
        if r["mode"] not in ("m", "o"):
            errors.append(f"{where} mode must be m or o")
        r["voices"] = set(voices)
        r["lines"] = r["en"].split(" / ") if len(codes) > 1 else [r["en"]]
        r["styles"] = [names.get(c, "Both") for c in codes]
        if len(codes) > 2 or len(r["lines"]) != len(codes):
            errors.append(f"{where} shared cue needs two codes and two ' / ' separated lines")
        if not ENGLISH.fullmatch(r["en"]):
            errors.append(f"{where} English blank or holds Japanese, fullwidth, dash, bracket or ASS markup characters: {r['en']}")
    return errors + check_segments(ep, rows, words)


def check_segments(ep, rows, words):
    segments = ep.read("asr_segments.json")
    if sorted(round(w["s"], 3) for s in segments for w in s["words"]) != sorted(round(w["start"], 3) for w in words):
        return ["asr_segments.json does not hold exactly the whisper_words.json words; rerun segment_asr.py"]
    source = {s["id"] for s in segments}
    owned, errors = {}, []
    for r in rows:
        split = re.fullmatch(r"(.+?)[a-z]+", r["id"])
        base = r["id"] if r["id"] in source else split and split[1]
        if base in source:
            owned.setdefault(base, []).append(r)
        elif not r["note"].startswith("@"):
            errors.append(f"{r['id']} is not an ASR segment id or a split of one (added speech needs note @...)")
    for s in segments:
        if s["id"] not in owned:
            errors.append(f"{s['id']} ASR segment has no row: keep it, split it as {s['id']}a, or omit it with merged:<id>")
            continue
        spans = [r.get("merged", r) for r in owned[s["id"]]]
        lost = [w["w"] for w in s["words"] if not any(x["start"] - EDGE <= (w["s"] + w["e"]) / 2 <= x["end"] + EDGE for x in spans)]
        if lost:
            errors.append(f"{s['id']} words outside its split rows or merge target: {''.join(lost)}")
    return errors


def main():
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    ep = Episode(sys.argv[1])
    rows, errors = load(ep)
    errors += check_rows(ep, rows)
    kept = [r for r in rows if r["spk"] != "-"]
    if errors:
        sys.exit("\n".join(errors) + f"\nROW GATE FAILED: {len(errors)} errors over {len(rows)} rows")
    print(f"ROW GATE PASSED: {len(rows)} rows, {len(kept)} kept, {len(rows) - len(kept)} omitted with reasons")


if __name__ == "__main__":
    main()
