"""Four round portraits from an episode photo, in its configured order, on the full-size source
(speaker lit, video layer) and outlined English over smaller Japanese (ASS).
Read references/portrait-compositor.md for the configuration and cue contracts.

usage: python3 compose.py <episode_dir> preview <seconds> <out.png> --line "main|Speaker[+Speaker]|EN|JP" [--line "overlap|..."] [--line "song|...|EN|JP"]
       python3 compose.py <episode_dir> ass <cues.json> [--timing timing_report.json]   # build/layout/composed.ass = telops + dialogue
       python3 compose.py <episode_dir> pipe <cues.json> [--timing timing_report.json] [--start S] [--seconds N]   # y4m with portraits on stdout, from the frame at S
"""
import argparse
import itertools
import json
import math
import re
import subprocess
import sys
from fractions import Fraction
from pathlib import Path

from PIL import Image, ImageDraw, ImageEnhance, ImageFont

from lifecycle import lit_end

NO_LINE_START = set("、。！？!?）」』")
PHRASE_END = re.compile(r"(?<=[、。！？!? ])")
TAGS = re.compile(r"{[^}]*}")
KARAOKE = re.compile(r"{\\k[fo]?\d+}")
SYLLABLE = re.compile(r"(?:{[^}]*})*[^{]+")

p = argparse.ArgumentParser()
p.add_argument("episode", type=Path)
sub = p.add_subparsers(dest="mode", required=True)
pv = sub.add_parser("preview")
pv.add_argument("time", type=float)
pv.add_argument("out", type=Path)
pv.add_argument("--line", action="append", default=[])
for mode in ("ass", "pipe"):
    m = sub.add_parser(mode)
    m.add_argument("cues", type=Path)
    m.add_argument("--timing", type=Path)
    m.add_argument("--seconds", type=float)
    m.add_argument("--start", type=float, default=0.0)
a = p.parse_args()

ep = a.episode.resolve()
LAY = json.loads((ep / "build/layout/layout.json").read_text(encoding="utf-8"))
FONT = ep / LAY["font"]
BUBBLE = LAY["bubble"]
FACE = ImageFont.truetype(str(FONT), 100)
work = ep / "build/layout/bubbles"
work.mkdir(parents=True, exist_ok=True)
telops = [r.split("\t") for r in (ep / "build/telops/telops_en.tsv").read_text(encoding="utf-8").splitlines()]
end_spans = [(float(r[0]), float(r[1])) for r in telops if r[6] == "card"]
MAPPING = json.loads((ep / "build/telops/states_map.json").read_text(encoding="utf-8"))
EPISODE, GUEST, GUEST_FROM = str(MAPPING["episode"]), LAY["guest_name"], MAPPING.get("guest_first_visible")
if not isinstance(GUEST_FROM, (int, float)):
    sys.exit(f"{ep.name}: set guest_first_visible in build/telops/states_map.json to the verified time {GUEST} first appears, then rerun portrait_signs.py")
ORDER = LAY["order"][EPISODE]
zones = BUBBLE["zones"].values()
cx, cy, _ = BUBBLE["circle"]
ox, oy = min(z["x"] for z in zones), min(z["y"] for z in zones) - cy
layer_size = (max(z["x"] + 3 * z["pitch"] for z in zones) + BUBBLE["size"][0] - ox, max(z["y"] for z in zones) - cy + BUBBLE["size"][1] - oy)
layer_size = tuple(v + v % 2 for v in layer_size)


def zone(t):
    return "end" if any(s <= t < e for s, e in end_spans) else "default"


def portrait(name, scale=4):
    h = LAY["heads"][name]
    w, ht = BUBBLE["size"]
    x, y, r = (v * scale for v in BUBBLE["circle"])
    ring = BUBBLE["ring"] * scale
    im = Image.new("RGBA", (w * scale, ht * scale))
    d = ImageDraw.Draw(im)
    d.ellipse([x - r - 3 * scale, y - r - 3 * scale, x + r + 5 * scale, y + r + 6 * scale], fill=(0, 0, 0, 110))
    d.ellipse([x - r, y - r, x + r, y + r], fill=h["colour"])
    inner = r - ring
    fx, fy, side = LAY["photos"][EPISODE][name]
    face = Image.open(ep / LAY["portrait_image"]).convert("RGBA").crop((fx - side // 2, fy - side // 2, fx + side // 2, fy + side // 2))
    plate = Image.new("RGBA", face.size, "white")
    plate.alpha_composite(face)
    mask = Image.new("L", (inner * 2, inner * 2))
    ImageDraw.Draw(mask).ellipse([0, 0, inner * 2 - 1, inner * 2 - 1], fill=255)
    im.paste(plate.resize((inner * 2, inner * 2), Image.LANCZOS), (x - inner, y - inner), mask)
    font = ImageFont.truetype(str(FONT), BUBBLE["tag_size"] * scale)
    at = (x, BUBBLE["tag_y"] * scale)
    d.text(at, h["name"], font=font, anchor="mm", fill=h["colour"], stroke_width=8 * scale, stroke_fill=h["colour"])
    d.text(at, h["name"], font=font, anchor="mm", fill="white", stroke_width=2 * scale, stroke_fill="#140e18")
    return im.resize((w, ht), Image.LANCZOS)


def idle(im):
    k = BUBBLE["idle"]
    out = ImageEnhance.Brightness(ImageEnhance.Color(im.convert("RGB")).enhance(k["saturation"])).enhance(k["brightness"]).convert("RGBA")
    out.putalpha(im.getchannel("A"))
    small = out.resize(tuple(round(v * k["scale"]) for v in out.size), Image.LANCZOS)
    frame = Image.new("RGBA", im.size)
    frame.alpha_composite(small, ((im.width - small.width) // 2, round(cy * (1 - k["scale"]))))
    return frame


def layer(state):
    active, key, guest = state
    path = work / f"{'_'.join(active) or 'none'}_{key}_{int(guest)}.png"
    if not path.exists():
        z, im = BUBBLE["zones"][key], Image.new("RGBA", layer_size)
        fit = min(1, z["pitch"] / 232)
        for i, name in enumerate(ORDER):
            if name == GUEST and not guest:
                continue
            face = portrait(name)
            if name not in active:
                face = idle(face)
            face = face.resize(tuple(round(v * fit) for v in face.size), Image.LANCZOS)
            im.alpha_composite(face, (z["x"] + i * z["pitch"] - ox + (BUBBLE["size"][0] - face.width) // 2, z["y"] - oy - round(cy * fit)))
        im.save(path)
    return path


def load_cues():
    cues = json.loads(a.cues.read_text(encoding="utf-8"))["cues"]
    timing = {c["id"]: c for c in json.loads(a.timing.read_text(encoding="utf-8"))["cues"]} if a.timing else {}
    for c in cues:
        t = {**c, **timing.get(c["id"], {})}
        yield {"id": c["id"], "slot": "main" if t.get("role", "main") == "main" else "overlap", "kind": c.get("kind", "speech"), "voices": c.get("voices", c.get("speaker")),
               "en": c.get("target", ""), "jp": c.get("source", ""), "jp_kf": c.get("source_kf"), "colours": c.get("colours"), "from": t.get("disp_start", t.get("start")), "to": t.get("disp_end", t.get("end")),
               "voice_to": lit_end(t, c.get("kind", "speech"))}


def checked(c):
    voices = [c["voices"]] if isinstance(c["voices"], str) else c["voices"]
    known = isinstance(voices, list) and all(v in LAY["heads"] for v in voices) and len(set(voices)) == len(voices)
    if c["kind"] not in ("speech", "song") or not known or (c["kind"] == "speech" and not voices):
        sys.exit(f"cue {c.get('id', c['en'])}: kind {c['kind']!r} with voices {c['voices']!r}; name the verified cast IDs (README.md cue schema)")
    if GUEST in voices and c["from"] < GUEST_FROM:
        sys.exit(f"cue {c.get('id', c['en'])}: {GUEST} speaks at {c['from']} before guest_first_visible {GUEST_FROM}")
    return {**c, "voices": voices}


def measure(text, size):
    return FACE.getlength(TAGS.sub("", text)) * size / sum(FACE.getmetrics())


def wrap(tokens, sep, size, width):
    lines = []
    for token in tokens:
        joined = f"{lines[-1]}{sep}{token}" if lines else token
        if lines and (TAGS.sub("", token) in NO_LINE_START or measure(joined, size) <= width):
            lines[-1] = joined
        else:
            lines.append(token)
    return lines


def block(c, width, scale):
    en_size, jp_size = (BUBBLE[k] * scale for k in ("dialogue_en_size", "dialogue_jp_size"))
    en = wrap(c["en"].split(), " ", en_size, width)
    phrases = SYLLABLE.findall(c["jp_kf"]) if c.get("jp_kf") else [
        part for phrase in PHRASE_END.split(c["jp"]) for part in (list(phrase) if measure(phrase, jp_size) > width else [phrase]) if part]
    jp = wrap(phrases, "", jp_size, width)
    body = f"{{\\fs{en_size:g}}}" + "\\N".join(en) + (f"\\N{{\\fs{jp_size:g}}}" + "\\N".join(jp) if jp else "")
    return body, max(measure(line, size) for lines, size in ((en, en_size), (jp, jp_size)) for line in lines), len(en) * en_size + len(jp) * jp_size


def hit(a, b):
    return a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3]


def place(cues):
    cues = [checked(c) for c in cues]
    placed, pad, right = [], BUBBLE["text_pad"], BUBBLE["text_margin_right"]
    for c in sorted(cues, key=lambda c: (c["slot"] != "main", c["from"])):
        z = BUBBLE["zones"][zone(c["from"])]
        source = [(float(r[0]), float(r[1]), *map(int, r[2:6])) for r in telops]
        taken = [p["box"] for p in placed if p["from"] < c["to"] and c["from"] < p["to"]]
        taken += [(bx, by, bx + bw, by + bh) for s, e, bx, by, bw, bh in source if s < c["to"] and c["from"] < e]
        taken += [(bx, by, bx + bw, by + bh) for bx, by, bw, bh in BUBBLE["reserved"]]
        bottoms = sorted({z["bottom"], *(t[1] - pad for t in taken if t[1] - pad < z["bottom"])}, reverse=True)
        for scale, y, left in itertools.product(BUBBLE["text_scales"], bottoms, z["columns"]):
            body, w, h = block(c, 1920 - left - right - 2 * pad, scale)
            x = (left + 1920 - right) // 2
            box = (x - w / 2 - pad, y - h - pad, x + w / 2 + pad, y + pad)
            if box[1] >= 0 and not any(hit(box, t) for t in taken):
                placed.append({**c, "x": x, "y": round(y), "body": body, "box": box, "scale": scale})
                break
        else:
            sys.exit(f"no free dialogue position for cue {c.get('id', c['en'])} at {c['from']}")
    return sorted(placed, key=lambda c: c["from"])


def bgr(colour):
    return f"&H{colour[5:7]}{colour[3:5]}{colour[1:3]}&".upper()


def ass_events(c, start="0:00:00.00", end="0:00:10.00"):
    order = list(LAY["member_colours"].values())
    colours = c.get("colours") or sorted((LAY["heads"][v]["colour"] for v in c["voices"]), key=order.index) or [LAY["group_colour"]]
    style, name = "Song" if c["kind"] == "song" else "EN", "+".join(c["voices"]) or "Song"
    head = f"\\an2\\pos({c['x']},{c['y']})\\q2"
    layer_no = 5 if c["slot"] == "main" else 7
    body = c["body"].removeprefix("{")
    left, step = c["box"][0] + BUBBLE["text_pad"], (c["box"][2] - c["box"][0] - 2 * BUBBLE["text_pad"]) / len(colours)
    clips = [""] if len(colours) == 1 else [f"\\clip({round(left + i * step) if i else 0},0,{round(left + (i + 1) * step) if i + 1 < len(colours) else 1920},1080)" for i in range(len(colours))]
    return [f"Dialogue: {layer_no},{start},{end},{style}_Rim,{name},0,0,0,,{{{head}{clip}\\3c{bgr(colour)}}}{{{KARAOKE.sub('', body)}" for clip, colour in zip(clips, colours)] + [
        f"Dialogue: {layer_no + 1},{start},{end},{style},{name},0,0,0,,{{{head}}}{{{body}"]


def clock(t):
    cs = round(t * 100)
    return f"{cs // 360000}:{cs // 6000 % 60:02d}:{cs // 100 % 60:02d}.{cs % 100:02d}"


def telop_ass():
    head, body = (ep / "build/telops/telops.ass").read_text(encoding="utf-8").split("[Events]\n")
    fmt, *events = body.splitlines()
    return head + "[Events]\n" + fmt, events


def ffmpeg(video_args, layer_args, tail, out_args):
    graph = (f"[1:v]scale=out_color_matrix=bt709:out_range=tv,format=yuva420p[lay];"
             f"[0:v][lay]overlay={ox}:{oy}:eof_action=repeat,{tail}[v]")
    threads = "1" if a.mode == "preview" else "2"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-filter_complex_threads", threads, "-threads", threads, *video_args, "-i", str(ep / "build/src/source_v.mp4"),
                    *layer_args, "-filter_complex", graph, "-map", "[v]", *out_args], check=True)


def first_frame(t, rate):
    return math.ceil(round(t * 100) * 10 * rate / 1000)


def timeline(cues, start=0.0):
    probe = json.loads(subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=r_frame_rate:format=duration", "-of", "json", str(ep / "build/src/source_v.mp4")],
                                      capture_output=True, text=True, check=True).stdout)
    rate = Fraction(probe["streams"][0]["r_frame_rate"])
    total = round(float(probe["format"]["duration"]) * rate)
    begin = round(start * rate)
    frame = lambda t: min(first_frame(t, rate), total)
    live = [(frame(c["from"]), frame(c["voice_to"]), c["voices"]) for c in cues]
    ends = [(frame(s), frame(e)) for s, e in end_spans]
    guest = frame(GUEST_FROM)
    edges = sorted({begin, total, *(n for n in (guest, *(n for s, e, _ in live for n in (s, e)), *(n for span in ends for n in span)) if n > begin)})
    micros = lambda n: round(n * 1000000 / rate)
    lines = ["ffconcat version 1.0"]
    for s, e in zip(edges, edges[1:]):
        voices = tuple(sorted({v for first, last, names in live if first <= s < last for v in names}))
        key = "end" if any(first <= s < last for first, last in ends) else "default"
        lines += [f"file '{layer((voices, key, s >= guest)).name}'", f"option framerate {rate}", f"duration {(micros(e) - micros(s)) / 1000000:.6f}"]
    lines += lines[-3:-1]
    (work / "layer.ffconcat").write_text("\n".join(lines) + "\n", encoding="utf-8")
    return work / "layer.ffconcat", begin / rate


if a.mode != "ass":
    for stale in work.glob("*.png"):
        stale.unlink()

if a.mode == "pipe":
    limit = ["-t", str(a.seconds)] if a.seconds else []
    layers, first = timeline([checked(c) for c in load_cues()], a.start)
    seek = ["-ss", f"{float(first) - 0.005:.6f}"] if first else []
    ffmpeg(seek, ["-f", "concat", "-safe", "0", "-i", str(layers)], "format=yuv420p", [*limit, "-f", "yuv4mpegpipe", "-"])
    sys.exit()

if a.mode == "ass":
    head, events = telop_ass()
    for c in place(load_cues()):
        events += ass_events(c, clock(c["from"]), clock(c["to"]))
    out = ep / "build/layout/composed.ass"
    out.write_text("\n".join([head, *events]) + "\n", encoding="utf-8")
    print(out, len(events), "events")
    sys.exit()


def seconds(stamp):
    h, m, s = stamp.split(":")
    return int(h) * 3600 + int(m) * 60 + float(s)


lines = [dict(zip(("slot", "voices", "en", "jp"), item.split("|", 3))) for item in a.line]
for c in lines:
    c.update(kind="song" if c["slot"] == "song" else "speech", slot="overlap" if c["slot"] == "overlap" else "main",
             voices=c["voices"].split("+") if c["voices"] else [], **{"from": a.time, "to": a.time + 1})
placed = place(lines)
state = (tuple(sorted({v for c in placed for v in c["voices"]})), zone(a.time), a.time >= GUEST_FROM)
plate = work / "preview_plate.png"
ffmpeg(["-ss", f"{a.time:.3f}"], ["-i", str(layer(state))], "scale=in_color_matrix=bt709:in_range=tv,format=rgb24", ["-frames:v", "1", "-threads", "1", str(plate)])
head, events = telop_ass()
live = []
for line in events:
    f = line.split(",", 9)
    if seconds(f[1]) <= a.time < seconds(f[2]):
        f[1], f[2], f[9] = "0:00:00.00", "0:00:10.00", re.sub(r"\\fad\(\d+,\d+\)", "", f[9])
        live.append(",".join(f))
for c in placed:
    live += ass_events(c)
    print(c["slot"], c["voices"], "scale", c["scale"], "box", [round(v) for v in c["box"]])
ass = work / "preview.ass"
ass.write_text("\n".join([head, *live]) + "\n", encoding="utf-8")
subprocess.run(["mpv", "--no-config", "--really-quiet", "--no-audio", "--vd-lavc-threads=1", "--frames=1", "--of=image2", "--ovc=png", f"--sub-file={ass}", "--sub-ass=yes",
                f"--sub-fonts-dir={FONT.parent}", "-o", str(a.out), str(plate)], check=True)
print(a.out, len(live), "events")
