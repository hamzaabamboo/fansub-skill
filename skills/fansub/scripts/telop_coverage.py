"""Match sampled OCR readings to rendered signs and the caption translation inventory.

OCR rows are matched on source position, time and text, including logged fuzzy matches
and reviewed OCR variants. Configured sign covers use the source frame sampled by the
OCR extraction. Remaining readings are reported with time and position, including the
explicitly approved drops. Reviewed non-text OCR noise is scoped by time, box and text.
usage: run.sh telop_coverage.py <episode_dir>
"""
import csv
import math
import re
import unicodedata
from difflib import SequenceMatcher

from fansub_lib import episode_from_argv

ep = episode_from_argv()
scan = ep.read("ocr.json")
frames = scan["frames"]
cfg = ep.cfg.get("telop", {})
jp = re.compile(r"[぀-ヿ一-鿿]")


def norm(s):
    return re.sub(r"\W", "", unicodedata.normalize("NFKC", s).casefold())


def overlap(a, b):
    ix = max(0, min(a[0] + a[2], b[0] + b[2]) - max(a[0], b[0]))
    iy = max(0, min(a[1] + a[3], b[1] + b[3]) - max(a[1], b[1]))
    return ix * iy > 0.2 * min(a[2] * a[3], b[2] * b[3])


def within_visible_box(box, region):
    x, y, w, h = box
    left, top, right, bottom = max(0, x), max(0, y), min(1920, x + w), min(1080, y + h)
    rx, ry, rw, rh = region
    return rx <= left < right <= rx + rw and ry <= top < bottom <= ry + rh


def contained(part, whole):
    match = SequenceMatcher(None, part, whole, autojunk=False)
    hits = sum(b.size for b in match.get_matching_blocks())
    return max(match.ratio(), hits / len(part)) if hits >= 2 else 0


rows, logos = [], []
with ep.path("telops_en.tsv").open(encoding="utf-8") as src:
    for r in csv.reader(src, delimiter="\t"):
        if len(r) < 10:
            continue
        entry = (float(r[0]), float(r[1]), list(map(int, r[2:6])), r[8], norm(r[8]))
        if cfg.get("leave_logos") and r[6] == "logo":
            logos.append(entry)
        elif r[9].strip():
            rows.append(entry)
noise = [(n["from"], n["to"], n["box"], re.compile(n["pattern"])) for n in cfg.get("coverage_noise", [])]
aliases = {k: re.compile(p) for k, p in cfg.get("coverage_aliases", {}).items()}
covers = []
for sign in ep.cfg.get("signs", []):
    for e in sign["events"]:
        m = re.search(r"\\pos\((-?\d+),(-?\d+)\)", e.get("tags", "")) if "shape" in e else None
        if m:
            covers.append((sign["start"], sign["end"], [int(m.group(1)), int(m.group(2)), e["shape"][0], e["shape"][1]]))
missing, pairs = {}, {}
drop_boxes = {}
for drop in cfg.get("dropped", []):
    for t, *box in drop["sample_boxes"]:
        drop_boxes.setdefault(t, []).append(box)
translated, logos_seen = 0, 0
for f in frames:
    t = f["t"]
    sampled = (math.ceil((t + scan.get("step", 1) / 2) * ep.fps) - 1) / ep.fps
    live = [r for r in rows if r[0] - 1 <= t <= r[1] + 1]
    live_logos = [r for r in logos if r[0] - 1 <= t <= r[1] + 1]
    for line in f["lines"]:
        text, box = line["text"], line["box"]
        if len(jp.findall(text)) < 2:
            continue
        if any(a <= t <= b and overlap(box, bbox) and pattern.fullmatch(text) for a, b, bbox, pattern in noise):
            continue
        raw = norm(text)
        if any(overlap(box, bbox) and (raw == key or (label in aliases and aliases[label].fullmatch(text))
                                       or contained(raw, key) >= 0.5) for _, _, bbox, label, key in live_logos):
            logos_seen += 1
            continue
        candidates = [(1.0 if raw == key or (label in aliases and aliases[label].fullmatch(text)) else contained(raw, key), label)
                      for _, _, bbox, label, key in live if overlap(box, bbox)]
        score, label = max(candidates, default=(0, ""))
        if score >= 0.5:
            translated += 1
            if raw != norm(label):
                pair = pairs.setdefault((text, label), [t, 0, score, box])
                pair[1] += 1
            continue
        if any(a <= sampled <= b and overlap(box, bbox) for a, b, bbox in covers):
            translated += 1
            continue
        dropped = any(within_visible_box(box, region) for region in drop_boxes.get(t, []))
        key = (raw, dropped)
        m = missing.setdefault(key, {"text": text, "first": t, "seconds": 0, "box": box, "dropped": dropped})
        m["seconds"] += 1
out = sorted((m for m in missing.values() if m["seconds"] >= 2 or len(norm(m["text"])) >= 4), key=lambda m: m["first"])
ep.write("telop_coverage.json", {"translated": translated, "logos": logos_seen, "items": out})
for (ocr, label), (t, n, score, box) in sorted(pairs.items(), key=lambda p: p[1][0]):
    print(f"fuzzy {t:7.1f}s x{n:<3} {score:.2f} {box} OCR {ocr} = {label}")
print(len(pairs), "distinct OCR readings matched fuzzily to a translated row")
print(logos_seen, "OCR observations of original logos")
print(len(out), "untranslated on-screen texts")
for m in out:
    if m["dropped"]:
        continue
    print(f'{m["first"]:7.1f}s x{m["seconds"]:<3} {m["box"]} {m["text"]}')
