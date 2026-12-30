"""Validate reviewer resolutions (build/resolved/chunk-*.txt) and merge the accepted ones into build/curated.

Lines: `<id> English | Japanese`, `<id> x duplicate <cue id> reason`, `<id> x nonlexical reason`, `<id> ? reason`.
A text line is accepted only when its Japanese is supported by two independent model families (resolve_evidence.py),
the English is at most 84 characters without an em dash, and the unit's speaker has no other cue on that span.
`x duplicate` needs an existing cue carrying matching words whose span contains this span (+- INSIDE s), and is refused
when that cue is another speaker while diarization hears two voices on the span (a possible real second voice); `x nonlexical` needs no two-family support for any
candidate. Everything else stays unresolved. Writes build/resolve_report.json. usage: run.sh resolve_apply.py <episode_dir>
"""
import json
from collections import Counter

import numpy as np

from fansub_lib import episode_from_argv
from resolve_evidence import candidates, load_evidence, matches, support

SECOND_VOICE = 0.3
INSIDE = 0.3

ep = episode_from_argv()
evidence = load_evidence(ep)
units = {(u["ids"][0] if len(u["ids"]) == 1 else f"{u['ids'][0]}-{u['ids'][-1][1:]}"): u for u in ep.read("units.json")}
cues = json.loads((ep.root / "cues.json").read_text(encoding="utf-8"))["cues"]
curated = {p: p.read_text(encoding="utf-8").splitlines() for p in sorted(ep.path("curated").glob("part-*.txt")) if p.name != "part-ledger.txt"}
pending = {line.split(" ", 1)[0]: (p, n) for p, lines in curated.items() for n, line in enumerate(lines) if line.split(" ")[1:2] == ["?"]}
ledger_path = ep.path("curated") / "part-ledger.txt"
ledger = dict(line.split(" ", 1) for line in ledger_path.read_text(encoding="utf-8").splitlines()) if ledger_path.exists() else {}
open_ids = set(pending) | {k for k, u in units.items() if k.startswith("L") and ledger.get(k, "?").startswith("?")} | \
    {k for k, u in units.items() if u.get("doubt") and not any(line.split(" ")[0] == k for lines in curated.values() for line in lines) and ledger.get(k, "?").startswith("?")}
proposals = {}
for path in sorted(ep.path("resolved").glob("chunk-*.txt")):
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.strip():
            key, _, rest = line.strip().partition(" ")
            proposals[key] = rest
diar = np.load(ep.path("diar_probs.npz"))
heard, offset, hop = (diar["probs"] > 0.5).sum(axis=1), float(diar["offset"]), float(diar["hop"])


def voices_overlap(a, b):
    span = heard[int((a - offset) / hop):int(np.ceil((b - offset) / hop))]
    return len(span) > 0 and (span >= 2).mean() > SECOND_VOICE


accepted, rejected, counts = {}, {}, Counter()
taken = [(c["start"], c["end"], v) for c in cues for v in c.get("voices") or [c["speaker"]]]
for key in sorted((k for k in proposals if k in units), key=lambda k: units[k]["start"]):
    rest, u = proposals[key], units[key]
    if key not in open_ids:
        rejected[key] = "not an open unit"
        continue
    found = candidates(evidence, key, u)
    if rest.startswith("?"):
        counts["left_unresolved"] += 1
        continue
    if rest.startswith("x "):
        words = rest.split()
        if words[1] == "duplicate":
            carrier = next((c for c in cues if c["id"] == words[2] and c["start"] < u["end"] + 1.5 and u["start"] - 1.5 < c["end"]), None)
            ok = carrier and any(matches(t, carrier["source"]) for t in found.values() if t)
            if ok and not (carrier["start"] - INSIDE <= u["start"] and u["end"] <= carrier["end"] + INSIDE):
                rejected[key] = "duplicate span reaches outside the carrier cue"
                continue
            if ok and carrier["speaker"] != u["speaker"] and voices_overlap(u["start"], u["end"]):
                rejected[key] = "duplicate words on a second voice, needs separated audio"
                continue
        else:
            ok = words[1] == "nonlexical" and not any(len(support(t, found)) >= 2 for t in found.values() if t)
        if ok:
            accepted[key] = rest
            counts[words[1]] += 1
        else:
            rejected[key] = f"unsupported {words[1]}"
        continue
    english, _, japanese = (x.strip() for x in rest.partition("|"))
    families = support(japanese, found)
    clash = any(v == u["speaker"] and a < u["end"] - 0.2 and u["start"] + 0.2 < b for a, b, v in taken)
    problem = ("no Japanese" if not japanese else f"support only {families}" if len(families) < 2 else "English length or dash" if not english or len(english) > 84 or "—" in english or english.startswith(":")
               else "speaker already has a cue here" if clash else None)
    if problem:
        rejected[key] = problem
        continue
    accepted[key] = f"{english} | {japanese}"
    taken.append((u["start"], u["end"], u["speaker"]))
    counts["resolved"] += 1
for key, rest in accepted.items():
    if key in pending:
        p, n = pending[key]
        curated[p][n] = f"{key} {rest}"
    else:
        ledger[key] = rest
merged = {name for lines in curated.values() for line in lines for name in line.split(" ", 1)[0].split("+")}
for key, u in units.items():
    if key.startswith("L") and key not in merged:
        ledger.setdefault(key, "? no cue on diarized speech")
for p, lines in curated.items():
    p.write_text("\n".join(lines) + "\n", encoding="utf-8")
ledger_path.write_text("".join(f"{k} {v}\n" for k, v in sorted(ledger.items())), encoding="utf-8")
ep.write("resolve_report.json", {"counts": counts, "open_before": len(open_ids), "proposals": len(proposals), "rejected": rejected})
print(dict(counts), "open before", len(open_ids), "proposals", len(proposals), "rejected", len(rejected), Counter(v.split("[")[0] for v in rejected.values()).most_common(6))
