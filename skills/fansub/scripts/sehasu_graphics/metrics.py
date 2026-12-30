"""Text widths from font advance widths, line wrapping and modal panel colour."""
from functools import lru_cache
from pathlib import Path

import numpy as np
from fontTools.ttLib import TTFont


@lru_cache(maxsize=None)
def font(fonts, family):
    for path in sorted(Path(fonts).glob("*.[ot]tf")):
        f = TTFont(path)
        if family in {n.toUnicode() for n in f["name"].names if n.nameID in (1, 4)}:
            return f.getBestCmap(), f["hmtx"], f["OS/2"].usWinAscent + f["OS/2"].usWinDescent
    raise SystemExit(f"font family '{family}' not found in {fonts}")


def width(fonts, family, text, size):
    cmap, hmtx, height = font(str(fonts), family)
    missing = [c for c in text if ord(c) not in cmap]
    if missing:
        raise ValueError(f"{family} lacks {missing}")
    return sum(hmtx[cmap[ord(c)]][0] for c in text) * size / height


def wrap(fonts, family, text, count):
    if count == 1:
        return [text]
    words = text.split()
    best = None
    for cut in range(1, len(words) - count + 2):
        lines = [" ".join(words[:cut]), *wrap(fonts, family, " ".join(words[cut:]), count - 1)]
        score = max(width(fonts, family, x, 100) for x in lines)
        if best is None or score < best[0]:
            best = score, lines
    return best[1] if best else [text]


def modal(frame, rect):
    x, y, w, h = rect
    pixels = frame[y:y + h, x:x + w].reshape(-1, 3)
    keys, counts = np.unique(pixels // 12, axis=0, return_counts=True)
    return np.median(pixels[(pixels // 12 == keys[counts.argmax()]).all(axis=1)], axis=0)
