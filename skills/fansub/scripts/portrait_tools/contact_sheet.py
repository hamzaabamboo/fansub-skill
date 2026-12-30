"""Labelled contact sheets of extracted frames; file names are presentation times in ms (e.g. 012345.jpg).

usage: python3 contact_sheet.py <frames_dir> <out_dir> [--step N] [--cols 4] [--rows 6] [--width 480] [--crop x,y,w,h] [--font file.ttf]
"""
import argparse
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont


def label_font(path):
    return ImageFont.truetype(path, 18) if path else ImageFont.load_default()


def main():
    p = argparse.ArgumentParser()
    p.add_argument("frames", type=Path)
    p.add_argument("out", type=Path)
    p.add_argument("--step", type=int, default=1)
    p.add_argument("--cols", type=int, default=4)
    p.add_argument("--rows", type=int, default=6)
    p.add_argument("--width", type=int, default=480)
    p.add_argument("--crop")
    p.add_argument("--font")
    a = p.parse_args()
    files = sorted(a.frames.glob("*.jpg"))[::a.step]
    crop = [int(v) for v in a.crop.split(",")] if a.crop else None
    font = label_font(a.font)
    a.out.mkdir(parents=True, exist_ok=True)
    per = a.cols * a.rows
    for n in range(0, len(files), per):
        sheet = None
        for i, f in enumerate(files[n:n + per]):
            im = Image.open(f).convert("RGB")
            if crop:
                x, y, w, h = crop
                im = im.crop((x, y, x + w, y + h))
            im = im.resize((a.width, round(im.height * a.width / im.width)))
            if sheet is None:
                sheet = Image.new("RGB", (a.cols * a.width, a.rows * im.height), "black")
            pos = ((i % a.cols) * a.width, (i // a.cols) * im.height)
            sheet.paste(im, pos)
            s = int(f.stem) / 1000
            d = ImageDraw.Draw(sheet)
            d.rectangle([pos[0], pos[1], pos[0] + 150, pos[1] + 22], fill="black")
            d.text((pos[0] + 4, pos[1] + 1), f"{int(s // 60):02d}:{s % 60:05.2f} {s:.1f}", fill="yellow", font=font)
        sheet.save(a.out / f"sheet_{n // per:03d}.jpg", quality=85)
    print(len(files), "frames,", (len(files) + per - 1) // per, "sheets")


if __name__ == "__main__":
    main()
