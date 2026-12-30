"""Write a made-up 12-second episode, so the route from reviewed lines to a finished MP4 can be tried without a model.

Draws the video (a picture, a name plate, a coloured speech caption), hums the audio, and writes what the speech model,
the text scan and your own review would have produced: whisper_words.json, curated_01.tsv, en_01.txt, ocr.json,
telops_en.tsv and telops_tracked.json. All names and lines are invented.
<font> is a .ttf or .otf with Japanese and Latin letters, for example M PLUS Rounded 1c or Noto Sans JP (both under the
SIL Open Font License). It is copied into <episode_dir>/fonts.
Then run: curated_to_cues.py, telop_signs.py, build.py, render.py (which runs gate.py first) and sweep.py.
usage: run.sh demo_episode.py <episode_dir> <font.ttf>
"""
import json
import shutil
import subprocess
import sys
from pathlib import Path

from fontTools.ttLib import TTFont
from PIL import Image, ImageDraw, ImageFont

FPS = 30000 / 1001
SECONDS = 12
W, H = 1920, 1080
ALICE, BOB, SIGN, EDGE = (180, 40, 110), (20, 110, 130), (170, 80, 30), (12, 12, 18)
LINES = [
    (0.8, 2.6, "A", "m", "おはようございます", "Good morning."),
    (3.0, 5.4, "C", "m", "今日は紙飛行機を折ります", "Today we're folding paper planes."),
    (4.6, 5.0, "A", "o", "はい", "Yes!"),
    (6.0, 8.4, "A", "m", "いちばん遠くまで飛ばしましょう", "Let's see whose flies the farthest."),
    (9.2, 10.8, "C", "m", "また次回お会いしましょう", "See you next time."),
]
CAPTION = {"kind": "talk", "speaker": "Alice", "jp": LINES[3][4], "en": LINES[3][5], "frames": (180, 251)}
PLATE = {"kind": "plate_name", "speaker": "", "jp": "紙飛行機の時間", "en": "Paper Plane Hour", "frames": (30, 149)}


def ass(rgb):
    return "&H00{2:02X}{1:02X}{0:02X}&".format(*rgb)


def layer():
    img = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    return img, ImageDraw.Draw(img)


def background():
    img = Image.new("RGB", (W, H), (150, 200, 225))
    d = ImageDraw.Draw(img)
    d.rectangle((0, 640, W, H), fill=(120, 175, 105))
    d.ellipse((1500, 90, 1660, 250), fill=(250, 225, 140))
    d.polygon([(760, 470), (1180, 330), (940, 560)], fill=(245, 245, 240))
    d.polygon([(940, 560), (1180, 330), (985, 610)], fill=(205, 210, 215))
    return img


def caption(font):
    img, d = layer()
    at = (W // 2, 780)
    for width, colour in ((14, (255, 255, 255)), (7, EDGE), (3, ALICE)):
        d.text(at, CAPTION["jp"], font=font, anchor="mm", fill=colour, stroke_width=width, stroke_fill=colour)
    x0, y0, x1, y1 = d.textbbox(at, CAPTION["jp"], font=font, anchor="mm")
    return img, [x0, y0, x1 - x0, y1 - y0]


def plate(font):
    img, d = layer()
    x0, y0, x1, y1 = 90, 80, 90 + int(d.textlength(PLATE["jp"], font=font)) + 60, 170
    d.rectangle((x0 - 6, y0 - 6, x1 + 6, y1 + 6), fill=(240, 235, 220))
    d.rectangle((x0, y0, x1, y1), fill=SIGN)
    d.text(((x0 + x1) // 2, (y0 + y1) // 2), PLATE["jp"], font=font, anchor="mm", fill=(255, 255, 255))
    return img, [x0, y0, x1 - x0, y1 - y0]


def picture(ep, font_path):
    parts = ep / "build" / "demo"
    parts.mkdir(parents=True, exist_ok=True)
    background().save(parts / "background.png")
    boxes = []
    for name, (img, box) in (("caption", caption(ImageFont.truetype(font_path, 84))), ("plate", plate(ImageFont.truetype(font_path, 58)))):
        img.save(parts / f"{name}.png")
        boxes.append(box)
    graph = ("[0:v][1:v]overlay=enable='between(n,{},{})'[a];[a][2:v]overlay=enable='between(n,{},{})',"
             "scale=out_color_matrix=bt709:out_range=tv,format=yuv420p[v]").format(*CAPTION["frames"], *PLATE["frames"])
    stills = [x for name in ("background", "caption", "plate") for x in ("-loop", "1", "-framerate", "30000/1001", "-i", str(parts / f"{name}.png"))]
    subprocess.run(["ffmpeg", "-v", "error", "-y", *stills, "-filter_complex", graph, "-map", "[v]", "-frames:v", str(round(SECONDS * FPS)),
                    "-c:v", "libx264", "-preset", "veryfast", "-crf", "14", "-threads", "2", "-colorspace", "bt709", "-color_primaries", "bt709",
                    "-color_trc", "bt709", "-color_range", "tv", str(ep / "build/src/source_v.mp4")], check=True)
    return boxes


def sound(ep):
    tone = {"A": 330, "C": 196}
    parts = [f"0.2*sin(2*PI*{tone[code]}*t)*between(t,{a},{b})" for a, b, code, *_ in LINES]
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", f"aevalsrc='{'+'.join(parts)}':s=48000:d={SECONDS}",
                    "-c:a", "aac", "-b:a", "128k", str(ep / "build/src/source.m4a")], check=True)
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(ep / "build/src/source.m4a"), "-ac", "1", "-ar", "16000",
                    str(ep / "build/src/full_16k.wav")], check=True)


def words(start, end, text):
    pieces = [text[i:i + 2] for i in range(0, len(text), 2)]
    step = (end - start) / len(pieces)
    return [{"word": p, "start": round(start + i * step, 3), "end": round(start + (i + 1) * step, 3), "p": 0.9} for i, p in enumerate(pieces)]


def config(family):
    def style(name, size, outline):
        return f"Style: {name},{family},{size},&H00FFFFFF&,&H00FFFFFF&,&H00000000&,&H80000000&,0,0,0,0,100,100,0,0,1,{outline},0,2,10,10,10,1"

    def speaker(code, rgb, sung, anchor):
        return {"code": code, "anchor": [anchor], "sung": ass(sung), "fill": "&H00FFFFFF&", "edge": ass(rgb), "deep": ass([v // 3 for v in rgb]),
                "telop_fill": ass(rgb)}

    return {
        "output_stem": "demo", "title": "Demo", "source_url": "https://example.invalid/", "end_of_video": float(SECONDS),
        "speakers": {"Alice": speaker("A", ALICE, (255, 215, 235), LINES[0][:2]), "Bob": speaker("C", BOB, (205, 245, 250), LINES[1][:2])},
        "both": {"code": "B", "sung": "&H00FFE6E6&", "fill": "&H00FFFFFF&", "edge": "&H00A03C78&", "deep": "&H00501E3C&"},
        "layout": {"en_pos": [960, 1000], "jp_pos": [960, 1056], "overlap_pos": [2, 960, 930], "max_width": {"EN": 1760}, "sweep_band": [880, 1080]},
        "styles": [style("EN", 56, 4), style("JP", 34, 3), style("Overlap", 40, 3), style("Caption", 60, 4), style("Caption_Rim", 60, 8), style("Plate", 50, 0)],
        "segments": [], "signs": [], "asr_glossary": [], "match_aliases": [],
        "telop": {"styles": {"talk": "Caption", "plate_name": "Plate"}, "size": [0.7, 40, 80], "max_width": 1700, "avoid_top": 0,
                  "replace": ["plate_name"], "replace_style": "Plate", "replace_full": ["plate_name"], "replace_margin": 10, "dropped": []},
    }


def main():
    if len(sys.argv) != 3:
        sys.exit("usage: demo_episode.py <episode_dir> <font.ttf>")
    ep, font_path = Path(sys.argv[1]).resolve(), Path(sys.argv[2])
    if (ep / "episode.json").exists():
        sys.exit(f"{ep} already holds an episode")
    for folder in ("build/src", "build/frames", "fonts"):
        (ep / folder).mkdir(parents=True, exist_ok=True)
    shutil.copy(font_path, ep / "fonts")
    boxes = picture(ep, str(font_path))
    sound(ep)

    def write(name, data):
        (ep / name).write_text(data if isinstance(data, str) else json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")

    family = TTFont(font_path)["name"].getDebugName(1)
    write("episode.json", config(family))
    write("build/whisper_words.json", {"model": "made up", "segments": [{"start": a, "end": b, "text": jp, "words": words(a, b, jp)} for a, b, _, _, jp, _ in LINES]})
    write("build/curated_01.tsv", "".join(f"{code}\t{role}\t{jp}\n" for _, _, code, role, jp, _ in LINES))
    write("build/en_01.txt", "".join(f"{en}\n" for *_, en in LINES))
    signs = [{**sign, "box": box, "start": sign["frames"][0] / FPS, "end": (sign["frames"][1] + 1) / FPS} for sign, box in zip((CAPTION, PLATE), boxes)]
    write("build/telops_en.tsv", "".join("\t".join(map(str, (round(s["start"], 2), round(s["end"], 2), *s["box"], s["kind"], s["speaker"], s["jp"], s["en"]))) + "\n" for s in signs))
    write("build/ocr.json", {"step": 1, "frames": [{"t": t, "lines": [{"text": s["jp"], "box": s["box"]} for s in signs if s["start"] <= t < s["end"]]} for t in range(SECONDS)]})
    write("build/telops_tracked.json", [{"start": round(s["start"], 3), "end": round(s["end"], 3), "speaker": s["speaker"], "read": True, "box": s["box"], "kind": s["kind"],
                                         "speaker_tsv": s["speaker"], "jp": s["jp"], "en": s["en"], "fill": ass(ALICE if s["kind"] == "talk" else (255, 255, 255)),
                                         "edge": ass(EDGE), "rim": "&H00FFFFFF&"} for s in signs])
    print(ep, f"{SECONDS} s, {len(LINES)} lines, {len(signs)} on-screen texts, font family {family}")


if __name__ == "__main__":
    main()
