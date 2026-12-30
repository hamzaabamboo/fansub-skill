"""Reviewed unit lines -> <episode>/cues.json.

Reads build/units.json (turn_sheet.py) and build/curated/*.txt. One line per cue:
`<ids> [:CODES] English [| Japanese]`, `<ids> ? reason` (unresolved) or `<ids> x reason` (evidenced non-speech). <ids> is a unit label as printed on its sheet row
(`T0005`, `T0005-0007`, `G0012`) or several joined with `+`; `a`/`b` suffixes (`T0005a`, `T0005b`) split one unit into
consecutive cues, each then needing Japanese. :CODES replaces the ensemble speaker (several codes = those voices
together). Every unit starting inside `cut` must appear exactly once; an unlisted low-speech-probability gap unit is unresolved. Split cues take their boundary from the
whisper word where the first part's Japanese ends. build/identities.tsv (ids, codes, evidence) lists every override.
Unresolved units never become cues: build/unresolved.tsv keeps their span, raw large-v3, turbo and gap-decode text,
ensemble speaker candidates and overlap evidence.
usage: run.sh curated_turns.py <episode_dir> [--partial]
"""
import re
import sys
from collections import Counter

from fansub_lib import apply_glossary, episode_from_argv, norm

ep = episode_from_argv()
partial = "--partial" in sys.argv
units = ep.read("units.json")
label = {(u["ids"][0] if len(u["ids"]) == 1 else f"{u['ids'][0]}-{u['ids'][-1][1:]}"): u for u in units}
words = [w for s in ep.read("whisper_words.json")["segments"] for w in s["words"]]
speaker_of = {v: k for k, v in ep.code.items()}
EDGE_OVERLAP = 0.1
cut = ep.cfg["cut"]


def split_point(u, head):
    inside = [w for w in words if u["start"] - 0.05 <= w["start"] < u["end"]]
    want, seen = len(norm(head)), 0
    for i, w in enumerate(inside[:-1]):
        seen += len(norm(w["word"]))
        if seen >= want:
            return max(u["start"] + 0.1, w["end"]), inside[i + 1]["start"]
    share = u["start"] + (u["end"] - u["start"]) * min(0.9, want / max(1, len(norm(u["jp"]))))
    return share, share


cues, used, dropped, overrides, splits, errors, unresolved = [], Counter(), [], [], {}, [], []
for path in sorted(ep.path("curated").glob("*.txt")):
    for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip():
            continue
        where = f"{path.name}:{n}"
        ids, _, rest = line.strip().partition(" ")
        names = ids.split("+")
        suffix = re.fullmatch(r"(.*\d)([a-f])", ids)
        if suffix:
            names = [suffix[1]]
        missing = [i for i in names if i not in label]
        if missing:
            errors.append(f"{where}: unknown unit {missing}")
            continue
        group = [label[i] for i in names]
        if rest == "?" or rest.startswith("? "):
            unresolved.extend((i, label[i], rest[2:]) for i in names)
            used.update(names)
            continue
        if rest == "x" or rest.startswith("x "):
            dropped.append((ids, rest[2:]))
            used.update(names)
            continue
        voices = None
        if rest.startswith(":"):
            codes, _, rest = rest.partition(" ")
            voices = [speaker_of[c] for c in codes[1:]]
        en, _, jp = (x.strip() for x in rest.partition("|"))
        if not en:
            errors.append(f"{where}: no English")
            continue
        if voices is None:
            picks = list(dict.fromkeys(u["speaker"] for u in group))
            if len(picks) > 1:
                errors.append(f"{where}: joined units differ in speaker {picks}; give :CODES")
                continue
            voices = picks
        else:
            overrides.append((ids, "".join(ep.code[v] for v in voices), "reviewed override"))
        cue = {"id": ids, "start": min(u["start"] for u in group), "end": max(u["end"] for u in group), "role": "main", "bounds": "reviewed",
               "speaker": voices[0] if len(voices) == 1 else "Both", "source": apply_glossary(jp or "".join(u["jp"] for u in group), ep.glossary),
               "target": en, "speaker_status": "override" if overrides and overrides[-1][0] == ids else "weak" if any(u["weak"] for u in group) else "assigned",
               "overlap": any(u["overlap"] for u in group)}
        if len(voices) > 1:
            cue["voices"] = voices
        if suffix:
            if not jp:
                errors.append(f"{where}: split cue needs Japanese")
            splits.setdefault(names[0], []).append((suffix[2], cue))
            used[names[0]] += suffix[2] == "a"
        else:
            used.update(names)
        cues.append(cue)
for name, parts in splits.items():
    u, order = label[name], [c for _, c in sorted(parts, key=lambda p: p[0])]
    head, at = "", u["start"]
    for first, second in zip(order, order[1:]):
        head += first["source"]
        first["start"] = at
        first["end"], at = split_point(u, head)
        second["start"] = at
    order[-1]["end"] = u["end"]
for k, u in label.items():
    if not used[k] and u.get("doubt"):
        unresolved.append((k, u, "low speech probability short decode"))
        used[k] += 1
errors += [f"{k} listed {n} times" for k, n in used.items() if n > 1]
missing = [k for k, u in label.items() if not used[k] and cut["in"] <= u["start"] < cut["out"]]
if missing and not partial:
    errors.append(f"{len(missing)} units not reviewed: {missing[:20]}")
if errors:
    sys.exit("\n".join(errors[:60]) + f"\n{len(errors)} errors")
cues.sort(key=lambda c: (c["start"], c["end"]))
last = {}
for c in cues:
    prior = last.get(c["speaker"])
    if prior and 0 < prior["end"] - c["start"] <= EDGE_OVERLAP:
        prior["end"] = c["start"]
    last[c["speaker"]] = c
(ep.root / "cues.json").write_text(__import__("json").dumps({"source": "build/curated + units.json", "cues": cues}, ensure_ascii=False, indent=1), encoding="utf-8")
ep.path("identities.tsv").write_text("\n".join(["ids\tcodes\tevidence", *("\t".join(o) for o in overrides)]) + "\n", encoding="utf-8")
votes = {}
for line in ep.path("rows_vote.tsv").read_text(encoding="utf-8").splitlines()[1:]:
    f = line.split("\t")
    votes[f[0]] = f
gap_text = {g["id"]: g["text"] for g in ep.read("gap_asr.json")["rows"]}
transcripts = {name: [w for s in ep.read(f"whisper_{name}.json")["segments"] for w in s["words"]] for name in ("large", "turbo")}


def raw(name, a, b):
    return "".join(w["word"] for w in transcripts[name] if a - 0.3 <= (w["start"] + w["end"]) / 2 <= b + 0.3)


rows = ["id\tstart\tend\toverlap\treason\tlarge\tturbo\tgap\tspeaker\tvotes\trank_sums"]
for key, u, reason in sorted(unresolved, key=lambda r: r[1]["start"]):
    v = [votes[i] for i in u["ids"] if i in votes]
    gaps = " ".join(gap_text[i] for i in u["ids"] if i in gap_text)
    rows.append(f"{key}\t{u['start']:.2f}\t{u['end']:.2f}\t{int(u['overlap'])}\t{reason}\t{raw('large', u['start'], u['end'])}\t"
                f"{raw('turbo', u['start'], u['end'])}\t{gaps}\t{u['speaker']}\t{' '.join(r[5] for r in v)}\t{' | '.join(r[6] for r in v)}")
ep.path("unresolved.tsv").write_text("\n".join(rows) + "\n", encoding="utf-8")
ep.write("curated_report.json", {"cues": len(cues), "dropped": dropped, "unreviewed": missing, "unresolved": len(unresolved), "overrides": len(overrides),
                                 "speakers": Counter(c["speaker"] for c in cues), "status": Counter(c["speaker_status"] for c in cues),
                                 "en_over_84": [c["id"] for c in cues if len(c["target"]) > 84]})
print(f"cues {len(cues)} dropped {len(dropped)} unresolved {len(unresolved)} unreviewed {len(missing)} overrides {len(overrides)} over84 {sum(len(c['target']) > 84 for c in cues)}")
