"""Review sheets from build/turns.tsv, gap_asr.json and rows_vote.tsv -> <episode>/build/review/part-NN.txt.

The speaker is the three-model ensemble pick (vote_speakers.py). A recovered gap row never takes the voice of a turn it
overlaps; the next ensemble rank is used. Consecutive turns of one speaker closer than JOIN_GAP s are shown as one
unit up to JOIN_CHARS. Gap rows appear only with usable second-pass text: not a stock filler, log probability above the floor, long enough, and
not already contained in an overlapping turn; `~` marks a low speech probability, unreliable on short clips.
--gap-rows appends the usable gaps to rows_spk.tsv so vote_speakers.py can score them. build/units.json
keeps every unit's ids, span, speaker, vote agreement and Japanese for curated_turns.py.
Row: ids m:ss.s dur CODE[*] [+] jp [|| turbo]; `*` = models not unanimous, `+` = another voice active.
usage: run.sh turn_sheet.py <episode_dir> [minutes_per_part | --gap-rows]
"""
import csv
import sys

from fansub_lib import episode_from_argv, norm

JOIN_GAP = 0.35
JOIN_CHARS = 34
NO_SPEECH = 0.6
GAP_MIN = 0.25
LOGPROB = -1.1
FILLER = ("ご視聴", "チャンネル登録", "字幕")

ep = episode_from_argv()


def usable(g):
    return bool(norm(g["text"])) and not any(f in g["text"] for f in FILLER) and g["avg_logprob"] >= LOGPROB and g["end"] - g["start"] - 0.3 >= GAP_MIN


if "--gap-rows" in sys.argv:
    head = ep.path("rows_spk.tsv").read_text(encoding="utf-8").splitlines()
    rows = [r for r in head if not r.startswith("G")]
    rows += [f"{g['id']}\t{g['start'] + 0.15:.2f}\t{g['end'] - 0.15:.2f}\tgap" for g in ep.read("gap_asr.json")["rows"] if usable(g)]
    ep.path("rows_spk.tsv").write_text("\n".join(rows) + "\n", encoding="utf-8")
    sys.exit(print(f"rows_spk.tsv {len(rows) - 1} rows"))
part_s = 60 * float(sys.argv[2]) if len(sys.argv) > 2 else 300


def table(name):
    with ep.path(name).open(encoding="utf-8") as f:
        return list(csv.DictReader(f, delimiter="\t", quoting=csv.QUOTE_NONE))


turns = table("turns.tsv")
vote = {r["id"]: r for r in table("rows_vote.tsv")}
code = ep.code
units = []
for t in turns:
    v = vote[t["id"]]
    u = {"ids": [t["id"]], "start": float(t["start"]), "end": float(t["end"]), "speaker": v["speaker"], "weak": v["votes"] != "3/3",
         "overlap": bool(t["overlap"]), "jp": t["jp"], "alt": t["alt"]}
    p = units[-1] if units else None
    if (p and p["speaker"] == u["speaker"] and u["start"] - p["end"] < JOIN_GAP and len(p["jp"]) + len(u["jp"]) <= JOIN_CHARS
            and not p["jp"].endswith(("。", "？", "！", "?", "!"))):
        p["ids"] += u["ids"]
        p.update(end=u["end"], weak=p["weak"] and u["weak"], overlap=p["overlap"] or u["overlap"], jp=p["jp"] + u["jp"], alt=p["alt"] + u["alt"])
    else:
        units.append(u)
kept = dropped = 0
for g in ep.read("gap_asr.json")["rows"]:
    text, v = g["text"], vote.get(g["id"])
    a, b = g["start"] + 0.15, g["end"] - 0.15
    near = [t for t in turns if float(t["start"]) < b + 0.3 and a - 0.3 < float(t["end"])]
    if (not v or not usable(g)
            or not norm(text) or norm(text) in norm("".join(t["jp"] for t in near))):
        dropped += 1
        continue
    busy = {vote[t["id"]]["speaker"] for t in turns if float(t["start"]) < b - 0.05 and a + 0.05 < float(t["end"])}
    ranks = {n: int(x) for n, x in (item.split(":") for item in v["rank_sums"].split())}
    free = [n for n in ranks if n not in busy] or list(ranks)
    speaker = v["speaker"] if v["speaker"] in free else min(free, key=ranks.get)
    kept += 1
    units.append({"ids": [g["id"]], "start": a, "end": b, "speaker": speaker, "weak": v["votes"] != "3/3", "overlap": bool(busy), "jp": text, "alt": "", "doubt": g["no_speech_prob"] > NO_SPEECH})
units.sort(key=lambda u: (u["start"], u["end"]))
ep.write("units.json", units)
review = ep.path("review")
review.mkdir(exist_ok=True)
for stale in review.glob("part-*.txt"):
    stale.unlink()
parts = {}
for u in units:
    second = "" if not u["alt"] or norm(u["alt"]) == norm(u["jp"]) else f" || {u['alt']}"
    ids = u["ids"][0] if len(u["ids"]) == 1 else f"{u['ids'][0]}-{u['ids'][-1][1:]}"
    a = u["start"]
    parts.setdefault(int((a - units[0]["start"]) // part_s), []).append(
        f"{ids} {int(a // 60)}:{a % 60:04.1f} {u['end'] - a:.1f} {code[u['speaker']]}{'*' if u['weak'] else ''}{'~' if u.get('doubt') else ''}{' +' if u['overlap'] else ''} {u['jp']}{second}")
for n, k in enumerate(sorted(parts), 1):
    (review / f"part-{n:02d}.txt").write_text("\n".join(parts[k]) + "\n", encoding="utf-8")
print(f"units {len(units)} from turns {len(turns)} + gaps kept {kept} (dropped {dropped}); parts {len(parts)}")
