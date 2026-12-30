"""Short render of the delivery path (compose.py portraits pipe -> mpv/libass -> source audio), for song or any cue file.

Renders <seconds> of the episode from <start> (default 0) with the given cue file into <episode>/build/karaoke/proof/<name>.mp4 in a
throw-away stage, without touching build/layout outputs. A later start stages a trimmed source and shifts cue, telop and guest-reveal
times to match. Encoder libx264 (crf 18); a final delivery encoder differs, so this is a lifetime/sync proof, not a quality proof.
Needs mpv and ffmpeg on PATH, episode fonts/, assets/, build/src/{source_v.mp4,source.m4a}.
usage: python3 render_proof.py <episode_dir> <cue json> <seconds> <name> [start]
"""
import json
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path[:0] = [str(Path(__file__).resolve().parents[1])]

from fansub_lib import WORKSPACE, Episode
from stage import LINKED, composer, make_stage

LINKED_TRIMMED = ("assets", "fonts")


def clock(t):
    cs = round(t * 100)
    return f"{cs // 360000}:{cs // 6000 % 60:02d}:{cs // 100 % 60:02d}.{cs % 100:02d}"


def moved(start, end, offset, length):
    return (max(0.0, start - offset), end - offset) if end > offset and start < offset + length else None


def stage_offset(ep, stage, cues, seconds, offset, length):
    (stage / "build/src").mkdir()
    (stage / "build/telops").mkdir()
    subprocess.run(["ffmpeg", "-v", "error", "-ss", str(offset), "-i", str(ep.video), "-t", seconds, "-an", "-threads", "2",
                    "-c:v", "libx264", "-preset", "veryfast", "-crf", "16", str(stage / "build/src/source_v.mp4")], check=True, timeout=180)
    source = ep.build / "telops"
    rows = []
    for row in (r.split("\t") for r in (source / "telops_en.tsv").read_text(encoding="utf-8").splitlines()):
        if span := moved(float(row[0]), float(row[1]), offset, length):
            rows.append("\t".join([f"{span[0]:.3f}", f"{span[1]:.3f}", *row[2:]]))
    (stage / "build/telops/telops_en.tsv").write_text("\n".join(rows) + "\n", encoding="utf-8")
    head, body = (source / "telops.ass").read_text(encoding="utf-8").split("[Events]\n")
    form, *events = body.splitlines()
    kept = []
    for line in events:
        f = line.split(",", 9)
        times = [sum(float(v) * k for v, k in zip(t.split(":"), (3600, 60, 1))) for t in f[1:3]]
        if span := moved(*times, offset, length):
            f[1], f[2] = map(clock, span)
            kept.append(",".join(f))
    (stage / "build/telops/telops.ass").write_text("\n".join([head + "[Events]", form, *kept]) + "\n", encoding="utf-8")
    states = json.loads((source / "states_map.json").read_text(encoding="utf-8"))
    states["guest_first_visible"] = max(0.0, states["guest_first_visible"] - offset)
    (stage / "build/telops/states_map.json").write_text(json.dumps(states), encoding="utf-8")
    doc = json.loads(cues.read_text(encoding="utf-8"))
    doc["cues"] = [{**c, "start": span[0], "end": span[1]} for c in doc["cues"] if (span := moved(c["start"], c["end"], offset, length))]
    local = stage / "cues.json"
    local.write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
    return local


def main():
    ep = Episode(sys.argv[1])
    cues, seconds, name = Path(sys.argv[2]).resolve(), sys.argv[3], sys.argv[4]
    offset = float(sys.argv[5]) if len(sys.argv) > 5 else 0.0
    length = float(seconds)
    out = ep.build / "karaoke/proof" / f"{name}.mp4"
    out.parent.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=out.parent) as tmp:
        stage = Path(tmp) / ep.root.name
        make_stage(ep.root, stage, LINKED_TRIMMED if offset else LINKED)
        if offset:
            cues = stage_offset(ep, stage, cues, seconds, offset, length)
        compose = [sys.executable, str(composer(ep.cfg, WORKSPACE)), str(stage)]
        subprocess.run([*compose, "ass", str(cues)], check=True, timeout=60)
        video = Path(tmp) / "video.mkv"
        pipe = subprocess.Popen([*compose, "pipe", str(cues), "--seconds", seconds], stdout=subprocess.PIPE)
        subprocess.run(["mpv", "--no-config", "--no-audio", "--msg-level=all=warn", f"--sub-file={stage / 'build/layout/composed.ass'}", "--sub-ass=yes", f"--sub-fonts-dir={ep.fonts}",
                        "--ovc=libx264", "--ovcopts=crf=18,preset=veryfast,threads=2", "--of=matroska", "-o", str(video), "-"], stdin=pipe.stdout, check=True, timeout=240)
        if pipe.wait(timeout=30):
            sys.exit("compose.py pipe failed")
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(video), "-ss", str(offset), "-t", seconds, "-i", str(ep.audio), "-map", "0:v", "-map", "1:a",
                        "-c:v", "copy", "-c:a", "aac", "-shortest", str(out)], check=True, timeout=120)
    print(out)


if __name__ == "__main__":
    main()
