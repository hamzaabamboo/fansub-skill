"""Graphics merge gate: a typeset-graphics ASS may join the dialogue ASS only when it covers its inventory exactly.

Inventory: tab-separated with columns `id` and optional `status`. `status` is empty or `typeset` (at least one Dialogue event
whose Name field is the id) or `dropped:<reason>` (an approved drop with a stated reason; no event allowed to claim it).
Graphics ASS: PlayRes equal to the delivery size, `WrapStyle: 2` and `ScaledBorderAndShadow: yes` when present, the standard
events Format line, no [Fonts]/[Graphics] sections, style names distinct from the dialogue styles, every style's font family
present in the fonts directory, every event Name a typeset inventory id, every style defined, 0 <= start < end <= duration.
Call this gate explicitly for a separately generated graphics ASS before merging it with dialogue.
The base build.py/gate.py/render.py route does not read graphics.ass or graphics.inventory config keys.
usage: uv run --no-project --with fonttools python3 graphics_gate.py <graphics.ass> <inventory.tsv> <fonts_dir> <width>x<height> <duration_seconds> [dialogue.ass]
"""
import csv
import sys
from pathlib import Path

FORMAT = "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text"


def seconds(value):
    h, m, s = value.split(":")
    return int(h) * 3600 + int(m) * 60 + float(s)


def sections(text):
    out, current = {}, None
    for line in text.splitlines():
        if line.startswith("["):
            current = out.setdefault(line.strip(), [])
        elif current is not None and line.strip():
            current.append(line)
    return out


def families(fonts):
    from fontTools.ttLib import TTFont
    return {n.toUnicode() for path in Path(fonts).glob("*.[ot]tf") for n in TTFont(path)["name"].names if n.nameID in (1, 4)}


def check(ass, inventory, fonts, size, duration, dialogue_styles=()):
    parts = sections(Path(ass).read_text(encoding="utf-8-sig"))
    info = dict(x.split(": ", 1) for x in parts.get("[Script Info]", []) if ": " in x and not x.startswith(";"))
    width, height = size
    errors = [f"graphics ass {k} must be {v}, is {info.get(k)}" for k, v, required in
              (("PlayResX", str(width), True), ("PlayResY", str(height), True), ("WrapStyle", "2", False), ("ScaledBorderAndShadow", "yes", False))
              if (required or k in info) and info.get(k) != v]
    errors += [f"graphics ass section {s} is not merged" for s in ("[Fonts]", "[Graphics]") if s in parts]
    taken = {x.split(":", 1)[1].split(",")[0].strip() for x in dialogue_styles}
    known, fonts_present = set(), families(fonts)
    for line in (x for x in parts.get("[V4+ Styles]", []) if x.startswith("Style:")):
        name, font = (c.strip() for c in line.split(":", 1)[1].split(",")[:2])
        known.add(name)
        if name in taken:
            errors.append(f"graphics style {name} collides with a dialogue style")
        if font not in fonts_present:
            errors.append(f"graphics style {name} font '{font}' is not in {fonts}")
    if FORMAT not in parts.get("[Events]", []):
        errors.append(f"graphics events need the line '{FORMAT}'")
    events = [x for x in parts.get("[Events]", []) if x.startswith("Dialogue:")]
    with open(inventory, encoding="utf-8", newline="") as source:
        rows = list(csv.DictReader(source, delimiter="\t", quoting=csv.QUOTE_NONE))
    if not rows or "id" not in rows[0]:
        return events, errors + [f"{inventory} needs rows with column id"]
    status = {r["id"]: r.get("status") or "typeset" for r in rows}
    if len(status) != len(rows) or "" in status:
        errors.append(f"{inventory} ids must be unique and non-empty")
    named = set()
    for line in events:
        cells = line.split(":", 1)[1].split(",", 9)
        a, b, style, name = seconds(cells[1]), seconds(cells[2]), cells[3], cells[4]
        named.add(name)
        if status.get(name) != "typeset":
            errors.append(f"graphics event {a:.2f} Name '{name}' is not a typeset inventory id")
        if style not in known:
            errors.append(f"graphics event {name} uses undefined style {style}")
        if not 0 <= a < b <= duration + 0.05:
            errors.append(f"graphics event {name} has bad times {a:.2f}-{b:.2f}")
    for key, value in status.items():
        if value == "typeset" and key not in named:
            errors.append(f"inventory {key} is typeset but has no event")
        elif value != "typeset" and not (value.startswith("dropped:") and value[8:].strip()):
            errors.append(f"inventory {key} status must be typeset or dropped:<reason>, is '{value}'")
    return events, errors


def main():
    if len(sys.argv) not in (6, 7):
        sys.exit(__doc__)
    ass, inventory, fonts, size, duration = sys.argv[1:6]
    styles = []
    if len(sys.argv) == 7:
        styles = [x for x in Path(sys.argv[6]).read_text(encoding="utf-8-sig").splitlines() if x.startswith("Style:")]
    events, errors = check(ass, inventory, fonts, tuple(int(v) for v in size.split("x")), float(duration), styles)
    if errors:
        sys.exit("\n".join(errors) + f"\nGRAPHICS GATE FAILED: {len(errors)} errors")
    print(f"GRAPHICS GATE PASSED: {len(events)} events")


if __name__ == "__main__":
    main()
