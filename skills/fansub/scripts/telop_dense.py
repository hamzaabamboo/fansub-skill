"""Frame-accurate times and colours for the video's own captions, reading EVERY frame -> build/telops_tracked.json.

For each caption in build/telops_en.tsv the box is decoded at full frame rate from SPAN s before to
SPAN s after its 1-s OCR span, and read with RapidOCR (PaddleOCR PP-OCR Japanese recogniser on ONNX
Runtime, ~10 ms per crop): every STEP-th frame, then every frame between two reads that disagree, so
each edge is exact to the frame. Recognition only (the crop is the line); rows that never read are
retried with text detection (multi-line boxes). WORKERS processes share the rows; results stream to
build/telops_dense.jsonl (a rerun resumes, delete it to start over). A frame shows the caption when the read text
matches THIS caption's Japanese (similarity >= MATCH). The caption's interval is the run of
matching frames that contains the most matches, bridging dropouts of up to GAP frames (fades,
motion blur). Text, not pixels, decides presence, so neighbouring captions in the same box and
static backgrounds cannot extend it. Consecutive captions in overlapping boxes are cut at the
handover so they never overlap. Per-frame match curves go to build/telops_dense_curves.json.

Colours: speech captions (kind "talk") use their speaker's colour from `telop.palette` (default:
every speaker's saturated `telop_fill`); the speaker comes from the eye-checked telops_en.tsv. The
ink sampled at the middle frame is matched to the palette only as a review hint (`speaker_ink`):
sampling picks up skin and clothes, so it never overrides the speaker. Other captions keep the ink.
usage: uv run --no-project --with numpy --with rapidocr --with onnxruntime python3 telop_dense.py <episode_dir>
"""
import csv
import json
import subprocess
import sys
from difflib import SequenceMatcher

import numpy as np
from rapidocr import LangRec, RapidOCR

from fansub_lib import ass_colour, boxes_overlap, colour_rgb, decode_box, episode_from_argv

MATCH = 0.55
SPAN = 2.5
GAP = 4
STEP = 3
WORKERS = 4
ep = episode_from_argv()
fps = ep.fps
palette = ep.cfg.get("telop", {}).get("palette") or {
    k: v["telop_fill"] for k, v in ep.cfg["speakers"].items()
    if "telop_fill" in v and max(int(v["telop_fill"][i:i + 2], 16) for i in (4, 6, 8)) - min(int(v["telop_fill"][i:i + 2], 16) for i in (4, 6, 8)) > 40}
rows = [r for r in csv.reader(open(ep.path("telops_en.tsv"), encoding="utf-8"), delimiter="\t") if len(r) >= 10]
engine = RapidOCR(params={"Rec.lang_type": LangRec.JAPAN, "Global.log_level": "critical", "EngineConfig.onnxruntime.intra_op_num_threads": 1})


def norm(s):
    return "".join(ch for ch in s if ch.isalnum())


def read(img, det=False):
    res = engine(np.ascontiguousarray(img[..., ::-1]), use_det=det, use_cls=False)
    return "".join(res.txts or [])


def ink(img):
    px = img.reshape(-1, 3).astype(int)
    sat = px.max(axis=1) - px.min(axis=1)
    white = (px.min(axis=1) > 215) & (sat < 30)
    w2 = white.reshape(img.shape[:2])
    near = np.zeros_like(w2)
    for d in (2, 4, 6):
        near |= np.roll(w2, d, 0) | np.roll(w2, -d, 0) | np.roll(w2, d, 1) | np.roll(w2, -d, 1)
    near = near.reshape(-1) & ~white
    dark = px.sum(axis=1) < 200
    cand = px[near & (sat > 40) & ~dark]
    rim = np.median(px[near & dark], axis=0) if (near & dark).sum() > 30 else np.array([20, 20, 30])
    if len(cand) < 60:
        return None, rim
    vals, counts = np.unique(cand // 12, axis=0, return_counts=True)
    return np.minimum(255, vals[counts.argmax()] * 12 + 6), rim


def runs(ok):
    out, start, miss = [], None, 0
    for k, v in enumerate(ok):
        if v:
            start = k if start is None else start
            miss, last = 0, k
        elif start is not None:
            miss += 1
            if miss > GAP:
                out.append((start, last))
                start, miss = None, 0
    if start is not None:
        out.append((start, last))
    return out


def track(i, r):
    s, e = float(r[0]), float(r[1])
    box = list(map(int, r[2:6]))
    x0, y0 = max(0, box[0] - 10) // 2 * 2, max(0, box[1] - 10) // 2 * 2
    w = (min(1920, box[0] + box[2] + 10) - x0) // 2 * 2
    h = (min(1080, box[1] + box[3] + 10) - y0) // 2 * 2
    a = max(0.0, s - SPAN + 0.5)
    f = decode_box(ep, x0, y0, w, h, a, e + SPAN - 0.5)
    target = norm(r[8])
    base = {"box": box, "kind": r[6], "speaker_tsv": r[7], "jp": r[8], "en": r[9]}
    for det in (False, True):
        score = [None] * len(f)

        def sc(k):
            if score[k] is None:
                score[k] = SequenceMatcher(None, target, norm(read(f[k], det))).ratio()
            return score[k]

        for k in range(0, len(f), STEP):
            sc(k)
        for k in range(0, len(f) - STEP, STEP):
            if (sc(k) >= MATCH) != (sc(k + STEP) >= MATCH):
                for m in range(k + 1, k + STEP):
                    sc(m)
        filled = [v if v is not None else score[k - k % STEP] for k, v in enumerate(score)]
        ok = [v >= MATCH for v in filled]
        found = runs(ok)
        if found:
            break
    curve = [round(v, 2) for v in filled]
    if not found:
        return {"start": s, "end": e, "speaker": r[7], "read": False, **base}, curve
    first, last = max(found, key=lambda p: sum(ok[p[0]:p[1] + 1]))
    fill, rim = ink(f[(first + last) // 2])
    spk, ink_spk = r[7], None
    if r[6] == "talk" and palette and fill is not None:
        ink_spk = min(palette, key=lambda k: np.abs(colour_rgb(palette[k]) - fill).sum())
    if r[6] == "talk" and spk in palette:
        fill = colour_rgb(palette[spk])
    white_cap = fill is None or fill.min() > 200
    return ({"start": round(a + first / fps, 3), "end": round(a + (last + 1) / fps, 3), "speaker": spk, "speaker_ink": ink_spk, "read": True, "det": det,
             "frames_read": int(sum(ok[first:last + 1])), "frames": last - first + 1, "runs": len(found), **base,
             "fill": ass_colour(fill if fill is not None else [255, 255, 255]),
             "edge": ass_colour(rim) if white_cap else "&H00FFFFFF&", "rim": ass_colour(rim) if not white_cap else "&H00FFFFFF&"}, curve)


part = ep.path("telops_dense.jsonl")
if len(sys.argv) > 3 and sys.argv[2] == "--shard":
    k_, n_ = int(sys.argv[3]), int(sys.argv[4])
    have = {json.loads(l)["row"] for l in open(part, encoding="utf-8")} if part.exists() else set()
    for i in [j for j in range(len(rows)) if j not in have][k_::n_]:
        res, curve = track(i, rows[i])
        with open(part, "a", encoding="utf-8") as fh:
            fh.write(json.dumps({"row": i, "res": res, "curve": curve}, ensure_ascii=False) + "\n")
        print(f"shard {k_}: row {i}", flush=True)
    sys.exit()
done = {json.loads(l)["row"] for l in open(part, encoding="utf-8")} if part.exists() else set()
if len(done) < len(rows):
    procs = [subprocess.Popen([sys.executable, __file__, sys.argv[1], "--shard", str(k), str(WORKERS)]) for k in range(WORKERS)]
    for p_ in procs:
        p_.wait()
got = {}
for l in open(part, encoding="utf-8"):
    d = json.loads(l)
    got[d["row"]] = d
out = [got[k]["res"] for k in range(len(rows))]
for o_ in out:
    if o_["read"] and o_["kind"] == "talk":
        o_["speaker_ink"] = o_.get("speaker_ink") or (o_["speaker"] if o_["speaker"] != o_["speaker_tsv"] else None)
        o_["speaker"] = o_["speaker_tsv"]
        if o_["speaker"] in palette:
            o_["fill"] = palette[o_["speaker"]]
curves = {k: got[k]["curve"] for k in range(len(rows))}
origin = {k: max(0.0, float(rows[k][0]) - SPAN + 0.5) for k in range(len(rows))}


def score_at(k, t):
    i = round((t - origin[k]) * fps)
    return curves[k][i] if 0 <= i < len(curves[k]) else 0.0


for k in range(len(rows)):
    if not out[k]["read"]:
        continue
    rivals = [j for j in range(len(rows)) if j != k and boxes_overlap(out[k]["box"], out[j]["box"])
              and origin[j] < origin[k] + len(curves[k]) / fps and origin[k] < origin[j] + len(curves[j]) / fps]
    ok = [v >= MATCH and all(score_at(j, origin[k] + i / fps) < v for j in rivals) for i, v in enumerate(curves[k])]
    found = runs(ok)
    if not found:
        out[k]["read"] = False
        continue
    first, last = max(found, key=lambda p: sum(ok[p[0]:p[1] + 1]))
    out[k]["start"], out[k]["end"] = round(origin[k] + first / fps, 3), round(origin[k] + (last + 1) / fps, 3)
    out[k]["rivals"] = len(rivals)
out.sort(key=lambda c: c["start"])
for p in range(len(out)):
    for q in range(p + 1, len(out)):
        if out[q]["start"] >= out[p]["end"]:
            break
        if boxes_overlap(out[p]["box"], out[q]["box"]):
            out[p]["end"] = min(out[p]["end"], out[q]["start"])
ep.write("telops_tracked.json", out)
ep.write("telops_dense_curves.json", curves)
print(len(out), "captions;", sum(not o["read"] for o in out), "never read;", sum(o.get("runs", 1) > 1 for o in out), "with several runs;",
      sum(o["read"] and o.get("speaker_ink") not in (None, o["speaker"]) for o in out), "talk captions whose sampled ink disagrees with their speaker (review list, not applied)")
