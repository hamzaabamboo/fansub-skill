"""Match every lyric row to its best existing timing -> <episode>/build/karaoke/song_cues.json and songs.ass.

Rows come from manifest.json (verify_rows.py: text, singer and timing candidates). Anchor timings, in order: a measured repair from
reviewed.json, an optional forced-alignment anchor file (source "anchor"), the ASR words (exact lyric match), the models' agreed timing.
Every other row takes the candidate that fits between its neighbouring anchors with the fewest zero-length and weak words (cost is
a heuristic, not measured error). A line leaves the screen when its singing ends, so instrumentals stay clear; it holds until the next
line only across a gap of at most --join seconds. Cues follow the cue schema of references/portrait-compositor.md.

Singer codes, colours and lit voices come from build/karaoke/singers.json (see singers.py) and layout.json `member_colours`.
Anchor files: JSON {"episode"?: "<episode dir name>", "segment": "<id>", "rows": [{"row": n, "words": [{"word","start","end","p"?}]}]}. Their
words become the displayed highlight text, so they must reproduce the lyric; rows where they do not are listed in check_by_eye.
Rows whose timing is weak (half the words under 50 ms, a word over 4 s, or a next row starting earlier) are listed in check_by_eye.
usage: python3 song_cues.py <episode_dir> [...] [--anchors DIR]... [--anchor-glob '*_anchors.json'] [--id-prefix S] [--no-ass]
                                [--join 0.8] [--tail 0.3] [--min-duration 1.0] [--slack 0.3]
"""
import argparse
import json
import sys
from pathlib import Path

sys.path[:0] = [str(Path(__file__).resolve().parents[1])]

import singers
from fansub_lib import WORKSPACE, Episode
from kf import kf, plain, source_kf
from stage import compose_ass, composer

SOURCES = ("anchor", "asr", "turbo", "small", "reviewed")


def span(c):
    return c["words"][0]["start"], c["words"][-1]["end"]


def anchor(row, anchors, repairs):
    key = (row["segment"], row["row"])
    if key in repairs:
        return {"source": "reviewed", "words": repairs[key]}
    if row["row"] in anchors.get(row["segment"], {}):
        return {"source": "anchor", "words": anchors[row["segment"]][row["row"]]}
    return next((c for c in row["candidates"] if c["source"] == "asr"), None) or row.get("timing")


def match(rows, anchors, repairs, slack):
    picks = [anchor(r, anchors, repairs) for r in rows]
    previous = 0.0
    for i, row in enumerate(rows):
        if not picks[i]:
            later = next((span(p)[0] for p, r in zip(picks[i + 1:], rows[i + 1:]) if p and r["segment"] == row["segment"]), float("inf"))

            def cost(c):
                start, end = span(c)
                zero = sum(w["end"] <= w["start"] for w in c["words"])
                weak = sum(w.get("p", 1) < 0.1 for w in c["words"])
                outside = max(0.0, previous - start) + max(0.0, end - later - slack)
                return round(outside, 1), end <= start, (zero + weak) / len(c["words"]), c["source"] != "turbo"

            picks[i] = min(row["candidates"], key=cost)
        previous = span(picks[i])[0] if i + 1 < len(rows) and rows[i + 1]["segment"] == row["segment"] else 0.0
    return picks


def build_cues(rows, picks, id_prefix, colours, codes, join, tail, min_duration):
    cues, weak = [], []
    for i, (row, c) in enumerate(zip(rows, picks)):
        key, words = row["segment"], c["words"]
        start, sung_end = span(c)
        nxt = span(picks[i + 1])[0] if i + 1 < len(rows) and rows[i + 1]["segment"] == key else None
        if nxt is not None and nxt - sung_end <= join:
            end = nxt
        else:
            end = max(sung_end + tail, start + min_duration)
            if nxt is not None:
                end = min(end, nxt)
        short = sum(w["end"] - w["start"] < 0.05 for w in words)
        stretched = max(w["end"] - w["start"] for w in words) > 4
        unfaithful = c["source"] == "anchor" and plain("".join(w["word"] for w in words)) != plain(row["jp"])
        if 2 * short >= len(words) or stretched or (nxt is not None and nxt < start) or unfaithful:
            weak.append(f"{key} {row['row']}")
        marked = kf([w["word"] for w in words], words, start) if c["source"] == "anchor" else source_kf(row["jp"], words, start)
        members, voices = singers.resolve(row["singer"], colours, codes)
        cues.append({"id": f"{id_prefix}-{key}-{row['row']:02d}", "kind": "song", "role": "main", "voices": voices, "singer": row["singer"], "colours": [colours[m] for m in members],
                     "source": row["jp"], "source_kf": marked, "target": row["en"], "start": round(start, 3), "end": round(max(end, start + 0.5), 3),
                     "speech_end": round(sung_end, 3), "timing_source": c["source"]})
    return cues, weak


def load_anchors(dirs, pattern, episode_name):
    anchors = {}
    for folder in dirs:
        for path in sorted(folder.glob(f"**/{pattern}")):
            doc = json.loads(path.read_text(encoding="utf-8"))
            if doc.get("episode", episode_name) == episode_name:
                anchors.setdefault(doc["segment"], {}).update({r["row"]: r["words"] for r in doc["rows"]})
    return anchors


def main():
    p = argparse.ArgumentParser()
    p.add_argument("episodes", type=Path, nargs="+")
    p.add_argument("--anchors", type=Path, action="append", default=[])
    p.add_argument("--anchor-glob", default="*_anchors.json")
    p.add_argument("--id-prefix", default="S")
    p.add_argument("--no-ass", action="store_true")
    p.add_argument("--slack", type=float, default=0.3)
    p.add_argument("--tail", type=float, default=0.3)
    p.add_argument("--join", type=float, default=0.8)
    p.add_argument("--min-duration", type=float, default=1.0)
    a = p.parse_args()
    for ep_dir in a.episodes:
        ep = Episode(ep_dir)
        out_dir = ep.build / "karaoke"
        rows = json.loads((out_dir / "manifest.json").read_text(encoding="utf-8"))["rows"]
        reviewed = out_dir / "reviewed.json"
        repairs = {(r["segment"], r["row"]): r["words"] for r in json.loads(reviewed.read_text(encoding="utf-8"))} if reviewed.exists() else {}
        anchors = load_anchors([d.resolve() for d in a.anchors], a.anchor_glob, ep.root.name)
        colours, codes = singers.load(ep.root)
        picks = match(rows, anchors, repairs, a.slack)
        cues, weak = build_cues(rows, picks, a.id_prefix, colours, codes, a.join, a.tail, a.min_duration)
        path = out_dir / "song_cues.json"
        path.write_text(json.dumps({"required": len(rows), "cued": len(cues), "check_by_eye": weak, "cues": cues}, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
        if not a.no_ass:
            compose_ass(ep.root, path, out_dir / "songs.ass", composer(ep.cfg, WORKSPACE))
        used = {s: sum(p_["source"] == s for p_ in picks) for s in SOURCES}
        print(ep.root.name, f"cued {len(cues)}/{len(rows)}", used, f"check {len(weak)}: {weak}")


if __name__ == "__main__":
    main()
