"""Split the cues worth a context check (status `tie`, or `assigned` without every model agreeing, or flagged `mixed`) into disjoint review files <episode>/build/speaker_review/part-NN.tsv.

Each row: exact audio window, every model pick, margin and per-speaker score, the line, and its neighbours. Needs cues.json and
build/rows_vote.tsv. Also writes conflicts.tsv: context decisions that differ from the ensemble speaker, plus any ids
given, with all model scores. usage: review_packets.py <episode_dir> [rows_per_file [id...]]
"""
import csv
import json
import sys

from fansub_lib import episode_from_argv

ep = episode_from_argv()
size = int(sys.argv[2]) if len(sys.argv) > 2 else 40
ids = set(sys.argv[3:])
with ep.path("rows_vote.tsv").open(encoding="utf-8") as f:
    vote = {r["id"]: r for r in csv.DictReader(f, delimiter="\t")}
cues = json.loads((ep.root / "cues.json").read_text(encoding="utf-8"))["cues"]


scores = [k for k in next(iter(vote.values())) if k in ("votes", "rank_sums") or k.startswith(("pick", "margin", "score"))]


def line(i):
    return f"{cues[i]['speaker']}: {cues[i]['source']}" if 0 <= i < len(cues) else ""


rows = []
for i, c in enumerate(cues):
    v = vote.get(c["id"])
    agree, total = v["votes"].split("/") if v and v["votes"] else ("", "")
    if c["speaker_status"] == "tie" or c["speaker_status"] == "assigned" and (agree != total or "mixed" in v["flags"]):
        rows.append([c["id"], v["start"], v["end"], c["speaker_status"], *(v[k] for k in scores), v["flags"], c["source"], c["target"], line(i - 1), line(i + 1)])
out = ep.path("speaker_review")
out.mkdir(exist_ok=True)
for stale in out.glob("part-*.tsv"):
    stale.unlink()
head = "\t".join(["id", "start", "end", "status", *scores, "flags", "jp", "en", "previous", "next"])
parts = [rows[i:i + size] for i in range(0, len(rows), size)]
for n, part in enumerate(parts, 1):
    (out / f"part-{n:02d}.tsv").write_text("\n".join([head, *("\t".join(r) for r in part)]) + "\n", encoding="utf-8")
decided = {c["id"]: "+".join(c.get("voices", [c["speaker"]])) for c in cues if c["speaker_status"] in ("self_id", "user_confirmed")}
conflicts = [i for i, v in vote.items() if i in ids or i in decided and v["speaker"] not in decided[i].split("+")]
head = "\t".join(["id", "decided", "ensemble", *scores, "flags"])
(out / "conflicts.tsv").write_text("\n".join([head, *("\t".join([i, decided.get(i, ""), vote[i]["speaker"], *(vote[i][k] for k in scores), vote[i]["flags"]]) for i in conflicts)]) + "\n", encoding="utf-8")
against = [i for i in decided if i in vote and not any(vote[i][k] in decided[i].split("+") for k in scores if k.startswith("pick"))]
print(ep.root.name, len(rows), "cues in", len(parts), "files;", len(conflicts), "rows in conflicts.tsv; decisions against every model:", len(against), against)
