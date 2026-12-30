"""QA every typeset caption: build/telop_qa.json + build/frames/telop_qa_NN.jpg (look at all of them).

For each sign in build/telop_signs.json, renders the frame at its middle with the current ASS and the
clean source frame, then measures:
- en_box: where the English landed (pixels that changed outside the Japanese box, or inside it for
  replaced boxes), its centre offset from the caption box centre, and whether it touches a frame edge
- colour: rendered English fill (commonest saturated colour) vs the sampled Japanese fill
Sheets: 3 columns x 6 rows, each tile = crop around box + English, in telop_signs.json order;
the index list is in telop_qa.json.
usage: run.sh qa_telops.py <episode_dir>
"""
from concurrent.futures import ThreadPoolExecutor
import subprocess

import numpy as np

from fansub_lib import colour_rgb, episode_from_argv, mpv_frame, rgb

ep = episode_from_argv()
signs = ep.read("telop_signs.json")
tmp = ep.build / "qa_tmp"
tmp.mkdir(exist_ok=True)


def check_one(item):
    i, s = item
    q = s["qa"]
    x, y, w, h = [max(0, v) for v in q["box"]]
    w, h = min(w, 1920 - x), min(h, 1080 - y)
    t = (s["start"] + s["end"]) / 2
    on_p, off_p = tmp / f"on_{i}.png", tmp / f"off_{i}.png"
    on = rgb(mpv_frame(ep, t, on_p)).astype(int)
    off = rgb(mpv_frame(ep, t, off_p, subs=False)).astype(int)
    on_p.unlink(missing_ok=True)
    off_p.unlink(missing_ok=True)
    diff = np.abs(on - off).max(axis=2) > 40
    dialogue = np.zeros_like(diff)
    dialogue[:240] = True
    region = diff.copy()
    if not q["replace"]:
        region[y:y + h, x:x + w] = False
    region &= ~dialogue
    ys, xs = np.nonzero(region)
    r = {"i": i, "t": round(t, 2), "note": s["note"], "box": q["box"]}
    if len(ys):
        eb = [int(xs.min()), int(ys.min()), int(xs.max()), int(ys.max())]
        r["en_box"] = eb
        r["centre_dx"] = round((eb[0] + eb[2]) / 2 - (x + w / 2), 1)
        r["edge"] = eb[0] <= 2 or eb[2] >= 1917 or eb[1] <= 2 or eb[3] >= 1077
        px = on[region]
        sat = px[(px.max(axis=1) - px.min(axis=1)) > 30]
        if len(sat) > 30 and not q["replace"]:
            vals, counts = np.unique(sat // 12, axis=0, return_counts=True)
            got = vals[counts.argmax()] * 12 + 6
            want = colour_rgb(q["fill"])
            r["fill_diff"] = int(np.abs(got - want).max())
    else:
        eb = [x, y, x + w, y + h]
        r["en_box"] = None
    cx0, cy0 = max(0, min(x, eb[0]) - 30), max(0, min(y, eb[1]) - 30)
    cx1, cy1 = min(1920, max(x + w, eb[2]) + 30), min(1080, max(y + h, eb[3]) + 30)
    tile = on[cy0:cy1, cx0:cx1].astype(np.uint8)
    th = 200
    tw = int(tile.shape[1] * th / tile.shape[0])
    if tw > 640:
        tw, th = 640, int(tile.shape[0] * 640 / tile.shape[1])
    idx = np.clip((np.arange(th)[:, None] * tile.shape[0] / th).astype(int), 0, tile.shape[0] - 1)
    jdx = np.clip((np.arange(tw)[None, :] * tile.shape[1] / tw).astype(int), 0, tile.shape[1] - 1)
    small = np.full((210, 650, 3), 30, np.uint8)
    small[5:5 + th, 5:5 + tw] = tile[idx, jdx]
    return r, small


with ThreadPoolExecutor(max_workers=4) as ex:
    res = list(ex.map(check_one, enumerate(signs)))
report, tiles = [x[0] for x in res], [x[1] for x in res]
ep.write("telop_qa.json", report)
for p in (ep.frames.glob("telop_qa_*.jpg")):
    p.unlink()
for n in range(0, len(tiles), 18):
    group = tiles[n:n + 18] + [np.full((210, 650, 3), 30, np.uint8)] * (18 - len(tiles[n:n + 18]))
    sheet = np.concatenate([np.concatenate(group[r * 3:r * 3 + 3], axis=1) for r in range(6)], axis=0)
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{sheet.shape[1]}x{sheet.shape[0]}", "-i", "-",
                    "-q:v", "3", str(ep.frames / f"telop_qa_{n // 18:02d}.jpg")], input=sheet.tobytes(), check=True)
for f in tmp.glob("*.png"):
    f.unlink()
tmp.rmdir()
bad_c = [r["i"] for r in report if r.get("en_box") and abs(r["centre_dx"]) > 8]
bad_e = [r["i"] for r in report if r.get("edge")]
bad_f = [r["i"] for r in report if r.get("fill_diff", 0) > 45]
miss = [r["i"] for r in report if not r.get("en_box")]
print(len(report), "captions; off-centre", len(bad_c), bad_c[:20], "; edge", bad_e, "; colour", len(bad_f), bad_f[:20],
      "; english not found", miss, "; sheets", (len(tiles) + 17) // 18)
