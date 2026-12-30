"""Frame-exact spans, motion and colours of on-screen graphics, from each instance's own lettering -> <out>/tracks_raw.json.

Method (see references/sehasu.md):
  template  lettering pixels of a reference frame that stay put across the sampled window, plus a thin ring around them
  hold      frames where both the ink set and the ring match in place (>= HOLD of sampled pixels within TOL)
  motion    frames outside the hold are searched with the kind's transform (translate, scale, flip = scale x with
            small y squash, slide = wide horizontal search) seeded by the previous frame; stops after two misses
  colours   fill = median of the eroded ink core; `rings` = median colour at each chessboard distance 1..14 from the ink
            (outline, rim and shadow layers read off this profile)
The first/last frame, `hold_first`/`hold_last`, per-frame `motion` {frame: [match, dx, dy, sx, sy, correlation]} and the
template ink coordinates (`tracks/<id>.npz`) are the inputs of graphic_edges.py and graphic_contain.py.

inventory.tsv columns: id, kind, first, last (seconds the graphic is known to be on screen), box (x,y,w,h or -), optional
ink ("r,g,b;r,g,b") and edge ("light" | "dark") per row. kinds.json: {kind: {"roi": [x,y,w,h], "ink": [[r,g,b]...],
"motion": "none|scale|flip|slide|shift", "edge": "light|dark|null"}}; `edge` keeps only ink enclosed by a white (light) or
near-black (dark) outline, for captions drawn as coloured fill inside a contrasting border.
Progressive captions (a longer caption that adds lettering to a shorter one): --chain short:long moves the handover to
the first frame whose ADDED lettering matches, so neither caption swallows the other.
A resumable run skips ids already in tracks_raw.json unless ids are named.
usage: nice -n 15 uv run --no-project --with numpy --with scipy python3 graphic_track.py <video> <inventory.tsv> <kinds.json> <out_dir> [id ...] [--chain short:long ...]
"""
import json
import math
import sys
from pathlib import Path

import numpy as np
from scipy import ndimage

from graphic_video import Source, read_inventory

HOLD, PRESENT, TOL, MOVE_TOL, REACH = 0.80, 0.55, 42, 60, 45
WIDE = {"slide", "flip"}


def near(img, colour, tol):
    return np.abs(img.astype(np.int16) - colour).max(axis=2) < tol


def stable(a, b, tol=28):
    return np.abs(a.astype(np.int16) - b).max(axis=2) < tol


def grow(mask, n):
    return ndimage.binary_dilation(mask, structure=np.ones((3, 3)), iterations=n)


def enclosed(outline, reach=16):
    thin = outline & ~ndimage.binary_opening(outline, structure=np.ones((13, 13)))
    side = [ndimage.maximum_filter1d(thin, reach, axis=axis, origin=origin, mode="constant") for axis in (0, 1) for origin in (reach // 2 - 1, -(reach // 2))]
    return (side[0] & side[1]) | (side[2] & side[3])


def main_band(mask, gap_y=18, gap_x=110):
    for axis, gap in ((1, gap_y), (0, gap_x)):
        hist = mask.sum(axis=axis)
        on = np.flatnonzero(hist > 1)
        if not len(on):
            return mask
        groups = np.split(on, np.flatnonzero(np.diff(on) > gap) + 1)
        best = max(groups, key=lambda g: hist[g].sum())
        keep = np.zeros_like(hist, bool)
        keep[best[0]:best[-1] + 1] = True
        mask = mask & (keep[:, None] if axis == 1 else keep[None, :])
    return mask


def template(row, frames, ref, anchors, outside, local):
    img = frames[ref]
    ink = np.zeros(img.shape[:2], bool)
    for colour in row["ink"]:
        ink |= near(img, colour, 55)
    if row["edge"]:
        edge = img.max(axis=2) < 90 if row["edge"] == "dark" else img.min(axis=2) > 212
        ink &= grow(edge, 6) & enclosed(edge, 24)
    still = np.ones(img.shape[:2], bool)
    for i in anchors:
        still &= stable(img, frames[i])
    ink &= still
    inside = np.zeros_like(ink)
    x0, y0, x1, y1 = local
    inside[y0:y1, x0:x1] = True
    ink &= inside
    background = np.zeros_like(ink)
    for i in outside:
        background |= stable(img, frames[i], 18)
    if (ink & ~background).sum() > 0.4 * ink.sum():
        ink &= ~background
    labels, count = ndimage.label(ink)
    if count:
        sizes = np.bincount(labels.ravel())
        sizes[0] = 0
        ink = sizes[labels] >= 12
    if row["edge"]:
        ink = main_band(ink)
    ring = grow(ink, 3) & ~grow(ink, 1) & still
    return ink, ring


def colours(img, ink, ring_mask):
    dist = ndimage.distance_transform_cdt(~ink, metric="chessboard")
    rings = [np.median(img[(dist == d) & ring_mask], axis=0) if ((dist == d) & ring_mask).any() else None for d in range(1, 15)]
    ass = lambda c: "&H00%02X%02X%02X&" % (int(c[2]), int(c[1]), int(c[0]))
    core = ndimage.binary_erosion(ink)
    fill = np.median(img[core if core.sum() > 30 else ink], axis=0)
    return ass(fill), [ass(c) if c is not None else None for c in rings]


class Matcher:
    def __init__(self, ref, ink, ring):
        self.sets = []
        for mask in (ink, ring):
            y, x = np.nonzero(mask)
            step = max(1, len(y) // 900)
            y, x = y[::step], x[::step]
            self.sets.append((y, x, ref[y, x].astype(np.int16)))
        y, x = np.nonzero(ink)
        self.cx, self.cy = (x.min() + x.max()) / 2, (y.min() + y.max()) / 2

    def still(self, frame):
        return min(float((np.abs(frame[y, x].astype(np.int16) - c).max(axis=1) < TOL).mean()) for y, x, c in self.sets)

    def contrast(self, frame):
        lum = [np.concatenate([frame[y, x].mean(axis=1) for y, x, _ in self.sets]), np.concatenate([c.mean(axis=1) for _, _, c in self.sets])]
        a, b = (v - v.mean() for v in lum)
        denom = math.sqrt(float((a * a).sum() * (b * b).sum()))
        return float((a * b).sum() / denom) if denom else 0.0

    def moved(self, frame, dx, dy, sx, sy):
        h, w = frame.shape[:2]
        scores = []
        for y, x, c in self.sets:
            qx = np.rint(self.cx + (x - self.cx) * sx + dx).astype(int)
            qy = np.rint(self.cy + (y - self.cy) * sy + dy).astype(int)
            ok = (qx >= 0) & (qx < w) & (qy >= 0) & (qy < h)
            if ok.mean() < 0.25:
                return 0.0
            hit = np.abs(frame[qy[ok], qx[ok]].astype(np.int16) - c[ok]).max(axis=1) < MOVE_TOL
            scores.append(float(hit.mean()) * min(1.0, ok.mean() + 0.35))
        return min(scores)

    def search(self, frame, motion, seed):
        grid = [(dx, dy, 1.0, 1.0) for dx in range(-48, 49, 4) for dy in range(-48, 49, 4)]
        if motion == "scale":
            grid += [(dx, dy, s / 100, s / 100) for s in range(40, 181, 4) for dx in (-12, 0, 12) for dy in (-24, -12, 0, 12, 24)]
        if motion == "flip":
            grid += [(dx, dy, s / 100, t) for s in range(8, 121, 3) for t in (0.9, 0.95, 1.0, 1.05) for dx in range(-30, 31, 6) for dy in (-6, 0, 6)]
        if motion == "slide":
            grid += [(dx, dy, 1.0, 1.0) for dx in range(-frame.shape[1], frame.shape[1] + 1, 4) for dy in (-4, 0, 4)]
            grid += [(0, dy, 1.0, 1.0) for dy in range(-300, 301, 4)]
        if seed:
            grid.append(seed)
        best = max(grid, key=lambda p: self.moved(frame, *p))
        for step, scale in ((2, 0.02), (1, 0.008)):
            dx, dy, sx, sy = best
            around = [(dx + i * step, dy + j * step, sx + k * scale, sy + (k * scale if motion == "scale" else m * scale))
                      for i in (-1, 0, 1) for j in (-1, 0, 1) for k in (-1, 0, 1) for m in ((0,) if motion != "flip" else (-1, 0, 1))]
            best = max([best, *around], key=lambda p: self.moved(frame, *p))
        return self.moved(frame, *best), best


def track(source, row, out):
    lo, hi = max(0, source.at(row["first"] - 1.2)), source.at(row["last"] + 1.6)
    rx, ry, rw, rh = row["roi"]
    top, bottom = max(0, ry - 60), min(source.height, ry + rh + 60)
    if row["motion"] in WIDE:
        crop = (0, top, source.width, bottom - top)
    else:
        left = max(0, rx - 60)
        crop = (left, top, min(source.width, rx + rw + 60) - left, bottom - top)
    frames = dict(source.decode(lo, hi - lo + 1, crop))
    local = (rx - crop[0], ry - crop[1], rx - crop[0] + rw, ry - crop[1] + rh)
    a, b = source.at(row["first"]), min(source.at(row["last"]), max(frames))
    ref = (a + b) // 2
    inset = (b - a) // 5
    anchors = [a + inset, b - inset] if b - a >= 10 else [ref - 2, ref + 2]
    outside = [i for i in (max(lo, a - 30), min(max(frames), b + 36)) if i in frames]
    ink, ring = template(row, frames, ref, anchors, outside, local)
    if ink.sum() < 150 or ring.sum() < 100:
        return {"id": row["id"], "error": f"template too small ink={int(ink.sum())} ring={int(ring.sum())}", "ref": ref}
    matcher = Matcher(frames[ref], ink, ring)
    score = {n: matcher.still(img) for n, img in frames.items()}
    edges = []
    for direction in (-1, 1):
        n = last = ref
        while n + direction in frames and abs(n + direction - last) <= 3:
            n += direction
            if score[n] >= HOLD:
                last = n
        edges.append(last)
    moving, spans = {}, []
    for direction, edge in zip((-1, 1), edges):
        n, misses, seed, final = edge, 0, None, edge
        while n + direction in frames and abs(n + direction - edge) <= REACH and misses < 2:
            n += direction
            s, p = matcher.search(frames[n], row["motion"], seed)
            contrast = matcher.contrast(frames[n])
            if s >= PRESENT or (contrast >= 0.75 and score[n] >= 0.3):
                misses, seed, final = 0, p, n
                moving[n] = [round(float(s), 3), int(p[0]), int(p[1]), round(float(p[2]), 3), round(float(p[3]), 3), round(contrast, 3)]
            else:
                misses += 1
        spans.append(final)
    moving = {n: v for n, v in moving.items() if spans[0] <= n <= spans[1]}
    fill, profile = colours(frames[ref], ink, ring | (grow(ink, 14) & stable(frames[ref], frames[anchors[0]])))
    y, x = np.nonzero(ink)
    box = [int(x.min()) + crop[0], int(y.min()) + crop[1], int(x.max() - x.min()) + 1, int(y.max() - y.min()) + 1]
    (out / "tracks").mkdir(parents=True, exist_ok=True)
    np.savez_compressed(out / "tracks" / f"{row['id']}.npz", ink=np.stack([y + crop[1], x + crop[0]]), ref=ref)
    hold = [score[n] for n in range(edges[0], edges[1] + 1)]
    return {"id": row["id"], "kind": row["kind"], "first_frame": spans[0], "last_frame": spans[1], "hold_first": edges[0], "hold_last": edges[1],
            "ref": ref, "start": round(spans[0] / source.fps, 4), "end": round((spans[1] + 1) / source.fps, 4), "box": box, "ink_pixels": int(ink.sum()),
            "ref_score": round(score[ref], 3), "hold_median": round(float(np.median(hold)), 3), "hold_min": round(float(min(hold)), 3),
            "edge_scores": {str(n): round(score[n], 3) for e in spans for n in range(e - 2, e + 3) if n in score},
            "seen_frames": [a, b], "window": [lo, max(frames)], "motion": moving, "fill": fill, "rings": profile}


def chain(source, tracks, out, short, long):
    """Handover of a progressive caption: first frame whose lettering added by `long` matches, working backwards."""
    a, b = (np.load(out / "tracks" / f"{k}.npz") for k in (short, long))
    height, width = source.height, source.width
    mask = np.zeros((2, height, width), bool)
    for i, data in enumerate((a, b)):
        mask[i][tuple(data["ink"])] = True
    extra = mask[1] & ~ndimage.binary_dilation(mask[0], iterations=3)
    y, x = np.nonzero(extra)
    crop = (int(x.min()), int(y.min()), int(x.max() - x.min()) + 1, int(y.max() - y.min()) + 1)
    first, end = tracks[short]["hold_first"], tracks[long]["seen_frames"][1]
    frames = dict(source.decode(first, max(end, int(b["ref"])) - first + 1, crop))
    ref = frames[int(b["ref"])][y - crop[1], x - crop[0]].astype(np.int16)
    score = {n: float((np.abs(f[y - crop[1], x - crop[0]].astype(np.int16) - ref).max(axis=1) < TOL).mean()) for n, f in frames.items()}
    onset = int(b["ref"])
    while onset - 1 in score and score[onset - 1] >= 0.7:
        onset -= 1
    tracks[long].update(first_frame=onset, hold_first=onset, motion={})
    tracks[short].update(last_frame=onset - 1, hold_last=onset - 1, motion={})
    return onset, len(y), score.get(onset - 1, 0.0), score[onset]


def prepare(row, kinds):
    kind = kinds[row["kind"]]
    row["roi"] = tuple(row["box_list"] or kind.get("roi") or ())
    if len(row["roi"]) != 4:
        raise SystemExit(f"{row['id']}: no box in the inventory and no roi for kind {row['kind']}")
    ink = row.get("ink") or kind.get("ink")
    row["ink"] = [tuple(int(v) for v in part.split(",")) for part in ink.split(";")] if isinstance(ink, str) else [tuple(c) for c in ink or ()]
    if not row["ink"]:
        raise SystemExit(f"{row['id']}: no ink colours")
    row["motion"] = kind.get("motion", "none")
    row["edge"] = row.get("edge") or kind.get("edge")
    return row


def main():
    args = sys.argv[1:]
    pairs = []
    while "--chain" in args:
        i = args.index("--chain")
        pairs.append(tuple(args[i + 1].split(":")))
        del args[i:i + 2]
    if len(args) < 4:
        sys.exit(__doc__)
    video, inventory, kinds_path, out = args[:4]
    wanted = set(args[4:])
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    kinds = json.loads(Path(kinds_path).read_text(encoding="utf-8"))
    source = Source(video)
    path = out / "tracks_raw.json"
    done = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    rows = [prepare(r, kinds) for r in read_inventory(inventory)]
    todo = [r for r in rows if (r["id"] in wanted if wanted else r["id"] not in done)]
    for i, row in enumerate(todo, 1):
        done[row["id"]] = res = track(source, row, out)
        path.write_text(json.dumps(done, ensure_ascii=False), encoding="utf-8")
        print(f"{i}/{len(todo)} {row['id']} " + (res.get("error") or f"{res['first_frame']}-{res['last_frame']} hold {res['hold_first']}-{res['hold_last']} "
              f"seen {res['seen_frames']} median {res['hold_median']} moving {len(res['motion'])}"), flush=True)
    for short, long in pairs:
        print(short, long, "handover onset, added pixels, score before, score at:", chain(source, done, out, short, long))
        path.write_text(json.dumps(done, ensure_ascii=False), encoding="utf-8")


if __name__ == "__main__":
    main()
