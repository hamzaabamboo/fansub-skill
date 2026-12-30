"""Episode paths and settings, text normalisation, frame decoding, ASS colours and font widths. Imported by most scripts."""
import json
import os
import re
import subprocess
import sys
import unicodedata
from pathlib import Path

PUNCT = set("。、？！!?・…「」『』（）()~〜ー,.，．　 ")
FPS = 30000 / 1001
SKILL = Path(__file__).resolve().parent.parent
WORKSPACE = Path(os.environ.get("FANSUB_WORKSPACE", Path.cwd())).resolve()


class Episode:
    def __init__(self, root):
        self.root = Path(root).resolve()
        self.build = self.root / "build"
        self.src = self.build / "src"
        self.frames = self.build / "frames"
        self.cfg = json.loads((self.root / "episode.json").read_text(encoding="utf-8"))
        self.stem = self.cfg["output_stem"]
        self.ass = self.root / f"{self.stem}.ass"
        self.mp4 = self.root / f"{self.stem}.mp4"
        self.fonts = self.root / "fonts"
        self.video = self.src / "source_v.mp4"
        self.audio = self.src / "source.m4a"
        self.wav = self.src / "full_16k.wav"
        self.words = self.build / "whisper_words.json"
        self.speakers = list(self.cfg.get("speakers", {}))
        self.code = {k: v.get("code", k[0]) for k, v in self.cfg.get("speakers", {}).items()}
        self.code["Both"] = "B"
        self.fps = probe_fps(self.video) if self.video.exists() else self.cfg.get("fps", FPS)
        self.glossary = [tuple(x) for x in self.cfg.get("asr_glossary", [])]

    def path(self, name):
        return self.build / name

    def read(self, name):
        return json.loads(self.path(name).read_text(encoding="utf-8"))

    def write(self, name, data):
        self.path(name).write_text(json.dumps(data, ensure_ascii=False, indent=1, default=lambda o: o.item()), encoding="utf-8")


def probe_fps(video):
    out = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v", "-show_entries", "stream=r_frame_rate", "-of", "csv=p=0", str(video)],
                         capture_output=True, text=True, check=True).stdout.strip()
    num, den = out.split("/")
    return int(num) / int(den)


def episode_from_argv():
    if {"-h", "--help"} & set(sys.argv):
        sys.exit(print(sys.modules["__main__"].__doc__))
    if len(sys.argv) < 2:
        sys.exit(f"usage: {Path(sys.argv[0]).name} <episode_dir> [...]")
    return Episode(sys.argv[1])


def apply_glossary(text, glossary):
    for a, b in glossary:
        text = text.replace(a, b)
    return text


def kana(text):
    return "".join(chr(ord(c) - 0x60) if "ァ" <= c <= "ヶ" else c for c in text)


def norm(text, match_aliases=()):
    for alias, target in match_aliases:
        text = text.replace(alias, target)
    out = []
    for ch in kana(text):
        n = unicodedata.normalize("NFKC", ch).lower()
        if n and n not in PUNCT and not n.isspace():
            out.append(n[0])
    return "".join(out)


def norm_chars(text):
    out = []
    for i, ch in enumerate(text):
        n = unicodedata.normalize("NFKC", ch).lower()
        if n and n not in PUNCT and not n.isspace():
            out.append((n[0], i))
    return out


def whisper_chars(ep, normalize=norm_chars):
    chars, times = [], []
    for seg in json.loads(ep.words.read_text(encoding="utf-8"))["segments"]:
        for w in seg["words"]:
            cs = normalize(w["word"])
            cs = [c[0] if isinstance(c, tuple) else c for c in cs]
            if not cs:
                continue
            step = (w["end"] - w["start"]) / len(cs)
            for k, c in enumerate(cs):
                chars.append(c)
                times.append((w["start"] + k * step, w["start"] + (k + 1) * step))
    return chars, times


def load_audio(ep, sr=16000, fmt="f32le"):
    import numpy as np
    raw = subprocess.run(["ffmpeg", "-v", "error", "-i", str(ep.audio), "-ac", "1", "-ar", str(sr), "-f", fmt, "-"], capture_output=True, check=True).stdout
    return np.frombuffer(raw, np.float32 if fmt == "f32le" else np.int16)


def mpv_frame(ep, t, out, subs=True, ass=None):
    args = ["mpv", "--no-config", "--really-quiet", f"--start={t}", "--frames=1", "--no-audio", "--of=image2", "--ovc=png", "-o", str(out)]
    if subs:
        args += [f"--sub-file={ass or ep.ass}", "--sub-ass=yes", f"--sub-fonts-dir={ep.fonts}"]
    else:
        args += ["--sid=no"]
    subprocess.run(args + [str(ep.video)], check=True)
    return out


def rgb(path, w=1920, h=1080):
    import numpy as np
    raw = subprocess.run(["ffmpeg", "-v", "error", "-i", str(path), "-f", "rawvideo", "-pix_fmt", "rgb24", "-"], capture_output=True, check=True).stdout
    return np.frombuffer(raw, np.uint8).reshape(h, w, 3)


def ass_colour(c):
    r, g, b = (int(v) for v in c)
    return f"&H00{b:02X}{g:02X}{r:02X}&"


def contrast(a, b):
    """WCAG contrast ratio of two ASS colours."""
    def lum(c):
        lin = [v / 12.92 if v <= 0.03928 else ((v + 0.055) / 1.055) ** 2.4 for v in (x / 255 for x in colour_rgb(c))]
        return 0.2126 * lin[0] + 0.7152 * lin[1] + 0.0722 * lin[2]
    x, y = lum(a), lum(b)
    return (max(x, y) + 0.05) / (min(x, y) + 0.05)


def colour_rgb(c):
    import numpy as np
    return np.array([int(c[8:10], 16), int(c[6:8], 16), int(c[4:6], 16)])


def boxes_overlap(a, b, share=0.2):
    ix = max(0, min(a[0] + a[2], b[0] + b[2]) - max(a[0], b[0]))
    iy = max(0, min(a[1] + a[3], b[1] + b[3]) - max(a[1], b[1]))
    return ix * iy > share * min(a[2] * a[3], b[2] * b[3])


def decode_pts(ep, start, frames, crop):
    """`frames` frames from the first frame at or after `start`, cropped to [x, y, w, h] (even), with each frame's real
    pts read from ffmpeg showinfo. Index arithmetic on a long decode can slip a frame; real pts cannot."""
    import numpy as np
    x, y, w, h = crop
    p = subprocess.run(["ffmpeg", "-v", "info", "-copyts", "-ss", f"{max(0.0, start):.4f}", "-i", str(ep.video), "-frames:v", str(frames),
                        "-vf", f"crop={w}:{h}:{x}:{y},showinfo", "-fps_mode", "passthrough", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"],
                       capture_output=True, check=True)
    pts = [float(v) for v in re.findall(rb"\] n: *\d+ pts: *-?\d+ pts_time:([0-9.]+)", p.stderr)]
    f = np.frombuffer(p.stdout, np.uint8).reshape(-1, h, w, 3).astype(np.int16)
    return pts[:len(f)], f


def decode_box(ep, x, y, w, h, a, b, pix_fmt="rgb24"):
    import numpy as np
    pre = max(0.0, a - 2.0)
    raw = subprocess.run(["ffmpeg", "-v", "error", "-ss", f"{pre:.3f}", "-i", str(ep.video), "-ss", f"{a - pre:.3f}", "-t", f"{b - a:.3f}",
                          "-vf", f"crop={w}:{h}:{x}:{y}", "-f", "rawvideo", "-pix_fmt", pix_fmt, "-"], capture_output=True, check=True).stdout
    depth = 3 if pix_fmt == "rgb24" else 1
    n = len(raw) // (w * h * depth)
    return np.frombuffer(raw[:n * w * h * depth], np.uint8).reshape((n, h, w, depth) if depth == 3 else (n, h, w))


class Styles:
    """ASS styles from episode.json, with text widths measured from the episode fonts' advance widths."""

    def __init__(self, ep, lines):
        self.ep = ep
        self.lines = lines
        self.fields = {}
        for line in lines:
            f = line.split(":", 1)[1].split(",")
            self.fields[f[0].strip()] = f
        self.fonts = {}

    def __contains__(self, name):
        return name in self.fields

    def size(self, name):
        return float(self.fields[name][2])

    def width(self, name, text, size=None):
        from fontTools.ttLib import TTFont
        f = self.fields[name]
        family, spacing = f[1].strip(), float(f[13])
        if family not in self.fonts:
            for path in self.ep.fonts.glob("*.[ot]tf"):
                font = TTFont(path)
                if family in {n.toUnicode() for n in font["name"].names if n.nameID in (1, 4)}:
                    self.fonts[family] = (font.getBestCmap(), font["hmtx"], font["head"].unitsPerEm)
                    break
        cmap, hmtx, upm = self.fonts[family]
        plain = re.sub(r"{[^}]*}", "", text)
        return sum(hmtx[cmap[ord(c)]][0] if ord(c) in cmap else upm for c in plain) / upm * (self.size(name) if size is None else size) + spacing * len(plain)

    def ink(self, name, text, size):
        """Ink box (width, height, centre offset) in ASS pixels of `text` at \\fs `size`, from glyph outlines.

        libass scales a font so hhea ascent - descent equals \\fs; width includes the style's spacing
        between glyphs but not the side bearings outside the first and last glyph. The offset is how far
        the ink's vertical centre sits below the line box's centre (what \\an5 centres)."""
        from fontTools.pens.boundsPen import BoundsPen
        from fontTools.ttLib import TTFont
        f = self.fields[name]
        family, spacing = f[1].strip(), float(f[13])
        key = ("ink", family)
        if key not in self.fonts:
            for path in self.ep.fonts.glob("*.[ot]tf"):
                font = TTFont(path)
                if family in {n.toUnicode() for n in font["name"].names if n.nameID in (1, 4)}:
                    self.fonts[key] = font
                    break
        font = self.fonts[key]
        cmap, gs, hmtx = font.getBestCmap(), font.getGlyphSet(), font["hmtx"]
        scale = size / (font["hhea"].ascent - font["hhea"].descent)
        plain = re.sub(r"{[^}]*}", "", text)
        pen_x, x0, x1, y0, y1 = 0.0, None, None, None, None
        for i, ch in enumerate(plain):
            g = cmap.get(ord(ch))
            if g is None:
                continue
            pen = BoundsPen(gs)
            gs[g].draw(pen)
            if pen.bounds:
                bx0, by0, bx1, by1 = pen.bounds
                x0 = pen_x + bx0 * scale if x0 is None else x0
                x1 = pen_x + bx1 * scale
                y0 = by0 if y0 is None else min(y0, by0)
                y1 = by1 if y1 is None else max(y1, by1)
            pen_x += hmtx[g][0] * scale + spacing
        if x0 is None:
            return 0.0, 0.0, 0.0
        return x1 - x0, (y1 - y0) * scale, (font["hhea"].ascent - (y0 + y1) / 2) * scale - size / 2
