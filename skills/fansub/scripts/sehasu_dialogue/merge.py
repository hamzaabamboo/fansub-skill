"""Graphics merge gate and ASS assembly, plus the yield gate.

episode.json `graphics`: {"ass": path, "inventory": path} relative to the episode directory (the files typeset.py writes:
build/graphics/graphics.ass and build/graphics/graphics_inventory.tsv). `merge` runs graphics_gate.check on them against the
dialogue styles and returns (graphic style lines, graphic Dialogue lines, errors); a dialogue-only build is an error.
`yield_errors` checks episode.json `layout.yield_to` {cue id: graphic id}: the cue exists, the graphic id has events, and those events
span the cue's whole on-screen time. That a graphic means the same thing as the cue is a human decision (see sehasu.md section 2).
"""
import _bootstrap
from graphics_gate import FORMAT, check, sections, seconds


def merge(ep, dialogue_styles, duration):
    cfg = ep.cfg.get("graphics")
    if not cfg:
        return [], [], ["episode.json has no `graphics`; a dialogue-only build is not allowed"]
    path, inventory = (ep.root / cfg[k] for k in ("ass", "inventory"))
    missing = [f"graphics input missing: {p}" for p in (path, inventory) if not p.is_file()]
    if missing:
        return [], [], missing
    if path.resolve() in (ep.ass, ep.root / f"{ep.stem}.srt"):
        return [], [], ["graphics ass must not be the build output"]
    events, errors = check(path, inventory, ep.fonts, tuple(ep.cfg["size"]), duration, dialogue_styles)
    parts = sections(path.read_text(encoding="utf-8-sig"))
    return [x for x in parts.get("[V4+ Styles]", []) if x.startswith("Style:")], events, errors


def graphic_intervals(events):
    spans = {}
    for line in events:
        fields = line.split(":", 1)[1].split(",", 9)
        start, end = seconds(fields[1]), seconds(fields[2])
        spans.setdefault(fields[4], []).append((start, end))
    merged = {}
    for key, intervals in spans.items():
        merged[key] = []
        for start, end in sorted(intervals):
            if merged[key] and start <= merged[key][-1][1]:
                merged[key][-1] = (merged[key][-1][0], max(end, merged[key][-1][1]))
            else:
                merged[key].append((start, end))
    return merged


def graphic_spans(events):
    return {key: (spans[0][0], spans[-1][1]) for key, spans in graphic_intervals(events).items()}


def yield_errors(ep, cues, events):
    spans, by_id, errors = graphic_intervals(events), {r["id"]: r for r in cues}, []
    for cue_id, target in ep.cfg["layout"].get("yield_to", {}).items():
        row = by_id.get(cue_id)
        if row is None:
            errors.append(f"yield_to names unknown cue {cue_id}")
        elif target not in spans:
            errors.append(f"{cue_id} yields to {target}, which has no graphics event")
        elif not any(start <= row["on"] / 100 and end >= row["off"] / 100 for start, end in spans[target]):
            errors.append(f"{cue_id} yield target {target} does not cover full cue")
    return errors


def script(size, styles, lines):
    return "\n".join(["[Script Info]", "ScriptType: v4.00+", f"PlayResX: {size[0]}", f"PlayResY: {size[1]}", "ScaledBorderAndShadow: yes",
                      "WrapStyle: 2", "", "[V4+ Styles]",
                      "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, "
                      "Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding",
                      *styles, "", "[Events]", FORMAT, *lines, ""])
