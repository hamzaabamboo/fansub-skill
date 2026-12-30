"""Evidence rows for unresolved units and uncued ledger spans -> build/resolve/chunk-N.tsv.

Candidates per span: the Whisper family (large-v3, turbo, gap decode), NVIDIA Parakeet-ja and the ReazonSpeech
zipformer (tight and context windows), the ensemble speaker, overlap flag, and the cues around it.
usage: run.sh resolve_table.py <episode_dir> <chunks>
"""
import csv
import json
import sys

from fansub_lib import episode_from_argv
from resolve_evidence import candidates, load_evidence

ep = episode_from_argv()
chunks = int(sys.argv[2])
evidence = load_evidence(ep)
units = {(u["ids"][0] if len(u["ids"]) == 1 else f"{u['ids'][0]}-{u['ids'][-1][1:]}"): u for u in ep.read("units.json")}
with ep.path("unresolved.tsv").open(encoding="utf-8") as f:
    reasons = {r["id"]: r["reason"] for r in csv.DictReader(f, delimiter="\t", quoting=csv.QUOTE_NONE)}
cues = json.loads((ep.root / "cues.json").read_text(encoding="utf-8"))["cues"]
rows = ["id\ttime\tdur\tspk\toverlap\treason\twhisper_large\twhisper_turbo\twhisper_gap\tparakeet\tparakeet_ctx\treazon\treazon_ctx\tcues_around"]
for key in sorted(reasons, key=lambda k: units[k]["start"]):
    u = units[key]
    c = candidates(evidence, key, u)
    a, b = u["start"], u["end"]
    near = " / ".join(f"{x['id']}[{ep.code[x['speaker']]} {x['start']:.1f}-{x['end']:.1f}] {x['source']}" for x in cues if x["start"] < b + 1.2 and a - 1.2 < x["end"])
    rows.append("\t".join([key, f"{a:.2f}", f"{b - a:.2f}", ep.code[u["speaker"]] + ("*" if u["weak"] else ""), "1" if u["overlap"] else "0", reasons[key],
                           c["large"], c["turbo"], c["gap"], c["parakeet"], c["parakeet_ctx"], c["reazon"], c["reazon_ctx"], near]))
out = ep.path("resolve")
out.mkdir(exist_ok=True)
body = rows[1:]
size = -(-len(body) // chunks)
for n in range(chunks):
    (out / f"chunk-{n + 1}.tsv").write_text("\n".join([rows[0], *body[n * size:(n + 1) * size]]) + "\n", encoding="utf-8")
print(len(body), "rows in", chunks, "chunks")
