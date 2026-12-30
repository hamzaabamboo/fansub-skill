"""Add uncued ledger spans without any review unit as review units and speaker-vote rows.

`add` appends them to build/units.json (id N####, source row in `ledger`, no text) and build/rows_spk.tsv, and opens each
as `? ...` in build/curated/part-untracked.txt (run vote_speakers.py --keep-unchanged next). A ledger row is untracked
when it lists no unresolved unit, no dropped unit overlaps it and no earlier N unit was made for its span. `fill` writes
the ensemble speaker into the N units only, never one that has a cue on the same span.
usage: run.sh ledger_units.py <episode_dir> add|fill
"""
import csv
import json
import sys

from fansub_lib import episode_from_argv

ep = episode_from_argv()
units = ep.read("units.json")


def table(name):
    with ep.path(name).open(encoding="utf-8") as f:
        return list(csv.DictReader(f, delimiter="\t", quoting=csv.QUOTE_NONE))


cues = json.loads((ep.root / "cues.json").read_text(encoding="utf-8"))["cues"]
if sys.argv[2] == "add":
    label = {(u["ids"][0] if len(u["ids"]) == 1 else f"{u['ids'][0]}-{u['ids'][-1][1:]}"): u for u in units}
    gone = [label[k.split("+")[0]] for k, _ in ep.read("curated_report.json")["dropped"] if k.split("+")[0] in label]
    made = [u for u in units if u["ids"][0].startswith("N")]
    new = [r for r in table("ledger.tsv") if not r["unresolved"]
           and not any(u["start"] < float(r["end"]) and float(r["start"]) < u["end"] for u in gone)
           and not any(abs(u["start"] - float(r["start"])) < 0.05 and abs(u["end"] - float(r["end"])) < 0.05 for u in made)]
    added = [{"ids": [f"N{n:04d}"], "start": float(r["start"]), "end": float(r["end"]), "speaker": ep.speakers[0], "weak": True,
              "overlap": r["kind"] == "second_voice", "jp": "", "alt": "", "ledger": r["id"]} for n, r in enumerate(new, len(made) + 1)]
    units += added
    lines = ep.path("rows_spk.tsv").read_text(encoding="utf-8").splitlines()
    lines += [f"{u['ids'][0]}\t{u['start']:.2f}\t{u['end']:.2f}\tledger" for u in added]
    ep.path("rows_spk.tsv").write_text("\n".join(lines) + "\n", encoding="utf-8")
    path = ep.path("curated") / "part-untracked.txt"
    held = path.read_text(encoding="utf-8") if path.exists() else ""
    path.write_text(held + "".join(f"{u['ids'][0]} ? untracked ledger span {u['ledger']}, no review decode\n" for u in added), encoding="utf-8")
    print("added", len(added))
else:
    vote = {r["id"]: r for r in table("rows_vote.tsv")}
    made = [u for u in units if u["ids"][0].startswith("N")]
    for u in made:
        v = vote[u["ids"][0]]
        busy = {c["speaker"] for c in cues if c["start"] < u["end"] - 0.05 and u["start"] + 0.05 < c["end"]}
        ranks = {n: int(x) for n, x in (item.split(":") for item in v["rank_sums"].split())}
        free = [n for n in ranks if n not in busy] or list(ranks)
        u["speaker"] = v["speaker"] if v["speaker"] in free else min(free, key=ranks.get)
        u["weak"] = v["votes"] != "3/3"
    print("filled", len(made))
ep.write("units.json", units)
