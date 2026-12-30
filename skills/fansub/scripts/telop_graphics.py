"""ASS events for captions, panels, titles and gradient lettering that keep the look and motion of the source. Library of telop_signs.py."""
import re

from fansub_lib import ass_colour
from telop_ink import measure_ink


def sign(row, start, end, events, box, size, pos, ink, replace):
    return {"start": start, "end": end, "jp": row["jp"], "covers": None,
            "note": f"telop {row['kind']} {row['spk']}: {row['jp']}", "events": events,
            "qa": {"box": box, "fill": ink, "replace": replace, "an": 5, "pos": pos, "size": size,
                   "lines": 1, "size_source": "rule"}}


def event(layer, style, head, text, fill, effects=""):
    return {"layer": layer, "style": style, "text": text, "tags": f"{head}\\1c{fill}{effects}\\shad0"}


def panel_section(row, style, fit_box, measure, section, dx, start, end):
    box, rgb, text = section["box"], section["background"], section["text"]
    x, y, w, h = box
    size, offset = fit_box(style, text, w, h)
    cx, cy = round(x + w / 2), round(y + h / 2 - offset)
    bg = ass_colour(rgb)
    regions = section.get("ink")
    ref = {"box": box, "time": section["time"], "parts": len(regions["fill"]) if regions else 1, "kind": "narration",
           "background": bg, "regions": regions}
    ink = measure_ink(measure, ref["time"], box, ref["parts"], ref["kind"], bg, regions)
    fill = ink["fill"][0]
    if ref["parts"] > 1:
        text = text.replace(section["accent"], f"{{\\1c{ink['fill'][1]}}}{section['accent']}", 1)
        text = f"{{\\1c{fill}}}{text}"
    cover = {"layer": 7, "style": "Shape", "tags": f"\\an7\\pos({x + dx},{y})\\1c{bg}\\bord0\\shad0\\p1",
             "shape": [w, h, 0]}
    label = event(9, style, f"\\an5\\pos({cx + dx},{cy})\\fs{size}", text, fill, "\\bord0")
    out = sign(row, start, end, [cover, label], [x + dx, y, w, h], size, [cx + dx, cy], fill, True)
    out["qa"]["ink_source"] = ref
    return out


def gold(row, styles, measure, spec, dimensions, start, end):
    style, text = "Telop", row["en"]
    ref = {"box": row["box"], "time": spec["time"], "parts": 18, "kind": "label",
           "background": None, "regions": {"gold": True}}
    ink = measure_ink(measure, ref["time"], ref["box"], ref["parts"], ref["kind"], None, ref["regions"])
    width, height = dimensions
    ink_w, ink_h, _ = styles.ink(style, text, 100)
    size = round(100 * min(height / ink_h, width / ink_w))
    _, ink_h, offset = styles.ink(style, text, size)
    cx, cy = spec["center"]
    top = round(cy - ink_h / 2)
    head = f"\\an5\\pos({cx},{round(cy - offset)})\\fs{size}"
    fraction = height / spec["hold"][1]
    outline = max(1, round(ink["width"] * fraction, 1))
    glow = max(1, round(ink["glow"] * fraction, 1))
    blur = max(0, round(4 * (1 - fraction / 0.86), 1))
    motion = f"\\blur{blur}" if blur else ""
    events = [
        event(7, "Telop_Rim", head, text, ink["rim"], f"\\bord{outline + glow}\\3c{ink['rim']}\\blur{glow}"),
        event(8, "Telop_Rim", head, text, ink["outline"], f"\\bord{outline}\\3c{ink['outline']}{motion}"),
    ]
    bands = ink["fill"]
    for i, fill in enumerate(bands):
        low = 0 if i == 0 else round(top + ink_h * i / len(bands))
        high = 1080 if i == len(bands) - 1 else round(top + ink_h * (i + 1) / len(bands))
        if low < high:
            events.append(event(9, style, head, text, fill, f"\\bord0{motion}\\clip(0,{low},1920,{high})"))
    out = sign(row, start, end, events, ref["box"], size, [cx, cy], bands[len(bands) // 2], False)
    out["qa"].update({"ink_source": ref, "gradient": True, "an": 2, "pos": [cx, round(cy + ink_h / 2)]})
    return out



def companion_title(row, styles, measure, spec, main):
    style, text = "Telop", spec["text"]
    box, time, regions = spec["box"], spec["time"], spec["ink"]
    ref = {"box": box, "time": time, "parts": 1, "kind": "card", "background": None, "regions": regions}
    ink = measure_ink(measure, time, box, 1, "card", None, regions)
    cx, cy = spec["position"]
    ink_w, ink_h, _ = styles.ink(style, text, 100)
    size = round(100 * min(spec["ink_height"] / ink_h, spec["max_width"] / ink_w))
    head = f"\\an2\\pos({cx},{cy})\\fs{size}"
    fill, edge = ink["fill"][0], ink["outline"]
    events = [
        event(8, "Telop_Rim", head, text, fill, f"\\bord{ink['width'] + 3}\\3c{ink['rim']}"),
        event(9, style, head, text, fill, f"\\bord{ink['width']}\\3c{edge}"),
    ]
    width = round(styles.ink(style, text, size)[0]) + 2 * (ink["width"] + 3)
    out = sign(row, main["start"], main["end"], events, [cx - width // 2, cy - size, width, size],
               size, [cx, cy], fill, False)
    out["note"] += " header"
    out["qa"].update({"ink_source": ref, "an": 2})
    return out


def frame_boundary(frame, rate):
    return round((frame - 0.25) / rate, 4)


def typeset_graphic(row, spec, panel, victory, rate):
    first = spec["first"]
    offsets = spec["entry"]
    settle = first + len(offsets)
    spans = [(frame_boundary(first + i, rate), frame_boundary(first + i + 1, rate), state)
             for i, state in enumerate(offsets)]
    settled_at = frame_boundary(settle, rate)
    spans.append((settled_at, frame_boundary(spec["cut"], rate), spec["hold"]))
    signs = []
    for start, end, state in spans:
        if "sections" in spec:
            frame = [panel(row, section=section, dx=state, start=start, end=end) for section in spec["sections"]]
        else:
            frame = [victory(row, spec=spec, dimensions=state, start=start, end=end)]
        for s in frame:
            if start < settled_at:
                s["entry_parent"] = settled_at
        signs.extend(frame)
    return signs

def slide_track(sign, spec, rate):
    settle = spec["first"] + len(spec["offsets"])
    sign["start"] = frame_boundary(settle, rate)
    sign["end"] = frame_boundary(spec["cut"], rate)
    sign["motion_track"] = spec
    frames = []
    for i, (dx, blur) in enumerate(spec["offsets"]):
        k = spec["first"] + i
        events = []
        for e in sign["events"]:
            tags = re.sub(r"\\pos\((-?[\d.]+),", lambda m: f"\\pos({float(m[1]) + dx:.0f},", e["tags"])
            events.append({**e, "tags": tags + (f"\\blur{blur}" if blur else "")})
        qa = {**sign["qa"], "pos": [sign["qa"]["pos"][0] + dx, sign["qa"]["pos"][1]]}
        frames.append({**sign, "start": frame_boundary(k, rate), "end": frame_boundary(k + 1, rate),
                       "entry_parent": sign["start"], "events": events, "qa": qa, "covers": None})
    return frames
