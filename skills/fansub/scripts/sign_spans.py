"""Frame-accurate spans for signs that cover a graphic the video shows on and off (e.g. a rules table).

episode.json `sign_detect`: {"note": prefix of the sign notes to retime, "probe": [x, y, w, h] (even
numbers, a strip through the graphic's own border), "ref_time": a second where it is on screen,
"tol": mean abs RGB difference to count as present, "min_on": s, "min_gap": s}. The probe strip
is read on every frame, timed by real pts (a span starts a quarter frame before its first frame); the graphic is present where the strip matches the reference frame.
Every sign whose note starts with `note` is replaced by one copy per detected interval (events
unchanged), so the cover never lags or leads the graphic by even one frame.
usage: run.sh sign_spans.py <episode_dir>
"""
import json
import re

import numpy as np

from fansub_lib import decode_pts, episode_from_argv

ep = episode_from_argv()

cfgs = ep.cfg["sign_detect"] if isinstance(ep.cfg["sign_detect"], list) else [ep.cfg["sign_detect"]]
path = ep.root / "episode.json"
doc = json.loads(path.read_text(encoding="utf-8"))
for cfg in cfgs:
    x, y, w, h = cfg["probe"]
    pts, f = decode_pts(ep, 0.0, 10 ** 7, (x, y, w, h))
    pts.append(pts[-1] + 1 / ep.fps)
    ref = f[int(np.searchsorted(pts, cfg["ref_time"]))]
    on = np.abs(f - ref).mean(axis=(1, 2, 3)) < cfg.get("tol", 18)
    spans, start = [], None
    for k, v in enumerate(np.append(on, False)):
        if v and start is None:
            start = k
        elif not v and start is not None:
            spans.append([pts[start] - 0.25 / ep.fps, pts[k] - 0.25 / ep.fps])
            start = None
    merged = []
    for s, e in spans:
        if merged and s - merged[-1][1] < cfg.get("min_gap", 0.2):
            merged[-1][1] = e
        else:
            merged.append([s, e])
    merged = [[round(s, 3), round(e, 3)] for s, e in merged if e - s >= cfg.get("min_on", 1.0)]
    keep = [s for s in doc["signs"] if not s.get("note", "").startswith(cfg["note"])]
    template = next(s for s in doc["signs"] if s.get("note", "").startswith(cfg.get("template", cfg["note"])))
    if "dy" in cfg:
        template = json.loads(re.sub(r"\\\\pos\((\d+),(\d+)\)", lambda m: f"\\\\pos({m.group(1)},{int(m.group(2)) + cfg['dy']})", json.dumps(template)))
        template["note"] = cfg["note"]
    doc["signs"] = keep + [{**template, "start": s, "end": e} for s, e in merged]
    print(cfg["note"], len(merged), "spans:", merged)
path.write_text(json.dumps(doc, ensure_ascii=False, indent=1), encoding="utf-8")
