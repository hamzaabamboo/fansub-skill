"""Export checks on a delivered MP4: streams and faststart, every cue present in both SRTs and the ASS, and the
portraits and dialogue text at the boundary frames of every turn that differs from a previous delivered state.
Frames are read by seeking to each boundary; the file is never decoded end to end.

Paths come from episode.json `output_stem`: <stem>.mp4, <stem>.ass, <stem>.srt, <stem>.ja.srt, cues.json, build/timing_report.json,
build/layout/layout.json, build/telops/{states_map.json,telops_en.tsv}, build/src/source_v.mp4.
Without --previous-timing/--previous-cues every turn counts as changed (a full, slow check).
writes <episode>/build/export/{boundary_frames.tsv,text_frames.tsv,summary.json}
usage: uv run --no-project --with numpy --with pillow python3 export_check.py <episode_dir> [--previous-timing timing_report.json] [--previous-cues cues.json]
"""
import argparse
import json
import math
import re
import subprocess
import sys
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np

from portrait_common import OUT_H, OUT_W, cast_colours, clock_seconds, dialogue_events, end_card_spans, episode_context, first_frame, frame_at, lit_portraits, probe_box, rate_of, ring_masks, voices_of
from lifecycle import lit_end

CHANGE_FIELDS = ("disp_start", "disp_end", "portrait_end")
CONTENT_FIELDS = ("speaker", "voices", "source", "target")
TEXT_PRESENT = 0.06
NEIGHBOUR_MS, NEIGHBOUR_X, NEIGHBOUR_Y = 70, 700, 130


def load_cues(path):
    return {c["id"]: c for c in json.loads(Path(path).read_text(encoding="utf-8"))["cues"]}


def changed_turns(timing, cues, lit_of, before, old):
    return {k for k, t in timing.items() if k not in before or lit_of[k] != before[k].get("portrait_end", before[k]["disp_end"])
            or any(t.get(f) != before[k].get(f) for f in CHANGE_FIELDS) or (bool(old) and any(cues[k].get(f) != (old.get(k) or {}).get(f) for f in CONTENT_FIELDS))}


def grab(path, start, count, scale, rate):
    run = subprocess.run(["ffmpeg", "-hide_banner", "-nostats", "-threads", "1", "-copyts", "-ss", f"{max(0, float(start / rate) - 0.012):.4f}", "-i", str(path), "-frames:v", str(count),
                          "-vf", scale + "showinfo", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"], capture_output=True, check=True)
    times = [float(t) for t in re.findall(r"pts_time:\s*([0-9.]+)", run.stderr.decode())]
    frames = np.frombuffer(run.stdout, np.uint8).reshape(-1, OUT_H, OUT_W, 3)
    assert len(frames) == count and len(times) >= count, (path.name, start, len(frames))
    assert [round(t * float(rate)) for t in times[:count]] == list(range(start, start + count)), (path.name, start)
    return frames


def faststart(video):
    atoms, at, size = [], 0, video.stat().st_size
    with video.open("rb") as handle:
        while at < size and "mdat" not in atoms:
            handle.seek(at)
            header = handle.read(16)
            length = int.from_bytes(header[:4], "big")
            atoms.append(header[4:8].decode("latin-1"))
            at += int.from_bytes(header[8:16], "big") if length == 1 else length or size
    return "moov" in atoms and atoms.index("moov") < atoms.index("mdat")


def srt_coverage(path, spans):
    stamp = lambda s: round(clock_seconds(s.replace(",", ".")) * 100)
    blocks = path.read_text(encoding="utf-8").strip().split("\n\n")
    found = Counter(tuple(stamp(x) for x in b.split("\n")[1].split(" --> ")) for b in blocks)
    return {"blocks": len(blocks), "cue_spans_present": sum((found & spans).values())}


def main():
    p = argparse.ArgumentParser()
    p.add_argument("episode", type=Path)
    p.add_argument("--previous-timing", type=Path)
    p.add_argument("--previous-cues", type=Path)
    a = p.parse_args()
    ep, lay, key = episode_context(a.episode)
    rate = rate_of(ep)
    video, source = ep.mp4, ep.video
    ass_events = dialogue_events(ep.ass)
    events = [(round(e["start"] * 1000), round(e["end"] * 1000), voices_of(e["name"].split("+")) - {"Song"}, e["x"], e["y"]) for e in ass_events]
    cues = load_cues(ep.root / "cues.json")
    timing = load_cues(ep.build / "timing_report.json")
    before = load_cues(a.previous_timing) if a.previous_timing else {}
    old = load_cues(a.previous_cues) if a.previous_cues else {}
    lit_of = {k: lit_end(t, cues[k].get("kind", "speech")) for k, t in timing.items()}
    changed = changed_turns(timing, cues, lit_of, before, old)
    cards = end_card_spans(ep)
    order, colour, rings = lay["order"][key], cast_colours(lay), ring_masks(lay)
    edges = {}
    for e in events:
        for ms in e[:2]:
            edges.setdefault(first_frame(ms, rate), []).append(e)
    at_frame = lambda t: frame_at(t, rate)
    spans_lit = [(at_frame(timing[k]["disp_start"]), at_frame(lit_of[k]), voices_of(c.get("voices", c.get("speaker"))) & set(colour)) for k, c in cues.items()]
    for _, end, _ in spans_lit:
        edges.setdefault(end, [])
    focus = {at_frame(t) for k in changed for t in (timing[k]["disp_start"], timing[k]["disp_end"], lit_of[k])}

    def look(item):
        edge, here = item
        start = max(0, edge - 2)
        frames = grab(video, start, 4, "", rate)
        plain = grab(source, start, 4, f"scale={OUT_W}:{OUT_H},", rate) if edge in focus else None
        portraits, text = [], []
        for i, frame in enumerate(frames):
            k = start + i
            ms = k * 1000 / rate
            zone = "end" if any(at_frame(s) <= k < at_frame(e) for s, e in cards) else "default"
            lit = lit_portraits(frame, rings[zone], order, colour)
            expected = set().union(*(voices for first, last, voices in spans_lit if first <= k < last), set())
            portraits.append((edge, k, expected, lit))
            if plain is None:
                continue
            for e in here:
                area = probe_box(e[3], e[4])
                if any(o is not e and o[0] < e[1] + NEIGHBOUR_MS and e[0] - NEIGHBOUR_MS < o[1] and abs(o[3] - e[3]) < NEIGHBOUR_X and abs(o[4] - e[4]) < NEIGHBOUR_Y
                       for o in events if o[0] <= ms + NEIGHBOUR_MS and ms - NEIGHBOUR_MS < o[1]):
                    continue
                x0, y0, x1, y1 = area
                diff = np.abs(frame[y0:y1, x0:x1].astype(int) - plain[i][y0:y1, x0:x1].astype(int)).sum(axis=2)
                text.append((edge, k, e[0] <= ms < e[1], float(np.mean(diff > 120)), area))
        return portraits, text

    with ThreadPoolExecutor(2) as pool:
        results = list(pool.map(look, sorted((k, v) for k, v in edges.items() if k in focus)))
    portraits = [r for pr, _ in results for r in pr]
    text = [r for _, t in results for r in t]
    unique = {r[1]: r for r in portraits}
    bad = [r for r in unique.values() if r[2] != r[3]]
    wrong = [r for r in text if (r[3] > TEXT_PRESENT) != r[2]]
    probe = json.loads(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "stream=codec_name,width,height,r_frame_rate:format=duration,size", "-of", "json", str(video)], capture_output=True, text=True, check=True).stdout)
    shown = Counter((round(e["start"] * 100), round(e["end"] * 100)) for e in ass_events)
    spans = Counter((round(timing[k]["disp_start"] * 100), round(timing[k]["disp_end"] * 100)) for k in cues)
    srt = {kind: srt_coverage(ep.root / f"{ep.stem}{kind}", spans) for kind in (".srt", ".ja.srt")}
    out = ep.build / "export"
    out.mkdir(exist_ok=True)
    (out / "boundary_frames.tsv").write_text("edge_frame\tframe\tpts\texpected\tlit\tmatch\n" + "".join(
        f"{e}\t{k}\t{float(k / rate):.4f}\t{'+'.join(sorted(x)) or '-'}\t{'+'.join(sorted(y)) or '-'}\t{int(x == y)}\n" for e, k, x, y in portraits), encoding="utf-8")
    (out / "text_frames.tsv").write_text("edge_frame\tframe\texpected\tdiff\tx0\ty0\tx1\ty1\n" + "".join(
        f"{e}\t{k}\t{int(x)}\t{v:.4f}\t" + "\t".join(map(str, area)) + "\n" for e, k, x, v, area in text), encoding="utf-8")
    summary = {"video": video.name, "bytes": video.stat().st_size, "duration": float(probe["format"]["duration"]), "streams": probe["streams"], "faststart": faststart(video),
               "cues": len(cues), "ass_dialogue_spans_present": sum((shown & spans).values()), "srt": srt, "changed_turns": len(changed), "changed_boundary_frames": len(focus & edges.keys()),
               "portrait_frames_ok": len(unique) - len(bad), "portrait_frames": len(unique), "text_checks_ok": len(text) - len(wrong), "text_checks": len(text),
               "text_present_min": min((r[3] for r in text if r[2]), default=None), "text_absent_max": max((r[3] for r in text if not r[2]), default=None)}
    (out / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False))
    for e, k, x, y in bad[:12]:
        print("   portrait frame", k, round(float(k / rate), 4), "expected", sorted(x), "lit", sorted(y))
    for r in wrong[:12]:
        print("   text frame", r[1], round(float(r[1] / rate), 4), "expected", r[2], "diff", round(r[3], 3))


if __name__ == "__main__":
    main()
