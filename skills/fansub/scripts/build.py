"""Build the ASS + SRTs from <episode>/cues.json and <episode>/episode.json.

Look comes from episode.json: `styles` (ASS style lines; a `<X>_Rim` style adds a rim layer
under `<X>`), `layout` (`en_pos`/`jp_pos`, optional `zones` [{from, to, en_pos, jp_pos}] that
move the block for time ranges, optional `header_box`/`header_text` section pill,
`overlap_pos` default for backchannels, `zone_defaults` extra keys for tag templates,
`en_prefix` format template put before each English line, e.g. a coloured speaker name), per speaker colours with optional `pill_pos` (pills
are drawn only for speakers that have one), `overlap_pos`, `label`, and optional
`telop` (telop_signs.py writes build/telop_signs.json, added to the signs),
`speaker_tag` event templates drawn while a speaker's line is up; `layout.max_width` {style: px} shrinks a line's font size to fit (measured
with fontTools from the episode font); `karaoke: false` shows the
Japanese as plain text in the speaker's `sung` colour. `independent_turns: true` (needs `strict_dialogue_onset`) times
every turn on its own (turn_timing.py): simultaneous voices stay up together, no turn is cut or delayed by another, the
timing gates check that, and both SRTs carry every cue including backchannels.

Look options: `build.py <episode_dir> --look build/looks/<name>.json` merges that file's top-level
keys over episode.json (speakers are merged per speaker) and writes only
build/looks/<name>.ass, for side-by-side previews (`preview.py --ass`) before one is picked.
usage: build.py <episode_dir> [--look <look.json>]
"""
import bisect
import difflib
import json
import math
import re
import sys
from pathlib import Path

import fugashi
import numpy as np

from caption_repeat import dialogue_telops, display_fragments
from fansub_lib import PUNCT, Styles, episode_from_argv, load_audio, norm_chars, whisper_chars
from turn_timing import lane_gates, time_lanes, time_turns, turn_gates


LINGER = 0.6
MIN_DUR = 1.2
HOLD_GAP = 1.2
BACKCHANNEL_HOLD = 3.0
MAX_TAIL = 1.5
READ_CPS = 15
MAX_CPS = 20
OVERLAP_MIN = 1.3
SHORT_CHARS = 6
DRIFT = 0.4

ep = episode_from_argv()
cfg = ep.cfg
LOOK = None
if "--look" in sys.argv:
    LOOK = Path(sys.argv[sys.argv.index("--look") + 1]).resolve()
    over = json.loads(LOOK.read_text(encoding="utf-8"))
    for k, v in over.items():
        cfg[k] = {s: {**cfg[k].get(s, {}), **v.get(s, {})} for s in {**cfg[k], **v}} if k == "speakers" else v
END = cfg["end_of_video"]
SPEAKER = {k: v for k, v in cfg["speakers"].items()}
SPEAKER["Both"] = cfg["both"]
LAY = cfg["layout"]
STYLES = cfg["styles"]
STYLE = Styles(ep, STYLES)
INDEPENDENT = cfg.get("independent_turns", False)
if INDEPENDENT and not cfg.get("strict_dialogue_onset"):
    sys.exit("independent_turns needs strict_dialogue_onset")
tagger = fugashi.Tagger()


def ass_time(sec):
    cs = max(0, round(sec * 100))
    h, cs = divmod(cs, 360000)
    m, cs = divmod(cs, 6000)
    s, cs = divmod(cs, 100)
    return f"{h}:{m:02d}:{s:02d}.{cs:02d}"


def srt_time(sec):
    ms = max(0, round(sec * 1000))
    h, ms = divmod(ms, 3600000)
    m, ms = divmod(ms, 60000)
    s, ms = divmod(ms, 1000)
    return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"


def ass_esc(s):
    return s.replace("\\", "＼").replace("{", "（").replace("}", "）")


def rounded_rect(w, h, r):
    if not r:
        return f"m 0 0 l {w} 0 l {w} {h} l 0 {h}"
    return (f"m {r} 0 l {w-r} 0 b {w} 0 {w} {r} {w} {r} l {w} {h-r} b {w} {h} {w-r} {h} {w-r} {h} "
            f"l {r} {h} b 0 {h} 0 {h-r} 0 {h-r} l 0 {r} b 0 0 {r} 0 {r} 0")


def align(cue, wc, floor):
    nc = norm_chars(cue["source"])
    if not nc:
        return None
    chars, times = wc
    starts = [t[0] for t in times]
    pad = 0.8 if len(nc) <= 4 else 2.5
    lo = bisect.bisect_left(starts, max(floor, cue["start"] - pad))
    hi = bisect.bisect_right(starts, cue["end"] + pad)
    a = "".join(c for c, _ in nc)
    sm = difflib.SequenceMatcher(None, a, "".join(chars[lo:hi]), autojunk=False)
    anchors = {}
    for blk in sm.get_matching_blocks():
        if blk.size >= 2 or (blk.size == 1 and len(a) <= 3):
            for k in range(blk.size):
                anchors[blk.a + k] = times[lo + blk.b + k]
    if len(anchors) < max(1, 0.5 * len(a)):
        return None
    idx = sorted(anchors)
    per_char = []
    for k in range(len(a)):
        if k in anchors:
            per_char.append(anchors[k])
            continue
        prev = max((j for j in idx if j < k), default=None)
        nxt = min((j for j in idx if j > k), default=None)
        if prev is not None and nxt is not None:
            t0, t1 = anchors[prev][1], anchors[nxt][0]
            per_char.append((t0 + (t1 - t0) * (k - prev) / (nxt - prev), t0 + (t1 - t0) * (k - prev + 1) / (nxt - prev)))
        elif prev is not None:
            t = anchors[prev][1] + (k - prev - 1) * 0.11
            per_char.append((t, t + 0.11))
        else:
            t = anchors[nxt][0] - (nxt - k) * 0.11
            per_char.append((t, t + 0.11))
    return {"speech_start": per_char[0][0], "speech_end": per_char[-1][1], "matched": len(anchors) / len(a),
            "char_times": {src_i: t for (_, src_i), t in zip(nc, per_char)}}


def jp_chunks(text):
    merged = []
    for t in (w.surface for w in tagger(text) if w.surface):
        if merged and (all(ch in PUNCT for ch in t) or (len(t) == 1 and t in "のはがをにでともへやかねよさっ")):
            merged[-1] += t
        else:
            merged.append(t)
    out, pos = [], 0
    for m in merged:
        i = text.find(m, pos)
        i = pos if i < 0 else i
        out.append((m, i))
        pos = i + len(m)
    if out and out[-1][0].rstrip("、。"):
        out[-1] = (out[-1][0].rstrip("、。"), out[-1][1])
    return out


def karaoke(cue, al, disp_start):
    chunks = jp_chunks(cue["source"])
    if al is None:
        total = max(1, round((cue["speech_end"] - cue["speech_start"]) * 100))
        n = sum(len(c) for c, _ in chunks) or 1
        lead = max(0, round((cue["speech_start"] - disp_start) * 100))
        parts = [f"{{\\k{lead}}}"] if lead else []
        return "".join(parts + [f"{{\\kf{max(1, round(total * len(c) / n))}}}{ass_esc(c)}" for c, _ in chunks])
    ct = al["char_times"]
    keys = sorted(ct)
    st = [ct[keys[min(bisect.bisect_left(keys, i), len(keys) - 1)]][0] for _, i in chunks]
    for k in range(1, len(st)):
        st[k] = max(st[k], st[k - 1])
    lead = max(0, round((st[0] - disp_start) * 100))
    parts = [f"{{\\k{lead}}}"] if lead else []
    for k, (c, _) in enumerate(chunks):
        end = st[k + 1] if k + 1 < len(st) else al["speech_end"]
        parts.append(f"{{\\kf{max(1, round((end - st[k]) * 100))}}}{ass_esc(c)}")
    return "".join(parts)


def fit(style, text, z=None):
    limit = ((z or {}).get("max_width") or LAY.get("max_width", {})).get(style)
    if not limit:
        return ""
    w = STYLE.width(style, text)
    return f"\\fs{STYLE.size(style) * limit / w:.1f}" if w > limit else ""


def telop(layer, start, end, style, spk, text, pos, an, z=None, voices=()):
    c = SPEAKER[spk]
    size = fit(style, text, z)
    head = f"\\an{an}\\pos({pos[0]},{pos[1]}){size}"
    fill = c["sung"] if style == "JP" else c.get("fill", "&H00FFFFFF&")
    rim = [f"Dialogue: {layer},{ass_time(start)},{ass_time(end)},{style}_Rim,{spk},0,0,0,,{{{head}\\3c{c['deep']}\\4c{c['deep']}}}{re.sub(r'{[^}]*}', '', text)}"] if f"{style}_Rim" in STYLE else []
    edges = [("", c["edge"])]
    if len(voices) > 1:
        width = STYLE.width(style, text, float(size[3:]) if size else None)
        cuts = [0, *(round(pos[0] - width / 2 + width * i / len(voices)) for i in range(1, len(voices))), 1920]
        edges = [(f"\\clip({a},0,{b},1080)", SPEAKER[v]["edge"]) for v, a, b in zip(voices, cuts, cuts[1:])]
    return rim + [f"Dialogue: {layer + 1},{ass_time(start)},{ass_time(end)},{style},{spk},0,0,0,,{{{head}{clip}\\3c{edge}\\1c{fill}}}{text}" for clip, edge in edges]


def onset_finder():
    cache = ep.path("audio_env.npy")
    if cache.exists():
        env = np.load(cache)
    else:
        x = load_audio(ep, 8000, "s16le").astype(np.float32)
        x = x[: len(x) // 80 * 80].reshape(-1, 80)
        env = 20 * np.log10(np.sqrt((x ** 2).mean(axis=1)) + 1)
        np.save(cache, env)

    def onset(a, b):
        i0, i1 = max(0, int(a * 100)), min(len(env), int(b * 100))
        if i1 - i0 < 5:
            return None
        above = np.nonzero(env[i0:i1] > np.percentile(env[max(0, i0 - 300):i1], 15) + 12)[0]
        return (i0 + above[0]) / 100 if len(above) else None
    return onset


def merge_intervals(iv, gap=0.6):
    out = []
    for s, e in sorted(iv):
        if out and s - out[-1][1] <= gap:
            out[-1][1] = max(out[-1][1], e)
        else:
            out.append([s, e])
    return out


def time_cues(cues, stats):
    strict_onset = cfg.get("strict_dialogue_onset", False)
    wc = whisper_chars(ep)
    floor = 0.0
    for c in sorted(cues, key=lambda x: x["start"]):
        al = None if c.get("kind") == "song" or c.get("jp_from") == "recovered" or c.get("bounds") else align(c, wc, floor - 0.5)
        if al and c["role"] == "main" and (abs(al["speech_start"] - c["start"]) > DRIFT or (al["matched"] < 0.95 and al["speech_start"] < floor + 0.45)):
            al = None
            stats["rejected_alignment"] += 1
        if al and al["speech_end"] > al["speech_start"]:
            c["_al"], c["speech_start"], c["speech_end"] = al, al["speech_start"], al["speech_end"]
            stats["aligned"] += 1
            if c["role"] == "main":
                floor = max(floor, al["speech_end"] - 0.45)
        else:
            c["_al"], c["speech_start"], c["speech_end"] = None, c["start"], c["end"]
            stats["curated_timing"] += 1
        if strict_onset:
            c["speech_start"] = max(c["speech_start"], c["start"])
            if c["speech_end"] <= c["speech_start"]:
                c["speech_end"], c["_al"] = c["end"], None

    main = sorted([c for c in cues if c["role"] == "main"], key=lambda x: x["start"])
    over = sorted([c for c in cues if c["role"] != "main"], key=lambda x: x["speech_start"])
    onset = None if strict_onset else onset_finder()
    prev_end = 0.0
    for c in main:
        if onset is not None and c["_al"] is None and len(norm_chars(c["source"])) <= SHORT_CHARS:
            on = onset(max(prev_end + 0.05, c["start"] - 1.2), c["start"] + 0.3)
            if on is not None and on < c["speech_start"]:
                c["speech_end"] -= c["speech_start"] - on
                c["speech_start"] = on
                stats["onset_fixed"] += 1
        prev_end = c["speech_end"]

    others = {s: [x for x in ep.speakers if x != s] for s in ep.speakers}
    for o in over:
        cur = [m for m in main if m["speech_start"] - 0.2 <= o["speech_start"] <= m["speech_end"] + 0.2 and m["speaker"] in ep.speakers]
        if cur and cur[0]["speaker"] == o["speaker"] and others[o["speaker"]]:
            stats["backchannel_speaker_conflict"].append(o["id"])
    for a, b in zip(main, main[1:]):
        if not strict_onset and b["speech_start"] < a["speech_start"] + 0.3:
            b["speech_start"] = max(b["start"], a["speech_start"] + 0.3)
            b["speech_end"] = max(b["speech_end"], b["speech_start"] + 0.3)
            b["_al"] = None
            stats["reordered"] += 1

    if LAY.get("lane_step"):
        time_lanes(main + over, END, LINGER, MIN_DUR, MAX_TAIL, READ_CPS, MAX_CPS)
    elif INDEPENDENT:
        time_turns(main + over, END, LINGER, MIN_DUR, HOLD_GAP, MAX_TAIL, READ_CPS, OVERLAP_MIN)
    else:
        serial_turns(main, over, strict_onset)
    for c in main + over:
        if c.get("read_hold"):
            c["portrait_end"] = c["speech_end"]
            c["disp_end"] = max(c["disp_end"], c["disp_start"] + math.ceil(round(len(c["target"]) / MAX_CPS * 100, 8)) / 100)
    return main, over


def serial_turns(main, over, strict_onset):
    def display_onset(c, lead=0):
        if strict_onset:
            return math.ceil(round(c["speech_start"] * 100, 8)) / 100
        return c["speech_start"] - lead

    prev_end = 0.0
    for i, c in enumerate(main):
        c["disp_start"] = max(display_onset(c, 0.08), prev_end)
        nxt = display_onset(main[i + 1], 0.08) if i + 1 < len(main) else END
        gap = nxt - c["speech_end"]
        backchannel = any(c["speech_end"] - 0.2 <= o["speech_start"] <= nxt for o in over)
        same_next = i + 1 < len(main) and main[i + 1]["speaker"] == c["speaker"]
        if gap <= HOLD_GAP or (same_next and backchannel and gap <= BACKCHANNEL_HOLD):
            end = nxt
        else:
            end = max(c["speech_end"] + LINGER, min(c["disp_start"] + len(c["target"]) / READ_CPS, c["speech_end"] + MAX_TAIL))
        room = nxt if strict_onset or len(norm_chars(c["source"])) <= SHORT_CHARS else nxt + 0.8
        c["disp_end"] = min(max(end, c["disp_start"] + MIN_DUR), max(nxt, min(room, c["disp_start"] + MIN_DUR)))
        if c.get("kind") == "song":
            c["disp_end"] = max(c["disp_start"], min(c["end"], nxt))
        prev_end = c["disp_end"]

    side_last = {s: 0.0 for s in SPEAKER}
    for i, o in enumerate(over):
        o["disp_start"] = max(display_onset(o), side_last[o["speaker"]])
        same = [x for x in over[i + 1:] if x["speaker"] == o["speaker"]]
        o["disp_end"] = min(max(o["speech_end"] + 0.4, o["disp_start"] + OVERLAP_MIN), same[0]["speech_start"] if same else END)
        side_last[o["speaker"]] = o["disp_end"]
    release_finished_turns(main + over)


def release_finished_turns(cues):
    """A turn that has finished speaking may linger only through silence, never while another turn is on."""
    for c in cues:
        end = c["speech_end"]
        if c.get("kind") == "song" or c["disp_end"] <= end:
            continue
        others = [o for o in cues if o is not c]
        busy = any(o["speech_start"] < end < o["speech_end"] for o in others)
        limit = end if busy else min((o["disp_start"] for o in others if o["disp_start"] >= end), default=c["disp_end"])
        c["disp_end"] = min(c["disp_end"], max(end, limit, c["disp_start"] + 0.1))


def furniture(main):
    ev = []
    if "header_box" in LAY:
        hx, hy, hw, hh = LAY["header_box"]
        box = rounded_rect(hw, hh, hh // 2)
    for sa, sb, label, ctitle, csub in [(s[0], s[1] if s[1] is not None else END, *s[2:]) for s in cfg.get("segments", [])]:
        if "header_box" in LAY:
            ev.append(f"Dialogue: 2,{ass_time(sa)},{ass_time(sb)},Shape,Header,0,0,0,,{{\\an7\\pos({hx},{hy})\\1c&H10EEF8FC&\\3c&H20A8B8B4&\\bord1.6\\shad0\\p1}}{box}{{\\p0}}")
        if label:
            ev.append(f"Dialogue: 3,{ass_time(sa)},{ass_time(sb)},Header,Header,0,0,0,,{{\\an5\\pos({LAY['header_text'][0]},{LAY['header_text'][1]})\\fad(250,250)}}{label}")
        if ctitle:
            ev.append(f"Dialogue: 3,{ass_time(sa + 0.4)},{ass_time(sa + 5.4)},Corner_Title,Corner,0,0,0,,{{\\fad(300,450)}}{ctitle}")
            ev.append(f"Dialogue: 3,{ass_time(sa + 0.4)},{ass_time(sa + 5.4)},Corner_Sub,Corner,0,0,0,,{{\\fad(300,450)}}{csub}")
    extra = ep.read("telop_signs.json") if "telop" in cfg and ep.path("telop_signs.json").exists() else []
    chunk = cfg.get("max_shape_event", 0)
    for sign in cfg.get("signs", []) + extra:
        for e in sign["events"]:
            body = f"{rounded_rect(*e['shape'])}{{\\p0}}" if "shape" in e else e["text"]
            s0, s1 = e.get("start", sign["start"]), e.get("end", sign["end"])
            while chunk and "shape" in e and s1 - s0 > chunk:
                ev.append(f"Dialogue: {e['layer']},{ass_time(s0)},{ass_time(s0 + chunk)},{e['style']},Sign,0,0,0,,{{{e['tags']}}}{body}")
                s0 += chunk
            ev.append(f"Dialogue: {e['layer']},{ass_time(s0)},{ass_time(s1)},{e['style']},Sign,0,0,0,,{{{e['tags']}}}{body}")
    shape = rounded_rect(200, 44, 22)
    for spk in ep.speakers:
        sp = SPEAKER[spk]
        label = sp.get("label", spk.upper())
        spans = merge_intervals([(c["disp_start"], c["disp_end"]) for c in main if c["speaker"] in (spk, "Both")])
        for t in cfg.get("speaker_tag", []):
            for s, e in spans:
                body = t["text"].format(**{**sp, "label": label})
                ev.append(f"Dialogue: {t['layer']},{ass_time(s)},{ass_time(e)},{t['style']},{spk}Tag,0,0,0,,{{{t['tags'].format(**{**zone(s), "tag_y": zone(s)["en_y"] + t.get("dy", 0)}, **sp)}}}{body}")
        if "pill_pos" not in sp:
            continue
        px, py, lx, ly = sp["pill_pos"]
        col = sp["edge"]
        ev.append(f"Dialogue: 1,0:00:00.00,{ass_time(END)},Shape,{spk}Idle,0,0,0,,{{\\an7\\pos({px},{py})\\1c&H44EEF8FC&\\3c{col}\\bord2\\p1}}{shape}{{\\p0}}")
        ev.append(f"Dialogue: 2,0:00:00.00,{ass_time(END)},Pill_Label,{spk}Idle,0,0,0,,{{\\pos({lx},{ly})\\1c{col}\\alpha&H30&}}{label}")
        for s, e in spans:
            ev.append(f"Dialogue: 3,{ass_time(s)},{ass_time(e)},Shape,{spk}On,0,0,0,,{{\\an7\\pos({px},{py})\\1c{sp['pill']}\\3c&H00FFFFFF&\\bord2.5\\p1}}{shape}{{\\p0}}")
            ev.append(f"Dialogue: 4,{ass_time(s)},{ass_time(e)},Pill_Label,{spk}On,0,0,0,,{{\\pos({lx},{ly})\\1c&H00FFFFFF&}}● {label}")
    return ev


def zone(t):
    z = {"en_pos": LAY["en_pos"], "jp_pos": LAY["jp_pos"], **LAY.get("zone_defaults", {})}
    for r in LAY.get("zones", []):
        if r["from"] <= t < r["to"]:
            z.update({k: v for k, v in r.items() if k not in ("from", "to")})
    return {**z, "en_x": z["en_pos"][0], "en_y": z["en_pos"][1], "jp_x": z["jp_pos"][0], "jp_y": z["jp_pos"][1]}


def main_build():
    doc = json.loads((ep.root / "cues.json").read_text(encoding="utf-8"))
    cues = doc["cues"]
    stats = {"aligned": 0, "curated_timing": 0, "rejected_alignment": 0, "onset_fixed": 0, "reordered": 0, "backchannel_speaker_conflict": []}
    main, over = time_cues(cues, stats)
    repeated, caption_speaker = set(), {}
    signs = ep.read("telop_signs.json") if "telop" in cfg and ep.path("telop_signs.json").exists() else []
    telops = list(dialogue_telops(signs))
    for sg in signs:
        if sg.get("covers") is not None:
            if " talk " in sg["note"]:
                caption_speaker.setdefault(sg["covers"], sg["note"].split(" talk ", 1)[1].split(":", 1)[0])
            if not sg.get("covers_part"):
                repeated.add(sg["covers"])
    shown, suppressed = [], 0
    dialogue_edits = cfg.get("reviewed_dialogue_edits")
    if dialogue_edits is not None:
        unknown = dialogue_edits.keys() - {c["id"] for c in cues}
        if unknown:
            raise ValueError(f"Unknown reviewed dialogue cues: {sorted(unknown)}")

    def visible(cue):
        if dialogue_edits is not None:
            if cue["id"] not in dialogue_edits:
                return [cue]
            fragments = [{**cue, **edit} for edit in dialogue_edits[cue["id"]]]
            last_end = cue["disp_start"]
            for fragment in fragments:
                if not last_end <= fragment["disp_start"] < fragment["disp_end"] <= cue["disp_end"]:
                    raise ValueError(f"Invalid reviewed dialogue span on cue {cue['id']}")
                last_end = fragment["disp_end"]
            return fragments
        return display_fragments(cue, telops) if cue["id"] not in repeated else []

    stats["speaker_from_caption_colour"] = sum(c["id"] in caption_speaker and caption_speaker[c["id"]] in SPEAKER and c["speaker"] != caption_speaker[c["id"]] for c in main)
    for c in main:
        if caption_speaker.get(c["id"]) in SPEAKER:
            c["speaker"] = caption_speaker[c["id"]]
        pieces = visible(c)
        shown.extend(pieces)
        suppressed += not pieces
    stats["dialogue_shown_by_caption"] = suppressed
    ev = furniture(shown)
    for c in shown:
        spk = c["speaker"] if c["speaker"] in SPEAKER else "Both"
        z = zone(c["disp_start"])
        prefix = LAY.get("en_prefix", "").format(**{**SPEAKER[spk], "label": SPEAKER[spk].get("label", spk)}) if spk in ep.speakers else ""
        lift = c.get("lane", 0) * LAY.get("lane_step", 0)
        voices = [v for v in ep.speakers if v in c.get("voices", [])]
        ev += telop(5, c["disp_start"], c["disp_end"], "EN", spk, prefix + ass_esc(c["target"]), (z["en_pos"][0], z["en_pos"][1] - lift), 2, z, voices)
        jp = karaoke(c, c["_al"], c["disp_start"]) if cfg.get("karaoke", True) else ass_esc(c["source"])
        ev += telop(5, c["disp_start"], c["disp_end"], "JP", spk, jp, (z["jp_pos"][0], z["jp_pos"][1] - lift), 2, z, voices)
    for o in (piece for cue in over for piece in visible(cue)):
        an, x, y = SPEAKER[o["speaker"]].get("overlap_pos") or LAY["overlap_pos"]
        ev += telop(7, o["disp_start"], o["disp_end"], "Overlap", o["speaker"], ass_esc(o["target"]), (x, y), an, zone(o["disp_start"]))

    header = (f"[Script Info]\nTitle: {cfg['title']}\nScriptType: v4.00+\nPlayResX: 1920\nPlayResY: 1080\nScaledBorderAndShadow: yes\nWrapStyle: 2\nYCbCr Matrix: TV.709\n\n"
              "[V4+ Styles]\nFormat: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding\n"
              f"{chr(10).join(STYLES)}\n\n[Events]\nFormat: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n")
    if LOOK:
        out = LOOK.with_suffix(".ass")
        out.write_text(header + "\n".join(ev) + "\n", encoding="utf-8")
        print(out, "events", len(ev))
        return
    ep.ass.write_text(header + "\n".join(ev) + "\n", encoding="utf-8")
    spoken = sorted(main + over, key=lambda c: (c["disp_start"], c["speaker"])) if INDEPENDENT else main
    for suffix, field in ((".srt", "target"), (".ja.srt", "source")):
        (ep.root / f"{ep.stem}{suffix}").write_text("\n".join(f"{i}\n{srt_time(c['disp_start'])} --> {srt_time(c['disp_end'])}\n[{c['speaker']}] {c[field]}\n" for i, c in enumerate(spoken, 1)), encoding="utf-8")

    timed = sorted(main + over, key=lambda x: x["disp_start"])
    en_cps = [len(c["target"]) / (c["disp_end"] - c["disp_start"]) for c in main]
    jp_cps = [len(norm_chars(c["source"])) / (c["disp_end"] - c["disp_start"]) for c in main]
    stats.update({
        "lines_main": len(main), "lines_backchannel": len(over),
        "main_overlaps": sum(a["disp_end"] > b["disp_start"] + 0.001 for a, b in zip(main, main[1:])),
        "moved_from_curated": [c["id"] for c in main if abs(c["speech_start"] - c["start"]) > DRIFT],
        "en_cps_median": round(float(np.median(en_cps)), 1), "en_cps_over_20": [c["id"] for c, v in zip(main, en_cps) if v > 20],
        "jp_cps_median": round(float(np.median(jp_cps)), 1), "jp_cps_over_10": [c["id"] for c, v in zip(main, jp_cps) if v > 10],
        "en_over_84_chars": [c["id"] for c in main if len(c["target"]) > 84],
    })
    if INDEPENDENT:
        stats.update((lane_gates if LAY.get("lane_step") else turn_gates)(main + over))
    ep.write("timing_report.json", {"stats": stats, "cues": [{"id": c["id"], "role": c["role"], "speaker": c["speaker"], "speech_start": round(c["speech_start"], 3), "speech_end": round(c["speech_end"], 3), "disp_start": round(c["disp_start"], 3), "disp_end": round(c["disp_end"], 3), "aligned": c["_al"] is not None, **({"portrait_end": round(c["portrait_end"], 3)} if "portrait_end" in c else {})} for c in timed]})
    print(json.dumps({k: (v if not isinstance(v, list) else len(v)) for k, v in stats.items()}, default=lambda o: o.item()), "events", len(ev))


main_build()
