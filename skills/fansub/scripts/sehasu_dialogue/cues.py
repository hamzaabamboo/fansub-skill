"""Cue timing, header zones, wrapping and ASS/SRT text for reviewed row sheets.

Timing (see references/sehasu.md section 8): on = first word; off = max(end + 0.6, start + 1.2,
min(start + chars / 20 + 0.02, end + 1.5)) bounded by the next cue of the same mode; a main line holds to the next through gaps
<= 1.2 s, <= 3 s when a reply occurred and the same voices continue; floor 0.8 s; <= 84 chars; <= 20 cps; a reply (mode o) never shares
a voice with the line it interrupts. Layout comes from episode.json `layout` (see examples/sehasu/episode.sehasu.example.json).
Styles per voice: `<Name>` (fill, edge outline) and `<Name>_Rim` (deep outline, shadow) drawn as layers 1 and 0.
"""
import math

import _bootstrap
from fansub_lib import Styles
from review_rows import EDGE

MAX_CHARS, MAX_CPS = 84, 20
FLOOR, MIN_SHOW, GAP_HOLD, REPLY_HOLD = 0.8, 1.2, 1.2, 3
WEAK_ENDS = {"a", "an", "the", "and", "or", "to", "of", "with", "your", "my"}


def overlapping(r, others):
    return [o for o in others if o["on"] < r["off"] and r["on"] < o["off"]]


def time_cues(rows, duration):
    errors, cues = [], [r for r in rows if r["spk"] != "-"]
    replies = [r for r in cues if r["mode"] == "o"]
    for mode in "mo":
        track = [r for r in cues if r["mode"] == mode]
        for r, after in zip(track, track[1:] + [None]):
            length = len(" ".join(r["en"].split(" / ")))
            if after and after["start"] < r["end"] - EDGE:
                errors.append(f"{after['id']} overlaps {r['id']} in mode {mode}")
            wanted = max(r["end"] + 0.6, r["start"] + MIN_SHOW, min(r["start"] + length / MAX_CPS + 0.02, r["end"] + 1.5))
            r["on"] = math.ceil(r["start"] * 100 - 1e-6)
            limit = math.ceil(after["start"] * 100 - 1e-6) if after else int(duration * 100)
            r["off"] = min(int(wanted * 100), limit)
            if mode == "m" and after:
                gap = after["start"] - r["end"]
                answered = after["voices"] == r["voices"] and any(r["start"] <= o["start"] < after["start"] for o in replies)
                if gap <= GAP_HOLD or answered and gap <= REPLY_HOLD:
                    r["off"] = limit
            r["cps"] = length * 100 / max(1, r["off"] - r["on"])
            if r["cps"] > MAX_CPS or length > MAX_CHARS:
                errors.append(f"{r['id']} {length} chars, {r['cps']:.1f} cps, {(r['off'] - r['on']) / 100:.2f}s: {r['en']}")
            if r["off"] - r["on"] < FLOOR * 100:
                errors.append(f"{r['id']} shows {(r['off'] - r['on']) / 100:.2f}s, floor {FLOOR}s: merge it or move it to mode o")
    mains = [r for r in cues if r["mode"] == "m"]
    for r in replies:
        under = [m for m in mains if m["start"] < r["end"] and r["start"] < m["end"]]
        if any(m["voices"] & r["voices"] for m in under):
            errors.append(f"{r['id']} backchannel has the same speaker as the line it interrupts")
    return cues, errors


def place(ep, cues):
    look = ep.cfg["layout"]
    base = look["margin_v"] if look["align"] == 8 else ep.cfg["size"][1] - look["margin_v"]
    mains = [r for r in cues if r["mode"] == "m"]
    for r in sorted(cues, key=lambda r: r["mode"]):
        zones = [z for z in look.get("zones", []) if r["on"] < z["to"] * 100 and z["from"] * 100 < r["off"]]
        if r["mode"] == "o":
            zones += [m["zone"] for m in overlapping(r, mains) if m["zone"]]
        r["zone"] = zones[0] if zones else None
        spot = r["zone"] or {"y": base, "overlap_y": look["overlap_y"]}
        r["y"] = spot["y" if r["mode"] == "m" else "overlap_y"]


def wrap(styles, name, text, max_width):
    size = styles.size(name)
    if styles.width(name, text) <= max_width:
        return [text]
    words = text.split()
    options = [(" ".join(words[:i]), " ".join(words[i:])) for i in range(1, len(words))]
    options = [o for o in options if max(styles.width(name, x) for x in o) <= max_width]
    if not options:
        return None

    def score(option):
        a, b = option
        return (abs(styles.width(name, a) - styles.width(name, b)) + (0 if a[-1] in ".,?!:…" else 3 * size)
                + (2.6 * size if a.split()[-1].lower() in WEAK_ENDS else 0))
    return list(min(options, key=score))


def style_lines(ep):
    look = ep.cfg["layout"]
    out = []
    for name, c in {**ep.cfg["speakers"], "Both": ep.cfg["both"]}.items():
        for suffix, outline, width, shadow in (("", c["edge"], look["outline"], 0), ("_Rim", c["deep"], look["rim"], look["shadow"])):
            out.append(f"Style: {name}{suffix},{look['font']},{look['size']},{c['fill']},{c['fill']},{outline},&H80101010&,"
                       f"0,0,0,0,100,100,{look['spacing']},0,1,{width},{shadow},{look['align']},0,0,0,1")
    return out


def stamp(cs):
    h, cs = divmod(cs, 360000)
    m, cs = divmod(cs, 6000)
    s, cs = divmod(cs, 100)
    return f"{h}:{m:02}:{s:02}.{cs:02}"


def events(ep, cues):
    look, lines = ep.cfg["layout"], style_lines(ep)
    styles = Styles(ep, lines)
    ass, srt, errors = [], [], []
    for number, r in enumerate(cues, 1):
        shared = len(r["styles"]) > 1
        text = []
        for name, line in zip(r["styles"], r["lines"]):
            width = look.get("width_overrides", {}).get(r["id"], look["max_width"])
            wrapped = wrap(styles, name, line, width)
            if wrapped is None or shared and len(wrapped) > 1:
                errors.append(f"{r['id']} does not fit {'one line per voice' if shared else 'two lines'}: {line}")
                wrapped = [line]
            text.append(r"\N".join(wrapped))
        r["rows"] = sum(t.count(r"\N") + 1 for t in text)
        for layer, suffix in ((0, "_Rim"), (1, "")):
            if r["id"] in look.get("yield_to", {}):
                continue
            body = text[0] if not shared else text[0] + rf"\N{{\r{r['styles'][1]}{suffix}}}" + text[1]
            ass.append(f"Dialogue: {layer},{stamp(r['on'])},{stamp(r['off'])},{r['styles'][0]}{suffix},{r['id']},0,0,0,,"
                       rf"{{\an{look['align']}\pos({look['x']},{r['y']})}}" + body)
        copy = "\n".join(f"- {x}" for x in r["lines"]) if shared else text[0].replace(r"\N", "\n")
        timing = " --> ".join(f"0{stamp(t).replace('.', ',')}0" for t in (r["on"], r["off"]))
        srt.append(f"{number}\n{timing}\n{copy}\n")
    mains = [r for r in cues if r["mode"] == "m"]
    for r in (r for r in cues if r["mode"] == "o" and look["align"] == 8):
        errors += [f"{r['id']} covers main line {m['id']}" for m in overlapping(r, mains)
                   if m["y"] + m["rows"] * look["size"] > r["y"]]
    return lines, ass, "\n".join(srt), errors
