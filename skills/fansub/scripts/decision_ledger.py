"""Speaker evidence ledger: hand decisions + voice scores + caption words -> decisions.tsv, disputed.tsv; writer and release gate.

Files under <episode>/build/speakers/:
  decisions.src   `id code level reason` per kept review row, written by the reviewer (id = sheet row id, code = the sheet spk value: A, `A/C`, `B:A+C`)
  caption_truth.tsv  `id start end speaker similarity first-last words caption asr` (caption-confirmed word runs: the video's own coloured captions)
  <scores>        JSON {row id: {"centroid": {name: cosine}, "classifier": {name: probability}}} for the same rows
Levels: C caption colour (or a correlated repeat of a captioned line); S voice and context agree strongly; M one clear source or
voice signal with consistent context; W weak or conflicting, needs listening. A C row must have caption words of its speaker inside
its span, or a reason citing a caption or repeat; otherwise the command fails. Missing, extra or duplicate rows fail.
  build  -> decisions.tsv (`id code level evidence`; evidence = reason + top-3 centroid + top-3 classifier + caption hits) and
            disputed.tsv (level W rows with JP/EN for a listening pass)
  apply  -> writes decisions.tsv codes into the spk column of review/part-NN.tsv and nothing else; every decision needs a kept row
  check  -> release gate: every kept row has a decision whose code equals its sheet spk, whose level is C, S or M and whose evidence is
            non-empty. W rows are listed and fail unless a candidate policy is explicitly chosen; a model default is not an identity
Scores are model opinions, never listening. Report the level counts and the W list with the output.
usage: uv run --no-project python3 decision_ledger.py <episode_dir> build|apply|check [scores.json]
"""
import json
import sys
from collections import Counter
from pathlib import Path

from fansub_lib import Episode


def load(ep, scores_name):
    folder = ep.build / "speakers"
    code = {name: v["code"] for name, v in ep.cfg["speakers"].items()}
    words = [w for s in json.loads(ep.words.read_text(encoding="utf-8"))["segments"] for w in s["words"] if w["word"].strip()]
    words.sort(key=lambda w: w["start"])
    captions = []
    truth = folder / "caption_truth.tsv"
    for line in (truth.read_text(encoding="utf-8").splitlines() if truth.exists() else []):
        cells = line.split("\t")
        i, j = map(int, cells[5].split("-"))
        captions += [((words[k]["start"] + words[k]["end"]) / 2, code[cells[3]], cells[0]) for k in range(i, j + 1)]
    sheets = sorted((ep.build / "review").glob("part-*.tsv"))
    rows = {}
    for path in sheets:
        for line in path.read_text(encoding="utf-8").splitlines()[1:]:
            cells = line.split("\t")
            if len(cells) > 3 and cells[3] != "-":
                rows[cells[0]] = cells
    return folder, code, captions, sheets, rows


def voices(spk):
    return set(spk.removeprefix("B:").replace("+", "/").split("/"))


def top(d, code):
    return " ".join(f"{code[k]}{round(v * 100)}" for k, v in sorted(d.items(), key=lambda x: -x[1])[:3])


def build(ep, scores_name):
    folder, code, captions, _, rows = load(ep, scores_name)
    scores = json.loads((folder / scores_name).read_text(encoding="utf-8"))
    decided = {}
    for line in (folder / "decisions.src").read_text(encoding="utf-8").splitlines():
        ident, spk, level, why = line.split(" ", 3)
        if ident in decided or level not in "CSMW" or not voices(spk) <= set(code.values()):
            raise SystemExit(f"bad or duplicate decision {ident}")
        decided[ident] = (spk, level, why)
    if set(decided) != set(rows):
        raise SystemExit(f"missing {sorted(set(rows) - set(decided))} extra {sorted(set(decided) - set(rows))}")
    out, weak, unsupported = [], [], []
    for ident, row in rows.items():
        spk, level, why = decided[ident]
        a, b = float(row[1]), float(row[2])
        hits = Counter(s for t, s, _ in captions if a <= t <= b)
        refs = sorted({c for t, s, c in captions if a <= t <= b and s in voices(spk)})
        if level == "C" and not any(hits[v] for v in voices(spk)) and not any(x in why for x in ("caption", "repeats")):
            unsupported.append(ident)
        evidence = f"{why}; voice centroid {top(scores[ident]['centroid'], code)}; classifier {top(scores[ident]['classifier'], code)}"
        if hits:
            evidence += "; caption words " + " ".join(f"{s}{n}" for s, n in sorted(hits.items())) + (f" ({','.join(refs)})" if refs else "")
        out.append(f"{ident}\t{spk}\t{level}\t{evidence}")
        if level == "W":
            weak.append(f"{ident}\t{a:.2f}\t{spk}\t{row[6]}\t{row[7]}\t{evidence}")
    if unsupported:
        raise SystemExit(f"caption level without caption evidence: {unsupported}")
    (folder / "decisions.tsv").write_text("\n".join(out) + "\n", encoding="utf-8")
    (folder / "disputed.tsv").write_text("id\tstart\tspk\tjp\ten\tevidence\n" + "\n".join(weak) + "\n", encoding="utf-8")
    print(len(out), "decisions", dict(Counter(v[1] for v in decided.values())), "speakers", dict(Counter(v[0] for v in decided.values())))


def decisions(folder):
    table = {}
    for line in (folder / "decisions.tsv").read_text(encoding="utf-8").splitlines():
        ident, spk, level, why = line.split("\t", 3)
        if ident in table:
            raise SystemExit(f"duplicate decision {ident}")
        table[ident] = (spk, level, why)
    return table


def apply(ep, scores_name):
    folder, _, _, sheets, _ = load(ep, scores_name)
    table, used, out = decisions(folder), set(), {}
    for path in sheets:
        lines = [line.split("\t") for line in path.read_text(encoding="utf-8").split("\n")]
        for cells in lines[1:]:
            if len(cells) > 3 and cells[3] != "-":
                if cells[0] not in table:
                    raise SystemExit(f"no decision for {cells[0]}")
                cells[3] = table[cells[0]][0]
                used.add(cells[0])
        out[path] = "\n".join("\t".join(c) for c in lines)
    if set(table) - used:
        raise SystemExit(f"decisions without a kept row: {sorted(set(table) - used)}")
    for path, text in out.items():
        path.write_text(text, encoding="utf-8")
    print(len(used), "spk cells written")


def check(ep, scores_name):
    folder, _, _, _, rows = load(ep, scores_name)
    table = decisions(folder)
    errors = []
    for ident, cells in rows.items():
        decision = table.get(ident)
        if decision is None:
            errors.append(f"{ident} speaker evidence missing")
        elif decision[0] != cells[3]:
            errors.append(f"{ident} speaker differs from evidence decision")
        elif decision[1] not in ("C", "S", "M") or not decision[2].strip():
            errors.append(f"{ident} unresolved speaker: level {decision[1]}")
    if errors:
        sys.exit("\n".join(errors) + f"\nSPEAKER EVIDENCE GATE FAILED: {len(errors)} of {len(rows)} rows")
    print(f"SPEAKER EVIDENCE GATE PASSED: {len(rows)}/{len(rows)} rows C/S/M")


def main():
    if len(sys.argv) < 3 or sys.argv[2] not in ("build", "apply", "check"):
        sys.exit(__doc__)
    ep = Episode(sys.argv[1])
    scores = sys.argv[3] if len(sys.argv) > 3 else "rows.tsv.scores.json"
    {"build": build, "apply": apply, "check": check}[sys.argv[2]](ep, scores)


if __name__ == "__main__":
    main()
