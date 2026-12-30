"""tracks_raw.json + edges.json + motion.json + inventory.tsv -> telops_tracked.json, telops_en.tsv, telop_coverage.json.

Inputs (all in <episode_dir>/build/graphics/): tracks_raw.json (graphic_track.py), edges.json (graphic_edges.py, optional),
motion.json (graphic_motion.py or entrances.py, optional), inventory.tsv (jp, en, speaker columns), graphics.config.json.
Steps per instance: drop frames the kind's motion rule rejects (`trim`); add fade ramps and wipe windows (`extend`); let a panel title
take its body's motion (`panel_titles`); apply measured entrances and reviewed fade spans (`override`); end a short progressive caption
where its long one starts (`chains`); then fill outline/rim colours, cps and motion type. Ids the tracker could not read are listed in
telop_coverage.json `failed`; the command exits 1 unless each is named in config `drops`.
telops_tracked.json row: id kind(skill kind) kind_detail(tracker kind) speaker jp en start end first_frame last_frame hold_first hold_last
ref box fill edge outline_px rim rim_px motion{frame:[match,dx,dy,sx,sy,corr]} alpha{frame:a} reveal{frame:[x0,x1]} motion_type cps ...
usage: uv run --no-project --with numpy --with scipy --with fonttools python3 sehasu_graphics/export_tracks.py <episode_dir>
"""
import json
import sys
from statistics import median

import _bootstrap
from config import Graphics

STILL = [0, 0, 1.0, 1.0]


def dist(a, b):
    return max(abs(int(a[i:i + 2], 16) - int(b[i:i + 2], 16)) for i in (2, 4, 6))


def outline(rings, fill):
    rings = [r for r in rings if r]
    edge = rings[1] if len(rings) > 1 else fill
    width = 0
    for r in rings:
        if dist(r, edge) < 50 or (width == 0 and dist(r, fill) < 50):
            width += 1
        else:
            break
    outer = rings[width:width + 7] or [edge]
    rim = min(outer, key=lambda c: sum(int(c[i:i + 2], 16) for i in (2, 4, 6)))
    return edge, width, rim, sum(1 for r in outer if dist(r, rim) < 40)


def plausible(kind, v, prev):
    match, dx, dy, sx, sy, rest = v
    if abs(dx) <= 2 and abs(dy) <= 2 and abs(sx - 1) <= 0.02 and abs(sy - 1) <= 0.02:
        return rest >= (0.5 if kind.get("soft") else 0.75)
    if match < 0.6:
        return False
    rule = kind.get("entry_rule")
    if rule == "sliding":
        side = abs(dx) >= abs(prev[1]) and abs(dy) <= 4 and dx > 0
        rise = abs(dx) <= 2 and dy > 0 and dy >= prev[2]
        return side or rise
    if rule == "title":
        return abs(dx) <= 4 and dy < 0 and abs(dy) >= abs(prev[2])
    if rule == "plate":
        return sx < 1 and sx <= prev[3] + 0.03 and abs(dy) <= 36
    return False


def span(t):
    frames = [t["hold_first"], t["hold_last"], *map(int, t["motion"]), *map(int, t.get("reveal", {}))]
    t["first_frame"], t["last_frame"] = min(frames), max(frames)


def trim(t, kind):
    keep = {}
    for step, edge in ((-1, t["hold_first"]), (1, t["hold_last"])):
        n, prev = edge + step, [1, 0, 0, 1.0, 1.0, 1]
        while str(n) in t["motion"] and plausible(kind, t["motion"][str(n)], prev):
            prev = keep[str(n)] = t["motion"][str(n)]
            n += step
    t["rejected_motion_frames"] = len(t["motion"]) - len(keep)
    t["motion"] = keep
    span(t)


def extend(t, edge):
    alpha = {}
    for n, a in edge.get("alpha", {}).items():
        moved = t["motion"].get(n)
        if not moved or moved[1:5] == STILL:
            t["motion"][n] = [1, 0, 0, 1.0, 1.0, edge["fade"][n][1]]
            alpha[n] = a
    t["alpha"] = alpha
    if edge.get("reveal"):
        t["motion"] = {n: v for n, v in t["motion"].items() if n not in alpha}
        t["alpha"] = {}
        frames = sorted(map(int, edge["reveal"]))
        full = max(b - a for a, b in edge["reveal"].values())
        done = next(n for n in frames if edge["reveal"][str(n)][1] - edge["reveal"][str(n)][0] >= full - 2)
        t["reveal"] = {str(n): edge["reveal"][str(n)] for n in frames if n < done}
        t["motion"] = {n: v for n, v in t["motion"].items() if int(n) > t["hold_last"]}
        t["hold_first"] = frames[0]
    span(t)


def interpolate(points, n):
    (a, x), (b, y) = next((p, q) for p, q in zip(points, points[1:]) if p[0] <= n <= q[0])
    return x + (y - x) * (n - a) / (b - a)


def override(t, found):
    if "hold_first" in found:
        t["hold_first"] = found["hold_first"]
        t["motion"] = {n: v for n, v in t["motion"].items() if int(n) > t["hold_last"]} | found.get("motion", {})
        if "reveal" in found:
            t.pop("reveal", None)
            if found["reveal"]:
                t["reveal"] = found["reveal"]
        t["alpha"] = {n: v for n, v in t.get("alpha", {}).items() if int(n) > t["hold_last"]}
    if "fade" in found:
        first, last = found["fade"]
        points = [(first - 1, 1.0), *sorted((int(n), v) for n, v in t.get("alpha", {}).items() if first <= int(n) <= last), (last + 1, 0.0)]
        t["hold_last"] = first - 1
        t["alpha"] = {str(n): round(interpolate(points, n), 3) for n in range(first, last + 1)}
        t["motion"] = {n: v for n, v in t["motion"].items() if int(n) < t["hold_first"]} | {n: [1, 0, 0, 1.0, 1.0, 1] for n in t["alpha"]}
    span(t)


def normalise_fills(rows, cfg):
    rgb = lambda c: [int(c[i:i + 2], 16) for i in (8, 6, 4)]
    talk = [r for r in rows if cfg.kind(r["kind_detail"]).get("normalise_fill")]
    for speaker in {r["speaker"] for r in talk}:
        own = [r for r in talk if r["speaker"] == speaker]
        middle = [int(median(rgb(r["fill"])[i] for r in own)) for i in range(3)]
        for r in own:
            if max(abs(a - b) for a, b in zip(rgb(r["fill"]), middle)) > 25:
                r["sampled_fill"], r["fill"] = r["fill"], "&H00%02X%02X%02X&" % tuple(middle[::-1])


def merge_titles(by_id, titles):
    for title, body in titles.items():
        if title in by_id and body in by_id:
            head, main_row = by_id[title], by_id[body]
            own = {n: v for n, v in head["motion"].items() if int(n) < main_row["first_frame"]}
            head["motion"], head["alpha"] = own | main_row["motion"], main_row.get("alpha", {})
            for key in ("ref", "last_frame", "hold_first", "hold_last"):
                head[key] = main_row[key]
            head["first_frame"] = min([main_row["first_frame"], *map(int, own)])


def finish(r, kind, fps):
    r["start"], r["end"] = round(r["first_frame"] / fps, 4), round((r["last_frame"] + 1) / fps, 4)
    r["edge"], r["outline_px"], r["rim"], r["rim_px"] = outline(r["rings"], r["fill"])
    r["kind_detail"], r["kind"], r["speaker_tsv"] = r["kind"], kind["skill_kind"], r["speaker"]
    r["motion"] = {n: v for n, v in r["motion"].items() if r["first_frame"] <= int(n) <= r["last_frame"]}
    still = all(v[1:5] == STILL for v in r["motion"].values())
    r["motion_type"] = "wipe" if r.get("reveal") else "cut" if not r["motion"] else "fade" if r.get("alpha") else "still-edge" if still else "move"
    r["motion_columns"] = ["match", "dx", "dy", "sx", "sy", "correlation_at_rest"]
    r["cps"] = round(len(r["en"].replace("\\N", " ")) / (r["end"] - r["start"]), 1)


def overlaps(rows):
    found = []
    for i, a in enumerate(rows):
        for b in rows[i + 1:]:
            if b["first_frame"] > a["last_frame"]:
                break
            (ax, ay, aw, ah), (bx, by, bw, bh) = a["box"], b["box"]
            if min(ax + aw, bx + bw) - max(ax, bx) > 8 and min(ay + ah, by + bh) - max(ay, by) > 8:
                found.append([a["id"], b["id"], b["first_frame"], a["last_frame"]])
    return found


def main():
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    cfg = Graphics(sys.argv[1])
    fps = cfg.source().fps
    raw, edges, measured = cfg.json("tracks_raw.json"), cfg.json("edges.json", {}), cfg.json("motion.json", {})
    for key, span_ in cfg.get("fades", {}).items():
        measured.setdefault(key, {})["fade"] = span_
    drops, rows, failed, kinds = cfg.get("drops", {}), [], [], {}
    for src in cfg.inventory():
        t = raw.get(src["id"])
        kinds[src["id"]] = cfg.kind(src["kind"])
        if src["id"] in drops:
            continue
        if not t or "error" in t:
            failed.append({"id": src["id"], "jp": src["jp"], "reason": t["error"] if t else "not tracked"})
            continue
        t = dict(t, jp=src["jp"], en=src["en"], speaker=src.get("speaker", ""))
        trim(t, kinds[src["id"]])
        if edges.get(src["id"]):
            extend(t, edges[src["id"]])
        rows.append(t)
    by_id = {r["id"]: r for r in rows}
    merge_titles(by_id, cfg.get("panel_titles", {}))
    for key, found in measured.items():
        if key in by_id:
            override(by_id[key], found)
    for short, long in cfg.get("chains", {}).items():
        if short in by_id and long in by_id:
            by_id[short]["last_frame"] = min(by_id[short]["last_frame"], by_id[long]["first_frame"] - 1)
            by_id[short]["hold_last"] = min(by_id[short]["hold_last"], by_id[short]["last_frame"])
    for r in rows:
        finish(r, kinds[r["id"]], fps)
    rows.sort(key=lambda r: (r["first_frame"], r["box"][1], r["box"][0]))
    normalise_fills(rows, cfg)
    cfg.write("telops_tracked.json", rows)
    (cfg.out / "telops_en.tsv").write_text("".join("\t".join(map(str, [r["start"], r["end"], *r["box"], r["kind"], r["speaker"], r["jp"], r["en"]])) + "\n" for r in rows), encoding="utf-8")
    notes = cfg.get("coverage_notes", {})
    coverage = {"fps": fps, "instances": len(rows) + len(failed) + len(drops), "tracked": len(rows), "failed": failed, "dropped": drops,
                "overlaps": overlaps(rows), "over_20_cps": [[r["id"], r["cps"], r["en"]] for r in rows if r["cps"] > 20]} | notes
    cfg.write("telop_coverage.json", coverage)
    print(json.dumps({k: (len(v) if isinstance(v, (list, dict)) else v) for k, v in coverage.items()}))
    if failed:
        sys.exit(f"{len(failed)} instances not tracked and not in config `drops`: {[f['id'] for f in failed]}")


if __name__ == "__main__":
    main()
