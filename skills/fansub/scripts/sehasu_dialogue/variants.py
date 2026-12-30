"""Candidate variants for rows whose speaker evidence is unresolved: build, gate and record each variant without touching the sources.

episode.json `variants`: {"dir": "build/variants", "picks": "build/speakers/ensemble.tsv", "neutral_fill": "&H00C0C0C0&", "label": "v1",
"known_issues": "KNOWN_ISSUES.md"}. picks is tab-separated with columns `id` and `speaker` (a cast name), the ensemble's best candidate for every
row the evidence ledger left at level W. Variants:
  top-pick  weak rows take the picked speaker's colour (a guess, labelled so in the row note)
  neutral   weak rows are drawn in `neutral_fill` as style Neutral, which must differ from every cast fill (checked, aborts on a clash);
            its WCAG contrast against the unison edge colour is recorded next to every cast style's, with contrast_threshold 3.0 for
            the reviewer: this command records contrast, it does not fail on it
Each variant writes <dir>/<variant>/{variant.ass, variant.srt, sheets.tsv, gates.json}; gates.json records row, timing, layout, graphics and yield
errors, graphics inventory coverage, cps, and contrast of every cast style and graphic colour pair. Source sheets, decisions and picks are hashed before
and after (<dir>/source-hashes.json); a changed source aborts. delivery_approved is always false here.
usage: run.sh sehasu_dialogue/variants.py <episode_dir> [top-pick] [neutral]
"""
import copy
import csv
import hashlib
import json
import re
import sys

import _bootstrap
from cues import events, place, time_cues
from fansub_lib import contrast
from kit import duration as media_duration
from kit import episode
from merge import graphic_spans, merge, script, yield_errors
from review_rows import check_rows, load

FIELDS = ["id", "start", "end", "spk", "mode", "voice", "jp", "en", "note"]
CONTRAST = 3.0


def neutral_styles(styles, fill):
    out = []
    for line in styles:
        cells = line.split(":", 1)[1].strip().split(",")
        if cells[0] in ("Both", "Both_Rim"):
            cells[0] = cells[0].replace("Both", "Neutral")
            cells[3:5] = [fill, fill]
            out.append("Style: " + ",".join(cells))
    return out


def restyle(dialogue, weak):
    return [line.replace(",Both_Rim,", ",Neutral_Rim,").replace(",Both,", ",Neutral,") if line.split(",", 9)[4] in weak else line for line in dialogue]


def contrast_report(ep, neutral, fill):
    colours = {**ep.cfg["speakers"], "Both": ep.cfg["both"]}
    report = [{"style": name, "ratio": float(contrast(c["fill"], c["edge"]))} for name, c in colours.items()]
    if neutral:
        clash = [n for n, c in colours.items() if c["fill"].upper() == fill.upper()]
        if clash:
            sys.exit(f"neutral fill {fill} equals the fill of {clash}")
        report.append({"style": "Neutral", "ratio": float(contrast(fill, ep.cfg["both"]["edge"]))})
    return report


def graphic_pairs(graphic_events):
    spans, texts, pairs = graphic_spans(graphic_events), {}, {}
    for line in graphic_events:
        fields = line.split(",", 9)
        body, key = fields[9], fields[4]
        if r"\p1" in body:
            continue
        layer = int(fields[0].split(":", 1)[1])
        if layer >= texts.get(key, (-1, ""))[0]:
            texts[key] = (layer, re.sub(r"\{[^}]*\}", "", body).replace(r"\N", " "))
        fills, edges = re.findall(r"\\1c(&H[0-9A-Fa-f]{8}&)", body), re.findall(r"\\3c(&H[0-9A-Fa-f]{8}&)", body)
        if fills and edges and not re.search(r"\\bord0(?:\\|})", body):
            pairs.update({(key, f, edges[-1]): contrast(f, edges[-1]) for f in fills if f != edges[-1]})
    return spans, texts, pairs


def prepare(ep, rows, weak, neutral, output, duration, fill):
    rows = copy.deepcopy(rows)
    row_errors = check_rows(ep, rows)
    cues, timing_errors = time_cues(rows, duration)
    place(ep, cues)
    if neutral:
        for row in cues:
            if row["id"] in weak:
                row["styles"] = ["Both"] * len(row["styles"])
    styles, dialogue, srt, layout_errors = events(ep, cues)
    if neutral:
        styles += neutral_styles(styles, fill)
        dialogue = restyle(dialogue, weak)
    graphic_styles, graphic_events, graphic_errors = merge(ep, styles, duration)
    graphic_errors += yield_errors(ep, cues, graphic_events)
    dialogue = [line.replace(",,", ",weak,", 1) if line.split(",", 9)[4] in weak else line for line in dialogue]
    output.mkdir(parents=True, exist_ok=True)
    (output / "variant.ass").write_text(script(ep.cfg["size"], styles + graphic_styles, dialogue + graphic_events), encoding="utf-8")
    (output / "variant.srt").write_text(srt, encoding="utf-8")
    with (output / "sheets.tsv").open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, FIELDS, delimiter="\t", extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)
    inventory = list(csv.DictReader((ep.root / ep.cfg["graphics"]["inventory"]).open(encoding="utf-8", newline=""), delimiter="\t", quoting=csv.QUOTE_NONE))
    spans, texts, pairs = graphic_pairs(graphic_events)
    cps = [{"id": r["id"], "cps": len(texts.get(r["id"], (0, r["en"]))[1]) / (spans[r["id"]][1] - spans[r["id"]][0]),
            "start": spans[r["id"]][0], "end": spans[r["id"]][1]} for r in inventory if r["id"] in spans]
    ratios = contrast_report(ep, neutral, fill)
    result = {"delivery_approved": False, "weak_ids": sorted(weak), "cues": len(cues), "row_errors": row_errors, "timing_errors": timing_errors,
              "ass_sha256": digest(output / "variant.ass"), "srt_sha256": digest(output / "variant.srt"),
              "layout_errors": layout_errors, "graphics_errors": graphic_errors, "graphics_inventory_covered": len(spans),
              "graphics_inventory_total": len(inventory), "graphics_events": len(graphic_events),
              "dialogue_yields": ep.cfg["layout"].get("yield_to", {}), "dialogue_cps_pass": sum(r["cps"] <= 20 for r in cues),
              "max_dialogue_cps": max(r["cps"] for r in cues), "graphics_cps_pass": sum(r["cps"] <= 20 for r in cps), "graphics_cps": cps,
              "contrast_threshold": CONTRAST, "dialogue_style_contrast": ratios,
              "graphics_contrast_pairs": [{"id": k[0], "fill": k[1], "edge": k[2], "ratio": float(v)} for k, v in pairs.items()]}
    (output / "gates.json").write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")
    quiet = ("weak_ids", "graphics_cps", "dialogue_style_contrast", "graphics_contrast_pairs")
    print(output.name, json.dumps({k: v for k, v in result.items() if k not in quiet}, ensure_ascii=False))
    print("contrast", [(r["style"], round(r["ratio"], 2)) for r in ratios])


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def decision_errors(rows, decisions):
    errors = []
    for row in rows:
        if row["spk"] == "-":
            continue
        decision = decisions.get(row["id"])
        if decision is None or len(decision) != 3:
            errors.append(f"{row['id']} speaker evidence missing")
        elif decision[1] not in ("C", "S", "M", "W") or not decision[2].strip():
            errors.append(f"{row['id']} invalid speaker evidence")
        elif decision[1] in ("C", "S", "M") and decision[0] != row["spk"]:
            errors.append(f"{row['id']} speaker differs from evidence decision")
    return errors


def main():
    ep = episode()
    names = sys.argv[2:] or ["top-pick", "neutral"]
    cfg = ep.cfg["variants"]
    rows, errors = load(ep)
    if errors:
        sys.exit("\n".join(errors))
    decisions = {r[0]: r[1:] for r in csv.reader(ep.path("speakers/decisions.tsv").open(encoding="utf-8"), delimiter="\t") if len(r) == 4}
    errors = decision_errors(rows, decisions)
    if errors:
        sys.exit("\n".join(errors))
    weak = {r["id"] for r in rows if r["spk"] != "-" and decisions[r["id"]][1] not in ("C", "S", "M")}
    picks_path = ep.root / cfg["picks"]
    picks = {r["id"]: r for r in csv.DictReader(picks_path.open(encoding="utf-8", newline=""), delimiter="\t")}
    codes = {name: value["code"] for name, value in ep.cfg["speakers"].items()}
    missing = sorted(weak - set(picks))
    if missing:
        sys.exit(f"picks lacks weak rows: {missing}")
    sources = [ep.root / "episode.json", ep.path("speakers/decisions.tsv"), picks_path,
               *(ep.root / ep.cfg["graphics"][key] for key in ("ass", "inventory")),
               *sorted(ep.fonts.glob("*.[ot]tf")), *sorted(ep.path("review").glob("part-*.tsv"))]
    before = {str(p): digest(p) for p in sources}
    for row in rows:
        if row["id"] in weak:
            row["spk"] = codes[picks[row["id"]]["speaker"]]
            row["note"] += "; weak scratch-only top pick; unaccepted"
    root = ep.root / cfg["dir"]
    for name in names:
        if name not in ("top-pick", "neutral"):
            sys.exit(f"unknown variant {name}")
        prepare(ep, rows, weak, name == "neutral", root / name, media_duration(ep), cfg.get("neutral_fill", "&H00C0C0C0&"))
    after = {str(p): digest(p) for p in sources}
    if before != after:
        sys.exit("source sheets, decisions or picks changed during the run")
    (root / "source-hashes.json").write_text(json.dumps(after, indent=1), encoding="utf-8")
    print(len(weak), "weak rows;", len(names), "variants")


if __name__ == "__main__":
    main()
