"""states.json + states_map.json + catalog.json -> telops_en.tsv, signs.json (episode.json `signs` format), telops.ass.

Times are the scan's frame boundaries; a source crossfade or fade becomes the same \\fad on the English.
signs.json positions are 1920x1080 composed-canvas coordinates, TSV boxes are source coordinates.
usage: python3 portrait_signs.py <episode_dir> <font.ttf>
"""
import json
import sys
from pathlib import Path

from fontTools.ttLib import TTFont

ep = Path(sys.argv[1]).resolve()
font = TTFont(sys.argv[2])
cmap, hmtx = font.getBestCmap(), font["hmtx"]
EM = font["hhea"].ascent - font["hhea"].descent
SHAPE_CHUNK = 10

layout = json.loads((ep / "build/layout/layout.json").read_text(encoding="utf-8"))
catalog = json.loads((ep / "build/telops/catalog.json").read_text(encoding="utf-8"))
scan = json.loads((ep / "build/telops/states.json").read_text(encoding="utf-8"))
mapping = json.loads((ep / "build/telops/states_map.json").read_text(encoding="utf-8"))
episode, guest_from = mapping["episode"], mapping.get("guest_first_visible")
styles = {f[0]: f for f in (s.split(": ", 1)[1].split(",") for s in layout["styles"])}
total = scan["frames"] / scan["fps"]


def width(style, text):
    size, spacing = float(styles[style][2]), float(styles[style][13])
    return sum(hmtx[cmap[ord(c)]][0] for c in text) / EM * size + spacing * len(text)


def bgr(colour):
    return f"&H{colour[5:7]}{colour[3:5]}{colour[1:3]}&".upper()


def fit(style, text, limit):
    w = width(style, text)
    return f"\\fs{float(styles[style][2]) * limit / w:.1f}" if w > limit else ""


stable = [s for s in scan["states"] if "image" in s]
unmapped = [s["image"] for s in stable if s["image"] not in mapping["states"]]
if unmapped:
    sys.exit(f"unmapped states: {unmapped}")
spans = []
for i, s in enumerate(stable):
    entry = mapping["states"][s["image"]]
    entry = {"key": entry} if isinstance(entry, str) else entry
    a = stable[i - 1]["end"] if i else 0.0
    b, out_end = (stable[i + 1]["start"], s["end"]) if i + 1 < len(stable) else (total, total)
    spans.append({"from": a, "to": b, "fi": round((s["start"] - a) * 1000) if i else 0, "fo": round((b - out_end) * 1000),
                  "state": catalog["states"][entry["key"]], **entry})


def merged(items):
    out = []
    for key, sp in items:
        if out and out[-1]["key"] == key and sp["from"] <= out[-1]["to"] + 0.001:
            out[-1].update(to=sp["to"], fo=sp["fo"])
        else:
            out.append({"key": key, "from": sp["from"], "to": sp["to"], "fi": sp["fi"], "fo": sp["fo"]})
    return out


rows, signs = [], []


def row(m, t):
    jp, en = (t[k].format(episode=episode) for k in ("jp", "en"))
    rows.append([f"{m['from']:.3f}", f"{m['to']:.3f}", *map(str, t["box"]), t["kind"], t.get("speaker", "-"), jp, en, str(m["fi"]), str(m["fo"])])


def sign(m, note, events):
    signs.append({"start": round(m["from"], 3), "end": round(m["to"], 3), "note": note, "events": events})


def text(m, place, body, layer=9):
    p = layout["telop"][place]
    tags = f"\\an{p['an']}\\pos({p['pos'][0]},{p['pos'][1]}){fit(p['style'], body, p['max_width'])}\\fad({m['fi']},{m['fo']})"
    return {"layer": layer, "style": p["style"], "tags": tags, "text": body}


panel = [s for s in spans if s["state"]["telops"] and not s["state"].get("outro")]
for item in catalog["static"]:
    for m in merged((item["id"], s) for s in panel if not (item.get("guest") and s.get("no_guest"))):
        row(m, item)
        if item.get("guest"):
            if guest_from is None or m["to"] <= guest_from:
                continue
            if m["from"] < guest_from:
                m = {**m, "from": guest_from, "fi": 0}
        if item["place"] in ("copyright", "episode"):
            sign(m, item["id"], [text(m, item["place"], item["en"].format(episode=episode))])
        elif item["kind"] == "name":
            place, colour = layout["telop"][item["place"]], layout["heads"][item["colour"]]["colour"]
            longest = max(item["lines"].split("\\N"), key=lambda line: width(place["style"], line))
            tags = f"\\an{place['an']}\\pos({place['pos'][0]},{place['pos'][1]}){fit(place['style'], longest, place['max_width'])}\\3c{bgr(colour)}\\fad({m['fi']},{m['fo']})"
            sign(m, item["id"], [{"layer": 9, "style": place["style"], "tags": tags, "text": item["lines"]}])

for key in dict.fromkeys(s["key"] for s in spans):
    for m in merged((key, s) for s in spans if s["key"] == key):
        state = catalog["states"][key]
        for t in state["telops"]:
            row(m, t)
            sign(m, key, [text(m, t["place"], t["en"])])

header = catalog["header"]
for m in merged(("header", s) for s in spans if "segment" in s["state"]):
    row(m, header)
    sign(m, "header", [text(m, "header", header["en"])])
for m in merged((s["state"]["kind_jp"], s) for s in spans if "kind_jp" in s["state"]):
    en = next(s["state"]["segment"] for s in spans if s["from"] == m["from"])
    row(m, {"box": [108, 888, 142, 32], "kind": "kind", "jp": m["key"], "en": en})
    sign(m, "kind", [text(m, "kind", en)])

corner = layout["corner"]
line1 = catalog["static"][0]["en"]
subs = merged((f"Episode {episode}" + (f"  ·  Now: {s['state']['segment']}" if "segment" in s["state"] else ""), s) for s in panel)
wide = min(corner["max_width"], round(max([width("Corner", line1)] + [width("CornerSub", m["key"]) for m in subs])) + 2 * corner["pad"])
tx, inner = corner["x"] + corner["pad"], wide - 2 * corner["pad"]
for m in merged(("corner", s) for s in panel):
    cuts = [m["from"] + SHAPE_CHUNK * k for k in range(int((m["to"] - m["from"]) // SHAPE_CHUNK) + 1)] + [m["to"]]
    for a, b in zip(cuts, cuts[1:]):
        fad = f"\\fad({m['fi'] if a == m['from'] else 0},{m['fo'] if b == m['to'] else 0})"
        sign({"from": a, "to": b}, "corner title", [
            {"layer": 8, "style": "Shape", "tags": f"\\an7\\pos({corner['x']},{corner['y']})\\1c&H13151C&\\1a&H26&{fad}\\p1", "shape": [wide, corner["h"], 14]},
            {"layer": 9, "style": "Corner", "tags": f"\\an4\\pos({tx},{corner['line1_y']}){fit('Corner', line1, inner)}{fad}", "text": line1},
        ])
for m in subs:
    sign(m, "corner segment", [{"layer": 9, "style": "CornerSub", "tags": f"\\an4\\pos({tx},{corner['line2_y']}){fit('CornerSub', m['key'], inner)}\\fad({m['fi']},{m['fo']})", "text": m["key"]}])

rows.sort(key=lambda r: (float(r[0]), int(r[3]), int(r[2])))
(ep / "build/telops/telops_en.tsv").write_text("".join("\t".join(r) + "\n" for r in rows), encoding="utf-8")
(ep / "build/telops/signs.json").write_text(json.dumps(signs, ensure_ascii=False, indent=1), encoding="utf-8")


def clock(t):
    cs = round(t * 100)
    return f"{cs // 360000}:{cs // 6000 % 60:02d}:{cs // 100 % 60:02d}.{cs % 100:02d}"


events = []
for s in signs:
    for e in s["events"]:
        if "shape" in e:
            w, h, r = e["shape"]
            body = f"m {r} 0 l {w - r} 0 b {w} 0 {w} 0 {w} {r} l {w} {h - r} b {w} {h} {w} {h} {w - r} {h} l {r} {h} b 0 {h} 0 {h} 0 {h - r} l 0 {r} b 0 0 0 0 {r} 0{{\\p0}}"
        else:
            body = e["text"]
        events.append(f"Dialogue: {e['layer']},{clock(s['start'])},{clock(s['end'])},{e['style']},Sign,0,0,0,,{{{e['tags']}}}{body}")
head = ("[Script Info]\nScriptType: v4.00+\nPlayResX: 1920\nPlayResY: 1080\nScaledBorderAndShadow: yes\nWrapStyle: 2\nYCbCr Matrix: TV.709\n\n"
        "[V4+ Styles]\nFormat: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding\n"
        + "\n".join(layout["styles"]) + "\n\n[Events]\nFormat: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n")
(ep / "build/telops/telops.ass").write_text(head + "\n".join(events) + "\n", encoding="utf-8")
shrunk = [(e["text"], e["tags"].split("\\fs")[1].split("\\")[0]) for s in signs for e in s["events"] if "\\fs" in e["tags"]]
if guest_from is None:
    print("guest_first_visible is unset: guest name label omitted")
print(f"states {len(spans)} rows {len(rows)} signs {len(signs)} shrunk {sorted(set(shrunk))}")
