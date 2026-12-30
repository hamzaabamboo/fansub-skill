"""Neutral before/after table of every context decision -> <episode>/build/speaker_review/label_audit.tsv.

Compares build/speaker_review/cues_before_label_fix.json with cues.json for each cue in decisions*.tsv or
identities.tsv, next to the model picks and per-speaker scores in build/rows_vote.tsv. Reads only.
usage: speaker_audit.py <episode_dir>
"""
import csv
import json
from collections import Counter

from fansub_lib import episode_from_argv

ep = episode_from_argv()
review = ep.path("speaker_review")


def read(path):
    with path.open(encoding="utf-8") as f:
        return {r["id"]: r for r in csv.DictReader(f, delimiter="\t", quoting=csv.QUOTE_NONE)}


def cues(path):
    return {c["id"]: c for c in json.loads(path.read_text(encoding="utf-8"))["cues"]}


vote = read(ep.path("rows_vote.tsv"))
before, after = cues(review / "cues_before_label_fix.json"), cues(ep.root / "cues.json")
decisions = {k: v for path in sorted(review.glob("decisions*.tsv")) for k, v in read(path).items()}
identities = read(review / "identities.tsv")
scores = [k for k in next(iter(vote.values())) if k == "votes" or k.startswith(("pick", "margin", "score"))]
rows, counts = [], Counter()
for key in sorted(decisions.keys() | identities.keys(), key=lambda k: after[k]["start"]):
    old, new, model = before[key]["speaker"], after[key]["speaker"], vote[key]["speaker"]
    if key in identities:
        basis = f"{identities[key]['basis']}: {identities[key]['quote']}"
        action = "identity_kept" if old == new else "identity_applied"
    else:
        basis = "model ensemble; context decision not applied"
        action = "unchanged" if old == new else "override_removed"
    counts[action] += 1
    rows.append([key, f"{after[key]['start']:.2f}", after[key]["source"], decisions.get(key, {}).get("speaker", ""), model, old, new, action, basis,
                 decisions.get(key, {}).get("evidence", ""), *(vote[key][k] for k in scores)])
head = ["id", "start", "jp", "decision", "ensemble", "before", "after", "action", "basis", "old_evidence", *scores]
(review / "label_audit.tsv").write_text("\n".join("\t".join(r) for r in [head, *rows]) + "\n", encoding="utf-8")
changed = sum(before[k]["speaker"] != c["speaker"] for k, c in after.items() if k in before)
print(ep.root.name, len(rows), "audited", dict(counts), "| labels changed across all cues:", changed)
