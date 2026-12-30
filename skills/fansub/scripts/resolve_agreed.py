"""Open units whose words two model families agree on -> <episode>/build/resolve/third.tsv (anime-whisper counts as Whisper).

Mixture: two families (Whisper, Parakeet, ReazonSpeech, Qwen3-ASR) give the same words in the tight span decode, and no
nearby cue of any speaker already carries them.
Separated: on a channel whose voice-model speaker has no cue on that span, Parakeet's words inside the span also
appear in Qwen's transcript of that channel and differ from every overlapping cue; the unit then takes that channel
and its speaker (written to build/units.json). Rows list the agreed Japanese for translation only.
usage: run.sh resolve_agreed.py <episode_dir>
"""
import csv
import json

from fansub_lib import episode_from_argv, norm
from resolve_evidence import FILLER, candidates, load_evidence, stem_text, support

ep = episode_from_argv()
evidence = load_evidence(ep)
units = ep.read("units.json")
label = {(u["ids"][0] if len(u["ids"]) == 1 else f"{u['ids'][0]}-{u['ids'][-1][1:]}"): u for u in units}
cues = json.loads((ep.root / "cues.json").read_text(encoding="utf-8"))["cues"]
with ep.path("unresolved.tsv").open(encoding="utf-8") as f:
    open_ids = [r["id"] for r in csv.DictReader(f, delimiter="\t", quoting=csv.QUOTE_NONE)]


def usable(text):
    return len(norm(text)) >= 1 and not any(f in text for f in FILLER)


rows, taken, counts = ["id\ttime\tdur\tspk\tsource\tjapanese\tother\tcues_around"], [], {"mix": 0, "stem": 0}
for key in sorted(open_ids, key=lambda k: label[k]["start"]):
    u = label[key]
    a, b = u["start"], u["end"]
    near = [x for x in cues if x["start"] < b + 1.2 and a - 1.2 < x["end"]]
    on_span = [x for x in cues + taken if x["start"] < b - 0.2 and a + 0.2 < x["end"]]
    busy = {x["speaker"] for x in on_span}
    chosen = None
    for c in sorted(evidence["stems"], key=lambda c: c["channel"]):
        if not (c["start"] <= a + 0.3 and b - 0.3 <= c["end"]) or c["speaker"] in busy:
            continue
        text = stem_text(c, a, b)
        heard = c["qwen"] + "/" + evidence["anime"].get(f"stem/{c['region']}:{c['channel']}", "")
        if usable(text) and any(norm(text) in norm(t) for t in heard.split("/")) and not any(norm(text) in norm(x["source"]) for x in near):
            chosen = ("stem", text, c["speaker"], [c["region"], c["channel"]])
            break
    if not chosen and u["speaker"] not in busy:
        found = candidates(evidence, key, {**u, "channel": None})
        for k in ("qwen", "parakeet", "anime", "large"):
            text = found[k].rstrip("。！？!?、 ")
            if usable(text) and len(support(text, {**dict.fromkeys(found, ""), **{n: found[n] for n in ("large", "turbo", "gap", "parakeet", "reazon", "qwen", "anime")}})) >= 2 \
                    and not any(norm(text) in norm(x["source"]) for x in near + taken if x["start"] < b + 1.2 and a - 1.2 < x["end"]):
                chosen = ("mix", text, u["speaker"], None)
                break
    if not chosen:
        continue
    source, text, speaker, channel = chosen
    u["speaker"] = speaker
    if channel:
        u["channel"] = channel
    taken.append({"speaker": speaker, "start": a, "end": b, "source": text})
    counts[source] += 1
    found = candidates(evidence, key, u)
    rows.append("\t".join([key, f"{a:.2f}", f"{b - a:.2f}", ep.code[speaker], source, text,
                           " | ".join(f"{n}:{found[n]}" for n in ("large", "anime", "parakeet", "qwen", "reazon") if found[n]),
                           " / ".join(f"{x['id']}[{ep.code[x['speaker']]} {x['start']:.1f}-{x['end']:.1f}] {x['source']}" for x in near)]))
ep.write("units.json", units)
ep.path("resolve").mkdir(exist_ok=True)
(ep.path("resolve") / "third.tsv").write_text("\n".join(rows) + "\n", encoding="utf-8")
print("agreed", counts, "of open", len(open_ids))
