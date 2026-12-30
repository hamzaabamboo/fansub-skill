"""Pixel measurements of the video's own captions and panels, cached in build/telop_measure_cache.json.

Every measurement decodes a crop of the source video, so results are memoised by function name,
a hash of this module's source (any change here invalidates every entry; stale ones are dropped on
save) and its arguments. Call `save()` once at the end of a run.
"""
import hashlib
import json
import subprocess
from collections import deque
from pathlib import Path

import numpy as np

from fansub_lib import ass_colour, colour_rgb, decode_pts

NAVY_TEXT = np.array([4, 52, 112])
CODE = hashlib.sha1(Path(__file__).read_bytes()).hexdigest()[:10]


class Measure:
    def __init__(self, ep):
        self.ep = ep
        self.path = ep.path("telop_measure_cache.json")
        self.memo = json.loads(self.path.read_text(encoding="utf-8")) if self.path.exists() else {}

    def save(self):
        self.path.write_text(json.dumps({k: v for k, v in self.memo.items() if f"@{CODE}|" in k}), encoding="utf-8")

    def cached(self, name, fn, *args, **kw):
        key = f"{name}@{CODE}|{json.dumps([round(a, 3) if isinstance(a, float) else a for a in args])}|{json.dumps(kw, sort_keys=True)}"
        if key not in self.memo:
            self.memo[key] = json.loads(json.dumps(fn(*args, **kw), default=lambda o: o.item() if hasattr(o, "item") else o.tolist()))
        return self.memo[key]

    def crop(self, t, x, y, w, h, pad):
        x0, y0 = max(0, x - pad) // 2 * 2, max(0, y - pad) // 2 * 2
        cw, ch = (min(1920, x + w + pad) - x0) // 2 * 2, (min(1080, y + h + pad) - y0) // 2 * 2
        raw = subprocess.run(["ffmpeg", "-v", "error", "-ss", f"{t:.3f}", "-i", str(self.ep.video), "-frames:v", "1", "-vf",
                              f"crop={cw}:{ch}:{x0}:{y0}", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"], capture_output=True).stdout
        return np.frombuffer(raw, np.uint8).reshape(ch, cw, 3).astype(int), x - x0, y - y0

    def caption_colours(self, t, x, y, w, h, dark_only=False):
        return self.cached("caption_colours", self._caption_colours, t, x, y, w, h, dark_only=dark_only)

    def glyph_top(self, t, x, y, w, h):
        return self.cached("glyph_top", self._glyph_top, t, x, y, w, h)

    def glyph_box(self, t, x, y, w, h, bg):
        return self.cached("glyph_box", self._glyph_box, t, x, y, w, h, bg)

    def settled(self, start, end, x, y, w, h):
        return self.cached("settled", self._settled, start, end, x, y, w, h)

    def clamp_box(self, t, x, y, w, h, bg):
        return self.cached("clamp_box", self._clamp_box, t, x, y, w, h, bg)

    def lotus_panel(self, t, x, y, w, h, bg):
        return self.cached("lotus_panel", self._lotus_panel, t, x, y, w, h, bg)

    def panel_span(self, t, x, y, w, h, bg):
        return self.cached("panel_span", self._panel_span, t, x, y, w, h, bg)

    def shift_x(self, t, ref, x, y, w, h, fill, lo=-320, hi=320):
        return self.cached("shift_x", self._shift_x, t, ref, x, y, w, h, fill, lo=lo, hi=hi)

    def letters(self, t, x, y, w, h, fill):
        return self.cached("letters", self._letters, t, x, y, w, h, fill)

    def _shift_x(self, t, ref, x, y, w, h, fill, lo=-320, hi=320):
        """Horizontal shift (px) at `t` relative to `ref` of the caption lettering: the reference frame's dark
        outline pixels next to the fill colour are a template; the shift is where most of them are dark at `t`."""
        ri, ox, oy = self.crop(ref, x, y, w, h, 0)
        reach = max(-lo, hi)
        ti, tx, ty = self.crop(t, x, y, w, h, reach)
        dark_r = ri.sum(axis=2) < 200
        tmpl = dark_r & ring(np.abs(ri - colour_rgb(fill)).max(axis=2) < 30, (1, 2, 3))
        ys, xs = np.nonzero(tmpl)
        dark_t = ti.sum(axis=2) < 200
        ys, xs = ys + ty - oy, xs + tx - ox
        best = {}
        for d in range(lo, hi + 1):
            ok = (xs + d >= 0) & (xs + d < dark_t.shape[1])
            best[d] = float(dark_t[ys[ok], xs[ok] + d].mean()) if ok.any() else 0.0
        d = max(best, key=best.get)
        return [d, round(best[d], 3)]

    def _letters(self, t, x, y, w, h, fill):
        """Caption lettering metrics: glyph height and top, outline included (the tallest run of rows inside the box
        with many dark/light transitions, i.e. outlined lettering, split at rows with under half the median count;
        independent of fill colour, so banners and panel borders do not count), and the dark outline's width (px)."""
        img, ox, oy = self.crop(t, x, y, w, h, 24)
        dark = img.sum(axis=2) < 200
        ink = (np.abs(img - colour_rgb(fill)).max(axis=2) < 30) & ring(dark, range(1, 8))
        ink = ring(ink, (1, 2)) & (np.abs(img - colour_rgb(fill)).max(axis=2) < 30) | ink
        box_dark = dark[oy:oy + h, ox:ox + w]
        trans = np.convolve((np.diff(box_dark.astype(int), axis=1) != 0).sum(axis=1), np.ones(5) / 5, "same")
        floor = max(8, 0.02 * w)
        thr = max(floor, 0.5 * np.median(trans[trans > floor])) if (trans > floor).any() else floor
        on = np.nonzero(trans > thr)[0]
        runs, s0 = [], None
        for a, b in zip(on, list(on[1:]) + [None]):
            s0 = a if s0 is None else s0
            if b is None or b - a > 3:
                runs.append((s0, a))
                s0 = None
        glyph = max(runs, key=lambda r: r[1] - r[0]) if runs else (0, -1)
        near = ring(ink, range(1, 16)) & dark
        grown, total, outline = ink.copy(), near.sum(), 15
        for d in range(1, 16):
            grown = grown | ring(grown, (1,))
            if (grown & near).sum() >= 0.8 * total:
                outline = d
                break
        return {"glyph_h": int(glyph[1] - glyph[0] + 1), "glyph_top": int(y + glyph[0]), "outline": outline}

    def background(self, t, x, y, w, h, full=False):
        return self.cached("background", self._background, t, x, y, w, h, full=full)

    def _caption_colours(self, t, x, y, w, h, dark_only=False):
        img, ox, oy = self.crop(t, x, y, w, h, 6)
        if dark_only:
            return dark_outlined(img, ox, oy, x, y)
        white = img.min(axis=2) > 225
        near = ring(white, (2, 3, 4, 5))
        px = img[near & ~white]
        if len(px) < 50 or white.mean() < 0.02:
            return dark_outlined(img, ox, oy, x, y)
        dark = px[px.sum(axis=1) < 200]
        rest = px[((px.max(axis=1) - px.min(axis=1)) > 25) & (px.sum(axis=1) >= 200)]
        fill = np.median(rest, axis=0) if len(rest) >= 30 else None
        dnear = ring(img.sum(axis=2) < 200, (1, 2, 3))
        glyph = (near & ~white & ((img.max(axis=2) - img.min(axis=2)) > 25) & (img.sum(axis=2) >= 200)) | (white & dnear)
        outline = np.median(dark, axis=0) if len(dark) > 20 else np.array([20, 20, 40])
        return (ass_colour(fill) if fill is not None else None), "&H00FFFFFF&", ass_colour(outline), tight_box(glyph, ox, oy, x, y)

    def _glyph_top(self, t, x, y, w, h):
        img, ox, oy = self.crop(t, x, y, w, h, 12)
        sat = img.max(axis=2) - img.min(axis=2)
        white = (img.min(axis=2) > 225) & (sat < 30)
        dark = img.sum(axis=2) < 150
        coloured = ~white & (sat > 40)
        edge = white & (np.roll(dark, 3, 0) | np.roll(dark, -3, 0) | np.roll(dark, 3, 1) | np.roll(dark, -3, 1)
                        | np.roll(coloured, 3, 0) | np.roll(coloured, -3, 0))
        rows = np.nonzero(edge.sum(axis=1) > max(4, 0.02 * img.shape[1]))[0]
        cols = np.nonzero(edge.sum(axis=0) > 2)[0]
        if not len(rows) or not len(cols):
            return None
        return int(y - oy + rows.min()), int(x - ox + cols.min()), int(x - ox + cols.max())

    def _glyph_box(self, t, x, y, w, h, bg):
        img, ox, oy = self.crop(t, x, y, w, h, 8)
        ink = np.abs(img - colour_rgb(bg)).max(axis=2) > 50
        rows = np.nonzero(ink.sum(axis=1) > max(3, 0.03 * img.shape[1]))[0]
        if not len(rows):
            return None
        runs, s0 = [], rows[0]
        for a, b in zip(rows, rows[1:]):
            if b - a > 2:
                runs.append((s0, a))
                s0 = b
        runs.append((s0, rows[-1]))
        r0, r1 = max(runs, key=lambda r: r[1] - r[0])
        return [int(y - oy + r0 - 3), int(r1 - r0 + 7)]

    def _settled(self, start, end, x, y, w, h):
        """[first, end) of the span where the box matches its middle frame (< 5% of pixels changed by > 30), timed by the
        frames' real pts; each bound sits a quarter frame before its frame so centisecond ASS times land on it."""
        crop = (max(0, x) // 2 * 2, max(0, y) // 2 * 2, w // 2 * 2, h // 2 * 2)
        pts, f = decode_pts(self.ep, start - 0.2, round((end - start + 0.4) * self.ep.fps), crop)
        idx = np.nonzero((np.abs(f - f[len(f) // 2]).max(axis=3) > 30).mean(axis=(1, 2)) < 0.05)[0]
        if not len(idx):
            return [start, end]
        q = 0.25 / self.ep.fps
        last = pts[idx[-1] + 1] if idx[-1] + 1 < len(pts) else pts[idx[-1]] + 1 / self.ep.fps
        return [round(pts[idx[0]] - q, 3), round(last - q, 3)]

    def _clamp_box(self, t, x, y, w, h, bg, pad=8, strip=6):
        img, ox, oy = self.crop(t, x, y, w, h, pad)
        m = np.abs(img - colour_rgb(bg)).max(axis=2) < 12
        def walls(inside):
            idx = np.nonzero(inside)[0]
            return (int(idx[0]), int(idx[-1])) if len(idx) else (0, len(inside) - 1)

        l, r = walls(m[oy:oy + h].mean(axis=0) >= 0.6)
        for _ in range(2):
            t_, b_ = walls((m[:, l + 2:l + 2 + strip].mean(axis=1) >= 0.8) & (m[:, r - 1 - strip:r - 1].mean(axis=1) >= 0.8))
            l, r = walls((m[t_ + 2:t_ + 2 + strip].mean(axis=0) >= 0.8) & (m[b_ - 1 - strip:b_ - 1].mean(axis=0) >= 0.8))
        return [int(x - ox + l + 1), int(y - oy + t_), int(r - l - 1), int(b_ - t_ + 1)]

    def _lotus_panel(self, t, x, y, w, h, bg):
        img, ox, oy = self.crop(t, x, y, w, h, 42)
        bg_delta = abs(img - colour_rgb(bg)).max(axis=2)
        interior = (bg_delta[:, ox + 12:ox + w - 58] < 19).mean(axis=1) > 0.2
        middle = oy + h // 2
        top, bottom = middle, middle + 1
        while top > 0 and interior[top - 1]:
            top -= 1
        while bottom < len(interior) and interior[bottom]:
            bottom += 1
        strip = slice(ox + w - 66, ox + w)
        petals = img[top:bottom, strip]
        red = (petals[:, :, 0] > 175) & (petals[:, :, 1] < 145) & (petals[:, :, 2] < 190)
        obstacle = bg_delta[top:bottom, strip] >= 19
        queue = deque((r, c, 0) for r, c in zip(*np.nonzero(red)))
        preserve = red.copy()
        while queue:
            r, c, distance = queue.popleft()
            if distance == 4:
                continue
            for a, b in ((r - 1, c), (r + 1, c), (r, c - 1), (r, c + 1)):
                if 0 <= a < obstacle.shape[0] and 0 <= b < obstacle.shape[1] and obstacle[a, b] and not preserve[a, b]:
                    preserve[a, b] = True
                    queue.append((a, b, distance + 1))
        edges = [x + w - 66 + int(cols[0]) if len(cols) else x + w for cols in map(np.flatnonzero, preserve)]
        return y - oy + top, bottom - top, edges

    def _panel_span(self, t, x, y, w, h, bg):
        img, ox, oy = self.crop(t, 0, y, 1920, h, 0)
        ok = np.abs(np.median(img[oy + 1:oy + 4], axis=0) - colour_rgb(bg)).max(axis=1) < 22
        l, r = x, x + w
        while l > 0 and ok[l - 1]:
            l -= 1
        while r < 1919 and ok[r + 1]:
            r += 1
        return [int(l) + 4, int(r - l) - 8]

    def _background(self, t, x, y, w, h, full=False):
        img, ox, oy = self.crop(t, x, y, w, h, 10)
        inner = img[oy:oy + h, ox:ox + w].reshape(-1, 3)
        inner = inner[np.abs(inner - NAVY_TEXT).max(axis=1) > 60]
        vals, counts = np.unique(inner // 8, axis=0, return_counts=True)
        bg = vals[counts.argmax()] * 8 + 4
        match = np.abs(img - bg).max(axis=2) < 20
        rows = np.nonzero(match.mean(axis=1) > 0.5)[0]
        cols = np.nonzero(match.mean(axis=0) > 0.5)[0]
        y0, y1 = (rows.min(), rows.max()) if len(rows) else (0, img.shape[0] - 1)
        x0, x1 = (cols.min(), cols.max()) if len(cols) else (0, img.shape[1] - 1)
        text = np.abs(img - bg).max(axis=2) > 45
        text[:y0 + 3], text[y1 - 2:], text[:, :x0 + 3], text[:, x1 - 2:] = False, False, False, False
        bands, cur = [], None
        for r, v in enumerate(text.sum(axis=1)):
            if v > 2:
                cur = [r, r, v] if cur is None or r - cur[1] > 6 else [cur[0], r, cur[2] + v]
                if not bands or bands[-1][0] != cur[0]:
                    bands.append(cur)
                else:
                    bands[-1] = cur
        bands = [b for b in bands if b[1] - b[0] >= 15]
        if bands and not full:
            ty0, ty1 = min(b[0] for b in bands), max(b[1] for b in bands)
            y0, y1 = max(y0 + 3, ty0 - 5), min(y1 - 3, ty1 + 5)
            x0, x1 = x0 + 6, x1 - 6
        return ass_colour(bg), [x - ox + x0, y - oy + y0, x1 - x0, y1 - y0]


def ring(mask, dists):
    out = np.zeros_like(mask)
    for d in dists:
        out |= np.roll(mask, d, 0) | np.roll(mask, -d, 0) | np.roll(mask, d, 1) | np.roll(mask, -d, 1)
    return out


def tight_box(glyph, ox, oy, x, y):
    rows, cols = glyph.sum(axis=1), glyph.sum(axis=0)
    ry, cx = np.nonzero(rows >= max(2, 0.04 * rows.max()))[0], np.nonzero(cols >= max(2, 0.04 * cols.max()))[0]
    return [x - ox + cx.min(), y - oy + ry.min(), cx.max() - cx.min() + 1, ry.max() - ry.min() + 1]


def dark_outlined(img, ox, oy, x, y):
    darkm = img.sum(axis=2) < 260
    dn = ring(darkm, (2, 3, 4))
    cand = dn & ~darkm & ((img.max(axis=2) - img.min(axis=2)) > 30)
    px = img[cand]
    if len(px) < 80:
        return None
    vals, counts = np.unique(px // 16, axis=0, return_counts=True)
    fill = vals[counts.argmax()] * 16 + 8
    outline = np.median(img[darkm & dn], axis=0) if (darkm & dn).sum() > 20 else np.array([50, 50, 60])
    return ass_colour(fill), ass_colour(outline), ass_colour((outline * 0.6).astype(int)), tight_box(cand, ox, oy, x, y)
