"""telops_tracked.json -> graphics.ass (every typeset instance, Name = id), graphics_layout.json and graphics_inventory.tsv.

Two forms per kind (graphics.config.json `kinds[kind].form`):
  caption  English on a fixed baseline above the measured lettering: a layered stack (drop shadow, stroke, fill; `stacks`), sized from
           the lettering's height and squeezed to fit; per-frame `\\pos`/`\\fscx`/`\\fscy` from the tracked motion, `\\alpha` per faded
           frame, `\\clip` per wipe window, `\\blur` from horizontal speed when `motion_blur` is set. Layers 20+.
  boxed    an opaque `\\p1` cover (layer 10, style GfxShape, in the panel's own modal colour) over the source lettering and the
           English fitted inside it (layer 11): size from the cover height and line count capped by `cap`, squeezed to 94 % of the cover
           width; rigid kinds ignore scale during motion; faded frames scale cover opacity as min(1, alpha / fade_floor).
graphics_inventory.tsv is the file graphics_gate.py and episode.json `graphics.inventory` read: id kind status jp en, where status is
`typeset` when the id has events or `dropped:<reason>` when config `drops` names it. An inventory id with neither is left `typeset`
without events so the graphics gate fails it; this command also exits 1 for it.
usage: uv run --no-project --with numpy --with scipy --with fonttools python3 sehasu_graphics/typeset.py <episode_dir>
"""
import re
import sys

import _bootstrap
from config import Graphics
from covers import cover, notch
from metrics import modal, width, wrap

HEAD = ["[Script Info]", "ScriptType: v4.00+", "PlayResX: {w}", "PlayResY: {h}", "ScaledBorderAndShadow: yes", "WrapStyle: 2",
        "YCbCr Matrix: TV.709", "", "[V4+ Styles]",
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, "
        "Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding"]
STYLE = "Style: {},{},60,&H00FFFFFF&,&H00FFFFFF&,&H00FFFFFF&,&H00000000&,{},0,0,0,100,100,0,0,1,0,0,{},0,0,0,1"
EVENTS = ["", "[Events]", "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text"]
STILL = (0, 0, 1.0, 1.0)


def bgr(colour):
    return "&H00%02X%02X%02X&" % tuple(int(v) for v in colour[::-1])


def segments(first, last, motion):
    run = None
    for n in range(first, last + 1):
        state = tuple(motion[str(n)][1:5]) if str(n) in motion else STILL
        if run and run[2] == state:
            run[1] = n
        else:
            if run:
                yield run
            run = [n, n, state]
    if run:
        yield run


def placed(box, state, x, y):
    dx, dy, sx, sy = state
    cx, cy = box[0] + (box[2] - 1) / 2, box[1] + (box[3] - 1) / 2
    return round(cx + (x - cx) * sx + dx), round(cy + (y - cy) * sy + dy)


def alpha_tag(value):
    return f"\\alpha&H{round(255 * (1 - value)):02X}&"


def faded(row, a, b):
    alpha = row.get("alpha", {})
    for n in range(a, b + 1):
        if str(n) in alpha:
            yield n, n, alpha_tag(alpha[str(n)])
        else:
            break
    rest = a
    while str(rest) in alpha and rest <= b:
        rest += 1
    tail = b
    while str(tail) in alpha and tail >= rest:
        tail -= 1
    if rest <= tail:
        yield rest, tail, ""
    for n in range(max(tail + 1, rest), b + 1):
        yield n, n, alpha_tag(alpha[str(n)])


def windows(row, a, b):
    reveal = row.get("reveal", {})
    shown = sorted(map(int, reveal))
    for n in shown:
        if a <= n <= b:
            x0, x1 = reveal[str(n)]
            yield n, n, f"\\clip({x0},0,{x1},1080)"
    start = max(a, shown[-1] + 1) if shown else a
    if start <= b:
        yield start, b, ""


def pieces(row):
    for a, b, state in segments(row["first_frame"], row["last_frame"], row["motion"]):
        for c, d, clip in windows(row, a, b):
            for e, f, fade in faded(row, c, d):
                yield e, f, state, clip + fade


def outline(rect, notch_at, is_flag, is_tag):
    x0, y0, x1, y1 = rect
    if is_flag:
        return [("m", (x0 - 13, y0)), ("l", (x1, y0), (x1, y1), (x0 - 3, y1), (x0 - 8, y1 - 9), (x0 - 13, y1 - 16))]
    if not is_tag:
        return [("m", (x0, y0)), ("l", (x1, y0), (x1, y1), (x0, y1))]
    r, k = 20, 9
    path = [("m", (x0 + r, y0))]
    if notch_at:
        nx, ny = notch_at
        path += [("l", (nx, y0), (nx, ny), (x1, ny))]
    else:
        path += [("l", (x1 - r, y0)), ("b", (x1 - k, y0), (x1, y0 + k), (x1, y0 + r))]
    path += [("l", (x1, y1 - r)), ("b", (x1, y1 - k), (x1 - k, y1), (x1 - r, y1)), ("l", (x0 + r, y1)),
             ("b", (x0 + k, y1), (x0, y1 - k), (x0, y1 - r)), ("l", (x0, y0 + r)), ("b", (x0, y0 + k), (x0 + k, y0), (x0 + r, y0))]
    return path


class Typeset:
    def __init__(self, cfg):
        self.cfg, self.source = cfg, cfg.source()
        self.fps = self.source.fps
        self.rows = {r["id"]: r for r in cfg.json("telops_tracked.json")}
        self.hints = cfg.json("ocr_hints.json", {})

    def stamp(self, frame):
        cs = max(0, round((frame - 0.5) / self.fps * 100))
        return f"{cs // 360000}:{cs // 6000 % 60:02}:{cs // 100 % 60:02}.{cs % 100:02}"

    def event(self, layer, a, b, style, name, tags, text):
        return f"Dialogue: {layer},{self.stamp(a)},{self.stamp(b + 1)},{style},{name},0,0,0,,{{{tags}}}{text}"

    def geometry(self, row):
        x, y, w, h = row["box"]
        if not self.cfg.kind(row["kind_detail"]).get("hinted"):
            return x, y, w, h
        hint = self.hints.get(row["id"])
        if hint and abs((hint["box"][0] + hint["box"][2]) / 2 - (x + w / 2)) > 60:
            x, w = hint["box"][0] + 20, hint["box"][2] - hint["box"][0] - 40
        floor = self.cfg.get("talk_floor")
        if floor and y > floor["y_above"] and h < floor["h_below"]:
            y, h = floor["y"], floor["h"]
        return x, y, w, h

    def caption_place(self, row):
        kind = self.cfg.kind(row["kind_detail"])
        look, family, fonts = kind.get("caption", {}), self.cfg.family(row["kind_detail"]), self.cfg.fonts
        x, y, w, h = self.geometry(row)
        above = self.cfg.get("stack_above", {})
        top = self.geometry(self.rows[above[row["id"]]])[1] if row["id"] in above else y
        line = h if h < 140 else h / 2
        size = look.get("size") or min(78, max(60, line * 0.68))
        room = min(1860, max(w * 1.2, look.get("room_min", 640)))
        size = max(look.get("min_size", 50), min(size, size * room / width(fonts, family, row["en"], size)))
        squeeze = min(1.0, 1860 / width(fonts, family, row["en"], size))
        span = width(fonts, family, row["en"], size) * squeeze
        cx = min(1900 - span / 2, max(20 + span / 2, x + w / 2))
        base = top - look.get("gap", 14)
        if row["id"] in above.values():
            base -= round(size * 0.95)
        cx, base = self.cfg.get("anchors", {}).get(row["id"], (cx, base))
        return round(cx), round(base), round(size), round(squeeze * 100), round(span)

    def layers(self, row, size):
        stroke = max(2.5, round(size * 0.06, 1))
        out = []
        for layer in self.cfg.stacks[self.cfg.kind(row["kind_detail"])["stack"]]:
            frac, lowest = layer["drop"]
            mult, add = layer["bord"]
            fill = row["fill"] if layer["fill"] == "row" else layer["fill"]
            edge = row["fill"] if layer["edge"] == "row" else layer["edge"]
            out.append((max(lowest, round(size * frac)), fill, edge, mult * stroke + add))
        return out

    def caption_events(self, row):
        kind = self.cfg.kind(row["kind_detail"])
        cx, base, size, squeeze, span = self.caption_place(row)
        stack, out, previous = self.layers(row, size), [], None
        split = self.cfg.get("splits", {}).get(row["id"])
        skipped = self.cfg.get("skip_layers", {}).get(row["id"], [])
        for a, b, state, extra in pieces(row):
            x, y = placed(row["box"], state, cx, base)
            if kind.get("motion_blur") and state[0]:
                speed = abs(state[0] - previous) if previous is not None else 300
                extra += f"\\blur{min(14, round(speed / 14))}"
            previous = state[0]
            for layer, (drop, fill, edge, bord) in enumerate(stack):
                if layer in skipped:
                    continue
                text = row["en"]
                if layer == len(stack) - 1 and split:
                    text = "".join(f"{{\\1c{c}}}{part}" for c, part in zip(split["colours"], split["parts"]))
                tags = f"\\pos({x + drop},{y + drop})\\fs{size}\\fscx{round(state[2] * squeeze)}\\fscy{round(state[3] * 100)}\\1c{fill}\\3c{edge}\\bord{bord}\\shad0{extra}"
                out.append(self.event(20 + layer, a, b, "GfxCap", row["id"], tags, text))
        return out, {"box": [cx - span // 2, base - size, span, size], "size": size}

    def accented(self, row, text, ink):
        accent = self.cfg.get("accents", {}).get(row["id"])
        phrase = accent["phrase"] if accent else ""
        return text.replace(phrase, f"{{\\1c{accent['colour']}}}{phrase}{{\\1c{ink}}}") if phrase and phrase in text else text

    def boxed_events(self, row):
        kind, fonts = self.cfg.kind(row["kind_detail"]), self.cfg.fonts
        family = self.cfg.family(row["kind_detail"])
        frame = self.source.frame(row["ref"])
        rect = cover(self.cfg, row, frame)
        x0, y0, wide, high = rect
        x1, y1 = x0 + wide, y0 + high
        colour = modal(frame, rect)
        count = self.cfg.get("lines", {}).get(row["id"], kind.get("lines", 1))
        lines = row["en"].split("\\N") if "\\N" in row["en"] else wrap(fonts, family, row["en"], count)
        count = len(lines)
        size = min(high / count * kind["height"], kind["cap"])
        need = max(width(fonts, family, t, size) for t in lines)
        size = int(min(size, size * (wide * 0.94) / (need * kind["squeeze"])))
        squeeze = min(1.0, wide * 0.94 / max(width(fonts, family, t, size) for t in lines))
        notch_at = notch(self.cfg, rect, frame) if kind.get("notch") else None
        ass = bgr(colour)
        style = "GfxSign" if kind["family"] == "serif" else "GfxPlain"
        ink = kind.get("ink") or row["fill"]
        extra = f"\\3c{kind['edge']}\\bord{kind.get('edge_width', 2.5)}" if kind.get("edge") else "\\bord0"
        floor, out = self.cfg.get("fade_floor", 0.3), []
        for a, b, state, change in pieces(row):
            if kind.get("rigid"):
                state = (state[0], state[1], 1.0, 1.0)
            path = outline((x0, y0, x1, y1), notch_at, row["id"] in self.cfg.flags, kind["cover"] == "bubble")
            shape = " ".join(f"{verb} " + " ".join("{} {}".format(*placed(row["box"], state, *p)) for p in points) for verb, *points in path)
            fill, veil = ass, change
            if str(a) in row.get("alpha", {}):
                fill = bgr(modal(self.source.frame(a), rect))
                opacity = min(1.0, row["alpha"][str(a)] / floor)
                veil = re.sub(r"\\alpha&H\w\w&", "", change) + (alpha_tag(opacity) if opacity < 1 else "")
            out.append(self.event(10, a, b, "GfxShape", row["id"], f"\\pos(0,0)\\1c{fill}\\bord0\\shad0{veil}\\p1", shape))
            step = high / count
            for i, text in enumerate(lines):
                x, y = placed(row["box"], state, (x0 + x1) / 2, y0 + step * (i + 0.5))
                tags = f"\\pos({x},{y})\\fs{size}\\fscx{round(state[2] * squeeze * 100)}\\fscy{round(state[3] * 100)}\\1c{ink}{extra}\\shad0{change}"
                out.append(self.event(11, a, b, style, row["id"], tags, self.accented(row, text, ink)))
        return out, {"box": [x0, y0, wide, high], "size": size, "squeeze": round(squeeze, 2), "notch": notch_at, "lines": lines, "cover": ass}

    def script(self, events):
        fonts, w, h = self.cfg.cfg["fonts"], *self.cfg.get("size", [1920, 1080])
        styles = [STYLE.format("GfxCap", fonts["round"], 0, 2), STYLE.format("GfxPlain", fonts["round"], 0, 5),
                  STYLE.format("GfxSign", fonts["serif"], -1, 5), STYLE.format("GfxShape", fonts["round"], 0, 7)]
        return "\n".join([line.format(w=w, h=h) for line in HEAD] + styles + EVENTS + events) + "\n"


def inventory_rows(cfg, report):
    drops, rows, missing = cfg.get("drops", {}), [], []
    for row in cfg.inventory():
        status = f"dropped:{drops[row['id']]}" if row["id"] in drops else "typeset"
        if status == "typeset" and row["id"] not in report:
            missing.append(row["id"])
        rows.append([row["id"], row["kind"], status, row["jp"], row["en"]])
    return rows, missing


def main():
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    cfg = Graphics(sys.argv[1])
    ts = Typeset(cfg)
    events, report = [], {}
    for key, row in ts.rows.items():
        if cfg.kind(row["kind_detail"])["form"] == "caption":
            out, info = ts.caption_events(row)
        else:
            out, info = ts.boxed_events(row)
        events += out
        report[key] = info | {"events": len(out)}
    (cfg.out / "graphics.ass").write_text(ts.script(events), encoding="utf-8")
    cfg.write("graphics_layout.json", report)
    rows, missing = inventory_rows(cfg, report)
    (cfg.out / "graphics_inventory.tsv").write_text("".join("\t".join([*map(str, r[:3]), r[3].replace("\t", " "), r[4].replace("\t", " ")]) + "\n"
                                                           for r in [["id", "kind", "status", "jp", "en"], *rows]), encoding="utf-8")
    print(f"{len(report)} instances, {len(events)} events")
    if missing:
        sys.exit(f"no events for inventory ids (track them or name them in config `drops`): {missing}")


if __name__ == "__main__":
    main()
