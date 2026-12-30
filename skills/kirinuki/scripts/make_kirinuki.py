"""Render a clip spec to one 1280x720 mp4: banner, context note, coloured subtitles, header cards, hard cuts.

Text is drawn to PNGs with Pillow and laid over the picture, so ffmpeg needs neither the subtitles nor the drawtext
filter. A source without a picture is shown over its `background` image, or over a dark card. Other shapes than 16:9
get black bars.
Spec: {"sources": {name: {"path", "background"?}}, "speakers": {code: {"label", "color"}}, "clips": [...],
"crf"?: 20, "fonts"?: {"bold", "medium"}, "time_label"?: "本編", "intro"?/"outro"?: [lines], "only"?: [clip ids]}
Clip: {"id", "src", "label", "tag", "note"?, "color"?, "start" and "end" or "ranges": [[a, b], ...],
"cues": [[start, end, speaker, text], ...]}, all times in seconds of the source. Header card: {"id", "card": [title,
hosts, gist], "color"?, "seconds"?: 4}. Speaker `U` is unattributed, `S` a sound such as （悲鳴）.
Fonts: spec `fonts`, else KIRINUKI_FONT and KIRINUKI_FONT_MEDIUM, else the first known Japanese system font.
"""
import os
import subprocess
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

from kirinuki_lib import clock, length_of, parser, ranges_of, read_json

W, H = 1280, 720
RATE = "30000/1001"
ACCENT, DARK = "#ff3d8b", "#0d0d12"
SPEAKERS = {"U": {"label": "", "color": "#333333"}, "S": {"label": "", "color": "#000000"}}
FONTS = {
    "bold": ["/System/Library/Fonts/ヒラギノ角ゴシック W8.ttc", "/usr/share/fonts/opentype/noto/NotoSansCJK-Black.ttc",
             "/usr/share/fonts/noto-cjk/NotoSansCJK-Black.ttc", "C:/Windows/Fonts/YuGothB.ttc"],
    "medium": ["/System/Library/Fonts/ヒラギノ角ゴシック W6.ttc", "/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc",
               "/usr/share/fonts/noto-cjk/NotoSansCJK-Bold.ttc", "C:/Windows/Fonts/YuGothM.ttc"],
}
ENVIRONMENT = {"bold": "KIRINUKI_FONT", "medium": "KIRINUKI_FONT_MEDIUM"}


def text_w(draw, text, font):
    return draw.textbbox((0, 0), text, font=font)[2]


def remap(t, ranges, snap):
    before = 0.0
    for i, (a, b) in enumerate(ranges):
        if t < a:
            return before if snap == "next" else max(0.0, before - 0.01) if i else 0.0
        if t <= b:
            return before + t - a
        before += b - a
    return before


def wrap(draw, text, font, width):
    out, current = [], ""
    for ch in text:
        if current and text_w(draw, current + ch, font) > width:
            out.append(current)
            current = ""
        current += ch
    return out + [current]


def has_video(path):
    codec = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v", "-show_entries", "stream=codec_name",
                            "-of", "csv=p=0", path], capture_output=True, text=True).stdout.strip()
    return bool(codec) and codec not in ("mjpeg", "png")


def ffmpeg(*args, out):
    out = Path(out)
    unfinished = out.with_name(f"unfinished_{out.name}")
    subprocess.run(["ffmpeg", "-v", "error", "-y", *args, str(unfinished)], check=True)
    return unfinished.replace(out)


class Renderer:
    def __init__(self, spec, work):
        self.spec = spec
        self.work = Path(work).resolve()
        self.work.mkdir(parents=True, exist_ok=True)
        self.speakers = {**SPEAKERS, **spec.get("speakers", {})}
        self.paths = {weight: self.find_font(weight) for weight in FONTS}
        self.encoder = ["-c:v", "libx264", "-preset", "veryfast", "-crf", str(spec.get("crf", 20)), "-threads", "4",
                        "-c:a", "aac", "-b:a", "160k", "-ar", "48000", "-ac", "2"]

    def find_font(self, weight):
        chosen = self.spec.get("fonts", {}).get(weight) or os.environ.get(ENVIRONMENT[weight])
        path = chosen or next((p for p in FONTS[weight] if Path(p).exists()), None)
        if not path or not Path(path).exists():
            raise SystemExit(f"no {weight} font{f' at {path}' if path else ''}: set `fonts` in the spec or {ENVIRONMENT[weight]}")
        return path

    def font(self, weight, size):
        return ImageFont.truetype(self.paths[weight], size)

    def shrink(self, draw, weight, lines, size, smallest, width):
        while size > smallest and max(text_w(draw, line, self.font(weight, size)) for line in lines) > width:
            size -= 1
        return size

    def banner(self, clip, path):
        img = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        d = ImageDraw.Draw(img)
        color = clip.get("color", ACCENT)
        d.rectangle((0, 0, W, 64), fill=(10, 10, 14, 230))
        d.rectangle((0, 64, W, 70), fill=color)
        big, small = self.font("bold", 30), self.font("medium", 20)
        badge = f"#{clip['id']}"
        d.rounded_rectangle((14, 10, 34 + text_w(d, badge, big), 56), 8, fill=color)
        d.text((24, 13), badge, font=big, fill="#111111")
        at = f"{self.spec.get('time_label', '本編')} {clock(ranges_of(clip)[0][0])}".strip()
        meta = "  |  ".join(x for x in (clip.get("label", ""), at) if x)
        right = W - 18 - text_w(d, meta, small)
        d.text((right, 22), meta, font=small, fill=color)
        x = 58 + text_w(d, badge, big)
        size = self.shrink(d, "bold", [clip["tag"]], 30, 16, right - 24 - x)
        d.text((x, 13 + (30 - size) // 2), clip["tag"], font=self.font("bold", size), fill="white")
        if clip.get("note"):
            self.note(d, clip["note"], color)
        shade = Image.new("RGBA", (W, 190), (0, 0, 0, 0))
        lines = ImageDraw.Draw(shade)
        for y in range(190):
            lines.line((0, y, W, y), fill=(0, 0, 0, min(235, int(y * 3.2))))
        img.alpha_composite(shade, (0, H - 190))
        img.save(path)

    def note(self, d, text, color):
        font = self.font("medium", 22)
        lines = [line for part in text.split("\n") for line in wrap(d, part, font, 1180)]
        bottom = 96 + 32 * len(lines)
        d.rounded_rectangle((14, 80, 50 + max(text_w(d, line, font) for line in lines), bottom), 8, fill=(0, 0, 0, 185))
        d.rectangle((14, 80, 20, bottom), fill=color)
        for i, line in enumerate(lines):
            d.text((32, 88 + 32 * i), line, font=font, fill="white" if i else color)

    def subtitle(self, who, text, path):
        img = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        d = ImageDraw.Draw(img)
        speaker, lines = self.speakers[who], text.split("\n")
        size = self.shrink(d, "bold", lines, 54, 28, W - 80)
        font, step = self.font("bold", size), size + 18
        top = H - 40 - step * len(lines)
        for i, line in enumerate(lines):
            at = ((W - text_w(d, line, font)) // 2, top + step * i)
            fill = "#ffe14d" if who == "S" else "white"
            d.text(at, line, font=font, fill=fill, stroke_width=14, stroke_fill="#000000")
            d.text(at, line, font=font, fill=fill, stroke_width=7, stroke_fill=speaker["color"])
        if speaker["label"]:
            small, x = self.font("medium", 24), (W - text_w(d, lines[0], font)) // 2
            d.rounded_rectangle((x, top - 38, x + text_w(d, speaker["label"], small) + 20, top - 4), 6, fill=speaker["color"])
            d.text((x + 10, top - 35), speaker["label"], font=small, fill="white")
        img.save(path)

    def still(self, background, path):
        page = Image.new("RGB", (W, H), DARK)
        if background:
            img = Image.open(background).convert("RGB")
            img.thumbnail((W, H))
            page.paste(img, ((W - img.width) // 2, (H - img.height) // 2))
        page.save(path)

    def clip(self, clip, stem=None):
        source, spans = self.spec["sources"][clip.get("src", "main")], ranges_of(clip)
        base = self.work / (stem or f"c{clip['id']:03d}")
        inputs = [x for a, b in spans for x in ("-ss", f"{a}", "-to", f"{b}", "-i", source["path"])]
        n = len(spans)
        graph = [f"[{i}:a]aresample=48000[a{i}]" for i in range(n)]
        if has_video(source["path"]):
            graph += [f"[{i}:v]scale={W}:{H}:force_original_aspect_ratio=decrease,pad={W}:{H}:(ow-iw)/2:(oh-ih)/2,setsar=1,fps={RATE}[p{i}]"
                      for i in range(n)]
            graph.append("".join(f"[p{i}][a{i}]" for i in range(n)) + f"concat=n={n}:v=1:a=1[picture][sound]")
            k = n
        else:
            still = f"{base}_still.png"
            self.still(source.get("background"), still)
            inputs += ["-loop", "1", "-framerate", RATE, "-t", f"{length_of(clip)}", "-i", still]
            graph.append("".join(f"[a{i}]" for i in range(n)) + f"concat=n={n}:v=0:a=1[sound]")
            graph.append(f"[{n}:v]format=rgb24[picture]")
            k = n + 1
        layers = [(f"{base}_banner.png", None)]
        self.banner(clip, layers[0][0])
        for i, (start, end, who, text) in enumerate(clip.get("cues", [])):
            start, end = remap(start, spans, "next"), remap(end, spans, "prev")
            if end > start:
                layers.append((f"{base}_cue{i:02d}.png", (start, end)))
                self.subtitle(who, text, layers[-1][0])
        last = "picture"
        for i, (png, times) in enumerate(layers):
            inputs += ["-i", png]
            when = f":enable='between(t,{times[0]:.2f},{times[1]:.2f})'" if times else ""
            graph.append(f"[{last}][{k + i}:v]overlay=0:0{when}[l{i}]")
            last = f"l{i}"
        graph.append(f"[{last}]format=yuv420p[out]")
        return ffmpeg(*inputs, "-filter_complex", ";".join(graph), "-map", "[out]", "-map", "[sound]", "-shortest", *self.encoder, out=f"{base}.mp4")

    def card(self, lines, seconds, stem, accent=ACCENT):
        img = Image.new("RGB", (W, H), DARK)
        d = ImageDraw.Draw(img)
        d.rectangle((0, 0, 18, H), fill=accent)
        y = 150
        for i, block in enumerate(lines):
            size = self.shrink(d, "bold", block.split("\n"), 34 if i else 58, 20, W - 120)
            for line in block.split("\n"):
                d.text((80, y), line, font=self.font("bold", size), fill="white" if i else accent)
                y += 50 if i else 78
            y += 22
        base = self.work / stem
        img.save(f"{base}.png")
        return ffmpeg("-loop", "1", "-framerate", RATE, "-t", f"{seconds}", "-i", f"{base}.png", "-f", "lavfi", "-t", f"{seconds}",
                      "-i", "anullsrc=r=48000:cl=stereo", "-vf", "format=yuv420p", "-shortest", *self.encoder, out=f"{base}.mp4")

    def join(self, parts, out):
        listing = self.work / "list.txt"
        listing.write_text("".join(f"file '{p}'\n" for p in parts), encoding="utf-8")
        ffmpeg("-f", "concat", "-safe", "0", "-i", str(listing), "-c", "copy", "-movflags", "+faststart", out=out)


def main():
    p = parser(__doc__)
    p.add_argument("spec")
    p.add_argument("work_dir")
    p.add_argument("out", help="mp4 to write")
    p.add_argument("sources", nargs="*", metavar="name=path", help="add or replace a source")
    a = p.parse_args()
    spec = read_json(a.spec)
    for pair in a.sources:
        name, path = pair.split("=", 1)
        spec.setdefault("sources", {}).setdefault(name, {})["path"] = path
    r, parts = Renderer(spec, a.work_dir), []
    if spec.get("intro"):
        parts.append(r.card(spec["intro"], spec.get("intro_seconds", 3), "intro"))
    for clip in spec["clips"]:
        if spec.get("only") and clip["id"] not in spec["only"]:
            continue
        if clip.get("card"):
            parts.append(r.card(clip["card"], length_of(clip), f"c{clip['id']:03d}", clip.get("color", ACCENT)))
        else:
            parts.append(r.clip(clip))
    if spec.get("outro"):
        parts.append(r.card(spec["outro"], spec.get("outro_seconds", 5), "outro"))
    r.join(parts, a.out)
    print(a.out, len(parts), "parts")


if __name__ == "__main__":
    main()
