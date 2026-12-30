"""Decode a hardsubbed MP4 against its source: what the delivered file actually shows, with subtitle rendering never used.

The delivered picture and the source picture are differenced frame by frame over the dialogue block's area, so the source's own
burned-in captions cancel out. On every interior frame of every cue (0.05 s margin at each edge) each line of the cue must show
changed pixels (>= PRESENT) of which >= INK are within 45 of the cue's fill colour, in that line's own voice (an inline
`{\\rStyle}` switch assigns the second voice). On every frame outside all cues and outside graphics events the block area must be
unchanged (stray changed frames fail). Frames under graphics events are counted, not judged here (graphic_contain.py and
gate_motion.py own them). Also checked: exactly one h264 video and one aac audio stream at the configured size, and duration
within 0.15 s of the source.
This proves that coloured text of the right size is present where the ASS puts it, on every frame. It does not prove the right
words, the right speaker, translation quality or sync, and a dark fill over an equally dark background can fail although it
rendered. Inspect frames of every colour by eye.
Cue geometry comes from episode.json: speakers/both fills, layout {size, align (8 top-centre / 2 bottom), x, margin_v, overlap_y,
max_width, zones[{overlap_y}]}; cue lines come from the ASS (`Dialogue: 1,...` front layer with `\\pos(x,y)` and `\\N` line breaks).
The source defaults to episode.json `video` (relative to the episode directory), else build/src/source_v.mp4.
For a candidate variant, pass its frozen input.ass with --ass; Neutral uses variants.neutral_fill.
usage: uv run --no-project --with numpy python3 final_verify.py <episode_dir> [video.mp4] [--source source.mp4] [--ass input.ass]
"""
import json
import re
import subprocess
import sys
from pathlib import Path

import numpy as np

from fansub_lib import Episode, colour_rgb, probe_fps
from graphics_gate import seconds

CHANGED, MARGIN = 60, 0.05


def probe(path):
    return json.loads(subprocess.check_output(["ffprobe", "-v", "error", "-show_streams", "-show_format", "-of", "json", str(path)]))


def cues_from(ass, colours, look):
    size = look["size"]
    cues, graphics = [], []
    for line in Path(ass).read_text(encoding="utf-8").splitlines():
        if not line.startswith("Dialogue: "):
            continue
        layer, start, end, style, name, *_, text = line[10:].split(",", 9)
        if style.removesuffix("_Rim") not in colours:
            graphics.append((seconds(start), seconds(end)))
        elif layer == "1":
            y = round(float(re.search(r"\\pos\([\d.]+,([\d.]+)\)", text)[1]))
            pieces = re.sub(r"^{[^}]*}", "", text).split(r"\N")
            first, voice, lines = y if look["align"] == 8 else y - len(pieces) * size, style, []
            for index, piece in enumerate(pieces):
                switch = re.match(r"{\\r(\w+)}", piece)
                voice = switch[1].removesuffix("_Rim") if switch else voice
                lines.append({"top": first + index * size, "voice": voice, "bad": []})
            cues.append({"id": name, "a": seconds(start), "b": seconds(end), "lines": lines, "frames": 0})
    return cues, graphics


def main():
    args = sys.argv[1:]
    paths = {}
    for flag in ("--source", "--ass"):
        if flag in args:
            i = args.index(flag)
            paths[flag] = Path(args[i + 1])
            del args[i:i + 2]
    if not args:
        sys.exit(__doc__)
    ep = Episode(args[0])
    target = Path(args[1]) if len(args) > 1 else ep.mp4
    source_path = paths.get("--source") or (ep.root / ep.cfg["video"] if "video" in ep.cfg else ep.video)
    W, H = ep.cfg.get("size", [1920, 1080])
    area = (H / 480) ** 2
    present, ink_floor = round(150 * area), round(40 * area)
    fps = probe_fps(source_path)

    out, source = probe(target), probe(source_path)
    tracks = {s["codec_type"]: s for s in out["streams"]}
    picture = tracks["video"]
    if len(out["streams"]) != 2 or (picture["codec_name"], picture["width"], picture["height"], tracks["audio"]["codec_name"]) != ("h264", W, H, "aac"):
        sys.exit(f"expected one {W}x{H} h264 track and one aac track")
    length, expected = float(out["format"]["duration"]), float(source["format"]["duration"])
    if abs(length - expected) > 0.15:
        sys.exit(f"duration {length:.3f} != source {expected:.3f}")

    colours = {**ep.cfg["speakers"], "Both": ep.cfg["both"]}
    colours.setdefault("Neutral", {**ep.cfg["both"], "fill": ep.cfg.get("variants", {}).get("neutral_fill", "&H00C0C0C0&")})
    look = ep.cfg["layout"]
    size = look["size"]
    cues, graphics = cues_from(paths.get("--ass", ep.ass), colours, look)

    pad = round(size / 4)
    half = look["max_width"] // 2 + pad
    left, right = max(0, look["x"] - half), min(W, look["x"] + half)
    tops = [line["top"] for c in cues for line in c["lines"]]
    top = max(0, min([look["margin_v"], *tops]) - pad)
    bottom = min(H, max([look["overlap_y"] + size, *(z["overlap_y"] + size for z in look.get("zones", [])), *(t + size for t in tops)]) + pad)
    width, height = right - left, bottom - top

    crop = f"settb=1,setpts=N,format=rgb24,crop={width}:{height}:{left}:{top}"
    command = ["ffmpeg", "-nostdin", "-v", "error", "-xerror", "-threads", "2", "-i", str(target), "-threads", "2", "-i", str(source_path),
               "-filter_complex_threads", "2", "-filter_complex", f"[0:v]{crop},split[a][keep];[1:v]{crop}[s];[a][s]blend=all_mode=difference[d];[keep][d]vstack",
               "-fps_mode", "passthrough", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"]
    frame_bytes = width * height * 2 * 3
    frames, unchecked, stray = 0, 0, []
    with subprocess.Popen(command, stdout=subprocess.PIPE) as process:
        while len(buffer := process.stdout.read(frame_bytes)) == frame_bytes:
            t = frames / fps
            delivered, difference = np.frombuffer(buffer, np.uint8).reshape(2, height, width, 3)
            changed = difference.max(axis=2) > CHANGED
            for c in (c for c in cues if c["a"] + MARGIN < t < c["b"] - MARGIN):
                c["frames"] += 1
                for line in c["lines"]:
                    rows = slice(line["top"] - top + size // 4, line["top"] - top + size * 7 // 8)
                    mask = changed[rows]
                    fill = colour_rgb(colours[line["voice"]]["fill"])
                    ink = int((np.abs(delivered[rows][mask].astype(int) - fill).max(axis=1) < 45).sum())
                    if mask.sum() < present or ink < ink_floor:
                        line["bad"].append(round(t, 2))
            if not any(c["a"] - 0.1 < t < c["b"] + 0.1 for c in cues):
                if any(a - 0.1 < t < b + 0.1 for a, b in graphics):
                    unchecked += 1
                elif changed.sum() >= present:
                    stray.append(round(t, 2))
            frames += 1
        if process.wait():
            sys.exit("decode failed")
    unseen = [c["id"] for c in cues if not c["frames"]]
    failed = [f"{c['id']} {line['voice']} line {i + 1}: {len(line['bad'])}/{c['frames']} frames from {line['bad'][0]}"
              for c in cues for i, line in enumerate(c["lines"]) if line["bad"]]
    total = sum(c["frames"] * len(c["lines"]) for c in cues)
    bad = sum(len(line["bad"]) for c in cues for line in c["lines"])
    print(f"decoded {frames} frames, {length:.3f}s")
    print(f"cue line frames with text in cast fill {total - bad}/{total} over {len(cues)} cues; changed frames outside cues {len(stray)}; "
          f"frames with graphics only, not checked here {unchecked}")
    if not cues or unseen or failed or stray:
        sys.exit("\n".join([f"cues {len(cues)}, without interior frames {unseen[:20]}", *failed[:40], f"stray {stray[:20]}", "VERIFY FAILED"]))
    print("VERIFY PASSED")


if __name__ == "__main__":
    main()
