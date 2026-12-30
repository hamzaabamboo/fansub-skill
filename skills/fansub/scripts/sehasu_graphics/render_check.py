"""Source above render for chosen frames of graphics.ass -> build/graphics/sheets/render_<name>_<n>.jpg.

mode: `ref` (each instance's reference frame), `motion` (first, middle and last frame before and after the hold), or a list
`<id>:<frame>,...`. Trailing ids restrict ref/motion to those instances. `--compact` uses small cells (many frames per sheet).
The render is mpv + libass with the episode fonts, one frame per call, threads capped at 2. A sheet is evidence to open and read:
it is not a measurement and never marks anything inspected.
usage: uv run --no-project --with numpy --with pillow --with fonttools python3 sehasu_graphics/render_check.py <episode_dir> <name> ref|motion|<id>:<frame>,... [--compact] [id ...]
"""
import subprocess
import sys
import tempfile
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

import _bootstrap
from config import Graphics

BAND = 360


def grab(cfg, source, n, with_subs, scratch):
    at = f"{(n - 0.5) / source.fps:.6f}"
    if not with_subs:
        return Image.fromarray(source.frame(n))
    out = Path(scratch) / "frame.png"
    subprocess.run(["nice", "-n", "15", "mpv", "--no-config", "--really-quiet", "--vd-lavc-threads=2", f"--start={at}", "--hr-seek=yes", "--frames=1",
                    "--no-audio", f"--sub-file={cfg.out / 'graphics.ass'}", "--sub-ass=yes", "--sub-auto=no", f"--sub-fonts-dir={cfg.fonts}",
                    "--of=image2", "--ovc=png", f"--o={out}", str(cfg.video)], check=True)
    return Image.open(out).convert("RGB")


def shots_for(tracks, mode, wanted):
    shots = []
    for r in tracks:
        if wanted and r["id"] not in wanted:
            continue
        if mode == "ref":
            shots.append((r["id"], max(r["hold_first"], min(r["hold_last"], r["ref"]))))
        elif mode == "motion":
            moving = sorted(int(n) for n in r["motion"])
            for side in ([n for n in moving if n < r["hold_first"]], [n for n in moving if n > r["hold_last"]]):
                shots += [(r["id"], side[i]) for i in sorted({0, len(side) // 2, len(side) - 1})] if side else []
    return shots


def merged(shots):
    seen, unique = set(), []
    for key, n in shots:
        if n not in seen:
            seen.add(n)
            unique.append((key, n))
        else:
            i = next(i for i, u in enumerate(unique) if u[1] == n)
            unique[i] = (unique[i][0] + " " + key, n)
    return unique


def main():
    args = [a for a in sys.argv[1:] if a != "--compact"]
    if len(args) < 3:
        sys.exit(__doc__)
    cfg, name, mode = Graphics(args[0]), args[1], args[2]
    cell, cols, rows = ((640, 120), 3, 8) if "--compact" in sys.argv else ((960, 180), 2, 6)
    tracks = cfg.json("telops_tracked.json")
    by_id = {r["id"]: r for r in tracks}
    shots = shots_for(tracks, mode, set(args[3:])) if mode in ("ref", "motion") else [(k, int(n)) for k, n in (s.split(":") for s in mode.split(","))]
    unique = merged(shots)
    source, font, per = cfg.source(), ImageFont.load_default(15), cols * rows
    (cfg.out / "sheets").mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=cfg.out) as scratch:
        for page in range(0, len(unique), per):
            sheet = Image.new("RGB", (cols * (cell[0] + 8), rows * (cell[1] * 2 + 10)), (255, 0, 255))
            for i, (key, n) in enumerate(unique[page:page + per]):
                x, y = (i % cols) * (cell[0] + 8), (i // cols) * (cell[1] * 2 + 10)
                boxes = [by_id[k]["box"] for k in key.split()]
                bottom = min(source.height, max(b[1] + b[3] for b in boxes) + 60)
                top = max(0, min(bottom - BAND, min(b[1] for b in boxes) - 110))
                for k, with_subs in enumerate((False, True)):
                    im = grab(cfg, source, n, with_subs, scratch).crop((0, top, source.width, top + max(BAND, bottom - top))).resize(cell, Image.LANCZOS)
                    sheet.paste(im, (x, y + k * (cell[1] + 2)))
                draw, label = ImageDraw.Draw(sheet), f"{key[:60]} f{n}"
                draw.rectangle((x, y, x + 9 * len(label), y + 18), fill="black")
                draw.text((x + 3, y + 1), label, fill="yellow", font=font)
            target = cfg.out / "sheets" / f"render_{name}_{page // per + 1:02d}.jpg"
            sheet.save(target, quality=86)
            print(target.name, flush=True)
    print(len(unique), "frames")


if __name__ == "__main__":
    main()
