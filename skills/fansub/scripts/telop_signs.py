"""Typeset the video's own captions -> build/telop_signs.json (signs that build.py adds to the ASS).

Input: build/telops_tracked.json (telop_dense.py: frame-exact times, ink colours) or, before that
exists, build/telops_en.tsv rows `start end x y w h kind speaker JP EN` (box from OCR, checked by eye).
Look: episode.json `telop`:
  styles {kind: style}, size [k, min, max], max_width px,
  avoid_top y, skip [[start, end]], fixed_colour [kinds], colour_splits {JP: [[part, colour], [part, colour]]},
  caption_anchor {JP: {position [x, y, an], from, to, size} or, for a gloss beside a blue wordmark,
    {position, logo_word_size, logo_word_box [x, y, w, h] of the wordmark in the source}}, fades {JP: [in_ms, out_ms]}, frame_spans {JP: [{box, first, cut}]},
  replace [kinds], replace_style, replace_settle [kinds],
  replace_full [kinds], replace_grow [kinds], replace_lotus [kinds], replace_margin.
  Single-line boxed text fits both measured dimensions using the episode font's glyph outlines.

Captions (kinds not in `replace`): the English sits a fixed gap (6% of its size) above the measured
top of the Japanese lettering, centred on it, ONE line, sized from the caption height and shrunk to
the caption's width (+15%, down to 85% of the minimum size), then to the frame. Every sign uses
the ink measured in its source crop.
Boxed text (kinds in `replace`: narration panels, name plates): the Japanese is covered with the
panel's own measured colour, clipped inside the panel, and the English is fitted inside the cover.
`replace_settle` kinds are shown only while their graphic is still: measured on the cover box itself (the text box
alone misses a slide that starts at the panel edge).
A talk caption that repeats a dialogue cue (similarity >= 0.8, overlapping in time) carries that
cue's English and `covers` it; build.py then drops that top-band line, so a line is never shown twice.
Captions that split one cue into parts also `covers` it with `covers_part`; build.py keeps that line for its
full span, since the parts carry only fragments.
Prints `stacked pairs` (captions overlapping in time and place), which must be 0.
usage: run.sh telop_signs.py <episode_dir>
"""
import csv
import json
import math
import re
import subprocess
from functools import partial
from difflib import SequenceMatcher
from itertools import accumulate, groupby

from fansub_lib import Styles, episode_from_argv
from telop_graphics import companion_title, frame_boundary, gold, panel_section, slide_track, typeset_graphic
from telop_ink import measure_ink
from telop_layout import occupied, place, source_rect
from telop_optical import place_optical, source_edge
from telop_raster import Raster
from telop_measure import Measure

ep = episode_from_argv()
cfg = ep.cfg["telop"]
STY = Styles(ep, ep.cfg["styles"])
M = Measure(ep)
K, LO, HI = cfg["size"]
REPLACE = cfg.get("replace", [])
FIXED = cfg.get("fixed_colour", [])
SPLITS = cfg.get("colour_splits", {})
READING_CPS = 20
cues_path = ep.root / "cues.json"
cues_raw = json.loads(cues_path.read_text(encoding="utf-8")) if cues_path.exists() else []
CUES = cues_raw["cues"] if isinstance(cues_raw, dict) else cues_raw


def norm_jp(s):
    return re.sub(r"[\s。、！？!?「」『』・…ー〜~\-（）()\"']", "", s)


def inside(part, whole):
    return sum(m.size for m in SequenceMatcher(None, part, whole, autojunk=False).get_matching_blocks()) / len(part)


def greedy(style, text, size, limit):
    lines, cur = [], ""
    for word in text.split(" "):
        test = f"{cur} {word}".strip()
        if cur and STY.width(style, test, size) > limit:
            lines.append(cur)
            cur = word
        else:
            cur = test
    lines.append(cur)
    return lines


def wrap(style, text, size, limit):
    lines = greedy(style, text, size, limit)
    if len(lines) == 2:
        words = text.split(" ")
        best = min(range(1, len(words)),
                   key=lambda k: max(STY.width(style, " ".join(words[:k]), size), STY.width(style, " ".join(words[k:]), size)))
        return [" ".join(words[:best]), " ".join(words[best:])]
    if len(lines) > 2:
        even = greedy(style, text, size, STY.width(style, text, size) / len(lines) * 1.12)
        if len(even) == len(lines):
            return even
    return lines


def match_dialogue(start, end, jp):
    nj = norm_jp(jp)
    if len(nj) < 2:
        return None
    best, best_score = None, 0.0
    for c in CUES:
        if c.get("role") != "main" or c["end"] < start - 0.5 or c["start"] > end + 0.5:
            continue
        cj = norm_jp(c.get("source", ""))
        if nj != cj and nj in cj:
            continue
        score = SequenceMatcher(None, nj, cj).ratio() if cj else 0.0
        if score >= 0.8 and score > best_score:
            best, best_score = c, score
    return best


def source_rows():
    tracked_path = ep.path("telops_tracked.json")
    tracked = ep.read("telops_tracked.json") if tracked_path.exists() else []
    with ep.path("telops_en.tsv").open(encoding="utf-8") as src:
        for r in csv.reader(src, delimiter="\t"):
            if len(r) < 10:
                continue
            a, b, box = float(r[0]), float(r[1]), list(map(int, r[2:6]))
            matches = [t for t in tracked if t.get("read") and (t["kind"], t["jp"], t["box"]) == (r[6], r[8], box)
                       and t["start"] < b and t["end"] > a]
            for t in matches:
                yield {"start": t["start"], "end": t["end"], "box": box, "kind": r[6], "spk": t["speaker"], "jp": r[8], "en": r[9], "track": t}
            if not matches:
                yield {"start": a, "end": b, "box": box, "kind": r[6], "spk": r[7], "jp": r[8], "en": r[9], "track": None}


def caption_geometry(row):
    box = row["box"]
    kind, jp = row["kind"], row["jp"].strip()
    if kind in REPLACE + FIXED:
        return box, None
    mid = (row["start"] + row["end"]) / 2
    sampled = M.caption_colours(mid, *box, dark_only=kind == "card" and jp in SPLITS)
    fill = None
    if sampled:
        fill, _, _, box = sampled
    if kind in cfg.get("match_source", []) and row["track"]:
        fill = row["track"]["fill"]
    if jp not in SPLITS:
        g = M.glyph_top(mid, *row["box"])
        if g is not None:
            x, y, w, h = box
            box = [g[1], g[0], g[2] - g[1] + 1, y + h - g[0]]
    return box, fill


def fit_box(style, en, w, h):
    margin = cfg.get("replace_margin", 4)
    _, ink_h, _ = STY.ink(style, en, 100)
    low, high = 1, int((h - 2 * margin) * 100 / ink_h)
    while low < high:
        size = (low + high + 1) // 2
        ink_w, _, _ = STY.ink(style, en, size)
        if ink_w <= w - 2 * margin:
            low = size
        else:
            high = size - 1
    return low, STY.ink(style, en, low)[2]


def place_boxed(row, style, en, box):
    kind = row["kind"]
    start, end = row["start"], row["end"]
    mid = (start + end) / 2
    bg, (x, y, w, h) = M.background(mid, *box, full=kind in cfg.get("replace_full", []))
    if kind in cfg.get("replace_full", []):
        x, y, w, h = M.clamp_box(mid, x, y, w, h, bg)
    clip, fit_width = "", None
    if kind in cfg.get("replace_lotus", []):
        y, h, edges = M.lotus_panel(mid, x, y, w, h, bg)
        notches = [list(run) for inside, run in groupby(enumerate(edges), key=lambda p: p[1] < x + w) if inside]
        if notches:
            petal = max(notches, key=len)
            first, last = petal[0][0], petal[-1][0] + 1
            contour = list(accumulate(edges[first:last], max))
            edges = [x + w] * first + contour + [x + w] * (h - last)
        boundary = [(edges[0], y)]
        for i, (previous, edge) in enumerate(zip(edges, edges[1:]), 1):
            if edge != previous:
                boundary.extend(((previous, y + i), (edge, y + i)))
        boundary.append((edges[-1], y + h))
        points = " ".join(f"{px} {py}" for px, py in [*boundary, (x, y + h)])
        clip = f"\\clip(m {x} {y} l {points})"
        fit_width = min(edges) - x
    if kind in cfg.get("replace_grow", []):
        x, w = M.panel_span(mid, x, y, w, h, bg)
        g = M.glyph_box(mid, *row["box"], bg)
        if g:
            gy0, gy1 = max(y, g[0]), min(y + h, g[0] + g[1])
            if gy1 - gy0 > 10:
                y, h = gy0, gy1 - gy0
    fit_width = fit_width or w
    if kind in cfg.get("replace_settle", []):
        start, end = M.settled(start, end, x, y, w, h)
    cover = {"layer": 7, "style": "Shape", "tags": f"\\an7\\pos({x},{y})\\1c{bg}\\bord0\\shad0{clip}\\p1", "shape": [w, h, 0]}
    offset = 0.0
    if "\n" not in row["jp"] and (kind != "narration" or h < 120):
        size, offset = fit_box(style, en, fit_width, h)
        lines = [en]
    else:
        limit, size = w - 24, min(HI, max(h * 0.85, 48))
        lines = wrap(style, en, size, limit)
    while len(lines) > 1 and (size * 1.15 * len(lines) > h or max(STY.width(style, l, size) for l in lines) > limit) and size > 16:
        size *= 0.94
        lines = wrap(style, en, size, limit)
    return start, end, cover, [x, y, w, h], size, lines, (5, y + h / 2 - offset, x + fit_width / 2), fit_width


def source_size(style, en, row, fill):
    """English size matching the source lettering: the cap height of 'H' equals the source glyph height times
    the font's H-to-kana ink ratio (glyph height minus the outline top and bottom), shrunk so one line fits the
    caption's measured width. `telop.size_from` maps a caption's Japanese to {box, lines}: the sub-box whose
lettering sets the size and how many touching lines its ink band holds (a card whose title line is too large to
fit in English is sized from its smaller lines). Returns (size, outline px, source): source is "measured", "unmeasured" (cap height
    below the minimum caption size: a failed measurement) or "width_limited" (one line cannot fit at the minimum);
    size is None for the last two and gate.py fails on them."""
    w = row["box"][2]
    sub = cfg.get("size_from", {}).get(row["jp"], {"box": row["box"], "lines": 1})
    lt = dict(M.letters(sub.get("time", (row["start"] + row["end"]) / 2), *sub["box"], fill))
    lt["glyph_h"] /= sub["lines"]
    kana = sub.get("kana") or next((c for c in row["jp"] if "\u3040" <= c <= "\u30ff"), "あ")
    ratio = STY.ink(style, "H", 100)[1] / STY.ink(style, kana, 100)[1]
    cap = (lt["glyph_h"] - 2 * lt["outline"]) * ratio * 100 / STY.ink(style, "H", 100)[1]
    size = min(cap, cap * w / STY.width(style, en, cap))
    if cap < LO:
        print("source size UNMEASURED (gate fails):", row["jp"], round(cap, 1), lt)
        return None, lt["outline"], "unmeasured"
    if size < LO:
        print("source size WIDTH-LIMITED below minimum (gate fails):", row["jp"], "cap", round(cap, 1), "one-line", round(size, 1), lt)
        return None, lt["outline"], "width_limited"
    return size, lt["outline"], "measured"


def frame_rate():
    out = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v", "-show_entries", "stream=r_frame_rate", "-of", "csv=p=0", str(ep.video)],
                         capture_output=True, text=True, check=True).stdout.strip()
    num, den = out.split("/")
    return int(num) / int(den)


def entry_frames(sign, row, fill):
    """Per-frame signs for a caption's slide-in, on the video's real frame grid (pts = k / r_frame_rate).
    Frame k is read by seeking to (k - 0.5) / rate: ffmpeg and mpv both return the first frame whose pts >= the
    seek time, so seeking to a frame's middle would return the next frame. Its sign starts a quarter frame before
    its pts so centisecond ASS times still land on that frame. Forward from the caption start, the first frame whose lettering reads offset 0 from
    the settled position (template match) is the settle frame. Backward from there, each frame's offset is searched
    within 120 px left of the next frame's, until the match fails or the start is reached. Fewer than 3 such frames
    is not a slide-in."""
    rate = frame_rate()
    ref, k = (row["start"] + row["end"]) / 2, math.ceil(row["start"] * rate - 0.5)
    first_measurable = cfg.get("entry_first_frame", {}).get(row["jp"])
    if first_measurable and k < first_measurable["frame"]:
        print(f"entry {row['jp']}: starts at frame {first_measurable['frame']} ({first_measurable['frame'] / rate:.3f}s): {first_measurable['reason']}")
        k = first_measurable["frame"]
    k0, seen = k, []
    while k / rate < row["end"]:
        d, conf = M.shift_x(round((k - 0.5) / rate, 4), ref, *row["box"], fill)
        seen.append(d)
        if d == 0 and (conf >= 0.8 or any(v < 0 for v in seen[:-1])):
            break
        k += 1
    settle, run, prev = k, [], 0
    k -= 1
    while k >= k0:
        d, conf = M.shift_x(round((k - 0.5) / rate, 4), ref, *row["box"], fill, lo=prev - 120, hi=prev)
        if d >= 0 or conf < 0.1 or d == prev - 120:
            break
        run.append((k, d, conf))
        prev, k = d, k - 1
    run.reverse()
    run = run if len(run) >= 3 else []
    start = lambda f: round((f - 0.25) / rate, 4)
    sign["entry_offsets"] = [[start(f), d, conf] for f, d, conf in run]
    frames = []
    for i, (f, d, _) in enumerate(run):
        nxt = run[i + 1][0] if i + 1 < len(run) else settle
        ev = [{**e, "tags": re.sub(r"\\pos\((-?[\d.]+),", lambda m: f"\\pos({float(m.group(1)) + d:.0f},", e["tags"])} for e in sign["events"]]
        qa = {**sign["qa"], "pos": [sign["qa"]["pos"][0] + d, sign["qa"]["pos"][1]]}
        frames.append({**sign, "start": start(f), "end": start(nxt), "note": sign["note"] + f" entry {d:+d}", "events": ev,
                       "qa": qa, "entry_parent": start(settle), "covers": None})
    if run:
        sign["start"] = start(settle)
    return frames


def place_caption(style, en, box, size=None):
    x, y, w, h = box
    size = size or max(LO, min(HI, h * K))
    room = min(1920 - 48, cfg["max_width"])
    fit = min(room, max(w * 1.15, 360))
    one = STY.width(style, en, size)
    if one > fit:
        size = max(size * fit / one, LO)
        one = STY.width(style, en, size)
    if one > room:
        size = max(size * room / one, LO)
        one = STY.width(style, en, size)
    cx = min(max(x + w / 2, one / 2 + size * 0.15 + 24), 1920 - one / 2 - size * 0.15 - 24)
    if y - size * 1.2 < cfg["avoid_top"]:
        return size, (8, y + h + 2, cx)
    return size, (2, y - round(size * 0.06), cx)


def typeset(row):
    kind, en = row["kind"], row["en"].strip()
    covers, synced = None, 0
    if kind == "talk":
        cue = match_dialogue(row["start"], row["end"], row["jp"])
        if cue:
            if len(cue["target"]) <= READING_CPS * (row["end"] - row["start"]):
                en = cue["target"]
            covers, synced = cue["id"], 1
    style = cfg["styles"][kind]
    box, geometry_fill = caption_geometry(row)
    outline = None
    replace = kind in REPLACE
    events, start, end, measured = [], row["start"], row["end"], False
    if replace:
        style = cfg.get("replace_style", style)
        start, end, cover, box, size, lines, (an, py, cx), fit_width = place_boxed(row, style, en, box)
        events.append(cover)
    background = re.search(r"\\1c(&H[0-9A-F]{8}&)", cover["tags"])[1] if replace else None
    split = SPLITS.get(row["jp"].strip(), [])
    parts = [part for part, _ in split] if all(part in en for part, _ in split) else []
    mid = (start + end) / 2
    seek = max(0, (math.ceil(mid * ep.fps) - 0.5) / ep.fps)
    spec = {"box": box if kind.startswith("plate_") else row["box"], "time": seek,
            "parts": len(parts) or 1, "kind": kind, "background": background}
    measured_regions = cfg.get("ink_regions", {})
    regions = measured_regions.get(f'{row["jp"]}@{row["start"]:g}', measured_regions.get(row["jp"]))
    regions = row.get("ink_regions") or regions
    if regions:
        spec["regions"] = regions
    sample_at = seek if kind == "logo" else mid
    ink = measure_ink(M, sample_at, spec["box"], spec["parts"], kind, background, regions)
    if ink is None:
        raise ValueError(f"source ink unmeasured: {mid:.3f} {row['jp']}")
    fill = geometry_fill or ink["fill"][0]
    if not replace:
        size = None
        if kind in cfg.get("match_source", []):
            size, outline, measured = source_size(style, en, row, fill)
        size, (an, py, cx) = place_caption(style, en, box, size)
        anchor = cfg.get("caption_anchor", {}).get(row["jp"])
        if anchor and anchor.get("from", 0) <= start < anchor.get("to", float("inf")):
            cx, py, an = anchor["position"][:3]
            size = anchor.get("size", anchor.get("logo_word_size", size))
            half = STY.ink(style, en, size)[0] / 2 + size * 0.15 + 24
            cx = min(max(cx, half), 1920 - half)
        lines = [en]
    text = "\\N".join(lines)
    fill_text = text
    for part, colour in zip(parts, ink["fill"]):
        fill_text = fill_text.replace(part, f"{{\\1c{colour}}}{part}", 1)
    fade = cfg.get("fades", {}).get(row["jp"])
    head = f"\\an{an}\\pos({cx:.0f},{py:.0f})\\fs{size:.0f}" + (f"\\fad({fade[0]},{fade[1]})" if fade else "")
    rim = f"{style}_Rim"
    border = outline if outline is not None else ink.get("width", 0)
    shadow = f"\\shad{size * 0.03:.1f}\\4a&H00&\\4c{ink['shadow']}" if ink["shadow"] else "\\shad0"
    if ink["rim"] and rim in STY:
        events.append({"layer": 8, "style": rim, "tags": f"{head}\\bord{border + size * 0.05:.1f}\\3c{ink['rim']}{shadow}", "text": text})
        shadow = "\\shad0"
    edge = f"\\bord{border}\\3c{ink['outline']}" if ink["outline"] else "\\bord0"
    tags = f"{head}\\1c{ink['fill'][0]}{edge}{shadow}"
    events.append({"layer": 9, "style": style, "tags": tags, "text": fill_text})
    sign = {"start": start, "end": end, "note": f"telop {kind} {row['spk']}: {row['jp']}", "events": events, "covers": covers, "jp": row["jp"],
            "qa": {"box": box, "fill": fill, "replace": replace, "an": an, "pos": [round(cx), round(py)], "size": round(size, 1), "lines": len(lines),
                   "ink_source": spec,
                   **({k: anchor.get(k) for k in ("logo_word_size", "logo_word_box")} if not replace and anchor else {}),
                   "size_source": measured if kind in cfg.get("match_source", []) else "rule"}}
    if cfg.get("measured_layout"):
        if replace:
            sign["qa"]["layout_required"] = True
            x, y, w, h = box
            margin = cfg.get("replace_margin", 4)
            sign["qa"]["layout_target"] = [x + w - fit_width + margin, y + margin, x + fit_width - margin, y + h - margin]
        elif not anchor and kind != "logo":
            sign["qa"]["layout_required"] = True
            palette = [*ink["fill"], ink["outline"], ink["rim"]]
            measured_box = source_rect(M, sample_at, row["box"], palette, ink.get("width", 0), len(ink["fill"]), end - start)
            if measured_box:
                sign["qa"]["layout_target"] = measured_box
                if row["jp"] in cfg.get("optical_gap", ()):
                    sign["qa"]["optical_top"] = source_edge(M, sample_at, row["box"], palette, measured_box)
    return sign, synced


def link_split_captions(signs):
    linked = 0
    for c in CUES:
        if c.get("role") != "main":
            continue
        cj = norm_jp(c.get("source", ""))
        parts = [sg for sg in signs if sg.get("covers") is None and " talk " in sg["note"] and sg["start"] < c["end"] + 0.5 and sg["end"] > c["start"] - 0.5
                 and len(norm_jp(sg["jp"])) >= 3 and inside(norm_jp(sg["jp"]), cj) >= 0.6]
        if cj and parts and sum(len(norm_jp(sg["jp"])) for sg in parts) >= 0.4 * len(cj):
            for sg in parts:
                sg["covers"] = c["id"]
                sg["covers_part"] = True
                linked += 1
    return linked


def stacked_pairs(signs):
    pairs = []
    for i, a in enumerate(signs):
        for b in signs[i + 1:]:
            qa, qb = a["qa"], b["qa"]
            if qa["replace"] or qb["replace"]:
                continue
            if (a["end"] > b["start"] + 0.05 and b["end"] > a["start"] + 0.05 and abs(qa["pos"][0] - qb["pos"][0]) < (qa["box"][2] + qb["box"][2]) / 2
                    and abs(qa["pos"][1] - qb["pos"][1]) < 1.2 * (qa["size"] * qa["lines"] + qb["size"] * qb["lines"]) / 2):
                pairs.append((a, b))
    return pairs


def main():
    signs, synced = [], 0
    raster = Raster(ep.fonts, ep.cfg["styles"]) if cfg.get("measured_layout") else None
    pending = []
    for row in source_rows():
        if row["kind"] == "logo" and cfg.get("leave_logos") and row["jp"] not in cfg.get("logo_captions", []):
            continue
        if not row["en"].strip() or row["kind"] not in cfg["styles"] or any(a <= row["start"] < b for a, b in cfg.get("skip", [])):
            continue
        span = next((g for g in cfg.get("frame_spans", {}).get(row["jp"], []) if g["box"] == row["box"]), None)
        if span:
            row["start"], row["end"] = (frame_boundary(span[key], ep.fps) for key in ("first", "cut"))
        graphic = next((g for g in cfg.get("graphics", []) if g["match"] in row["jp"] and g["kind"] == row["kind"]), None)
        if graphic:
            sections = partial(panel_section, style=cfg["replace_style"], fit_box=fit_box, measure=M)
            victory = partial(gold, styles=STY, measure=M)
            frames = typeset_graphic(row, graphic, sections, victory, ep.fps)
            if raster and not graphic.get("preserve_layout"):
                margin = cfg.get("replace_margin", 4)
                for sign in frames:
                    if sign["qa"]["replace"]:
                        sign["qa"]["layout_required"] = True
                        x, y, w, h = sign["qa"]["box"]
                        place(raster, sign, [x + margin, y + margin, x + w - margin, y + h - margin], "box")
            signs.extend(frames)
            continue
        variants = [row]
        for variant in cfg.get("caption_variants", {}).get(row["jp"], ()):
            boundary = frame_boundary(variant["frame"], ep.fps)
            if row["start"] < boundary < row["end"]:
                variants = [{**row, "end": boundary}, {**row, **variant, "start": boundary}]
                break
        for variant in variants:
            sign, n = typeset(variant)
            pending.append((sign, variant))
            synced += n
    fitted = total = 0
    for sign, row in pending:
        qa = sign["qa"]
        if raster and qa.get("layout_required"):
            total += 1
        if raster and "layout_target" in qa:
            mode = "box" if qa["replace"] else "beside"
            blockers = []
            if mode == "beside":
                active = [other for other in [*(s for s, _ in pending), *signs] if other is not sign
                          and round(max(other["start"], sign["start"]) * 100) < round(min(other["end"], sign["end"]) * 100)]
                blockers = [box for other in active if (box := occupied(other, sign)) is not None]
                blockers.extend(other["qa"]["rendered_box"] for other in active
                                if "entry_parent" not in other and "rendered_box" in other["qa"])
            fitted += place(raster, sign, qa["layout_target"], mode, cfg["avoid_top"],
                            blockers if mode == "beside" else ())
            place_optical(raster, sign, blockers)
        if qa.get("layout_required") and not qa.get("layout"):
            print(f'Layout unresolved: {sign["start"]:.3f} {sign["note"]}')
        signs.append(sign)
        header = cfg.get("title_headers", {}).get(row["jp"])
        if header:
            signs.append(companion_title(row, STY, M, header, sign))
        slide = cfg.get("slide_tracks", {}).get(row["jp"])
        if slide:
            signs.extend(slide_track(sign, slide, ep.fps))
        elif row["kind"] in cfg.get("entry", []):
            frames = entry_frames(sign, row, sign["qa"]["fill"])
            signs.extend(frames)
            print("entry", sign["note"], [tuple(o) for o in sign["entry_offsets"]], "settled", sign["start"])
    if raster:
        raster.close()
        print(f"Rendered layout {fitted}/{total} measured targets")
    synced += link_split_captions(signs)
    pairs = stacked_pairs(signs)
    for a, b in pairs:
        print("stacked:", a["start"], a["note"][:40], "|", b["start"], b["note"][:40])
    ep.write("telop_signs.json", signs)
    M.save()
    fits = [(sg["qa"]["size"] / max(1, sg["qa"]["box"][3]), sg["note"]) for sg in signs if sg["qa"]["replace"] and sg["qa"]["lines"] == 1]
    small = [n for r, n in fits if r < 0.6]
    print("boxed one-line text: size/box height min", round(min((r for r, _ in fits), default=0), 2), "; under 0.6:", len(small), small[:5])
    print(len(signs), "caption signs;", synced, "carry their dialogue line;", len(pairs), "stacked pairs")


main()
