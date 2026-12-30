"""Where a speech caption already carries the spoken words -> dialogue_yield.tsv (candidates for `layout.yield_to`).

For every tracked instance of a kind with `speech: true`: match its Japanese against the ASR words within +-2 s of its span
(kana/width normalised, `asr_glossary` applied). similarity >= 0.75 -> yield, >= 0.45 -> review, else unmatched. Reviewed dialogue rows
(build/review/part-*.tsv, spk != "-") overlapping the matched speech are listed beside it. Output columns: telop_id telop_start telop_end
speaker verdict similarity speech_start speech_end telop_jp asr_jp telop_en dialogue_ids dialogue_spk dialogue_en.
A verdict is a suggestion: `yield_to` is decided by comparing meanings, and sehasu_dialogue/build_ass.py rejects a yield whose graphic
does not cover the whole cue.
usage: uv run --no-project --with numpy --with fonttools python3 sehasu_graphics/yields.py <episode_dir>
"""
import sys
from difflib import SequenceMatcher

import _bootstrap
from config import Graphics
from fansub_lib import Episode, apply_glossary, norm

REACH, MATCH, WEAK = 2.0, 0.75, 0.45
HEADER = "telop_id\ttelop_start\ttelop_end\tspeaker\tverdict\tsimilarity\tspeech_start\tspeech_end\ttelop_jp\tasr_jp\ttelop_en\tdialogue_ids\tdialogue_spk\tdialogue_en"


def reviewed(ep):
    out = []
    for path in sorted((ep.build / "review").glob("part-*.tsv")):
        header, *lines = path.read_text(encoding="utf-8").splitlines()
        names = header.split("\t")
        out += [dict(zip(names, line.split("\t"))) for line in lines]
    return [r for r in out if r["spk"] != "-"]


def best_match(row, words, glossary):
    target = norm(row["jp"])
    near = [i for i, (a, b, _) in enumerate(words) if b > row["start"] - REACH and a < row["end"] + REACH]
    best = (0.0, None)
    for i in near:
        for j in range(i, near[-1] + 1):
            heard = norm(apply_glossary("".join(w[2] for w in words[i:j + 1]), glossary))
            if len(heard) > len(target) * 1.8 + 3:
                break
            ratio = SequenceMatcher(None, target, heard, autojunk=False).ratio()
            gap = abs(words[i][0] - row["start"]) / 100
            if ratio - gap > best[0]:
                best = (ratio - gap, (i, j, ratio))
    return best[1]


def main():
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    cfg, ep = Graphics(sys.argv[1]), Episode(sys.argv[1])
    words = [(w["start"], w["end"], w["word"]) for s in ep.read("whisper_words.json")["segments"] for w in s["words"] if w["word"].strip()]
    cues, out = reviewed(ep), [HEADER]
    for row in (r for r in cfg.json("telops_tracked.json") if cfg.kind(r["kind_detail"]).get("speech")):
        found = best_match(row, words, ep.glossary)
        if found:
            i, j, ratio = found
            verdict = "yield" if ratio >= MATCH else "review" if ratio >= WEAK else "unmatched"
            span = [words[i][0], words[j][1], row["jp"], "".join(w[2] for w in words[i:j + 1]).strip()]
        else:
            ratio, verdict, span = 0.0, "unmatched", ["", "", row["jp"], ""]
        if verdict == "unmatched":
            span[0] = span[1] = span[3] = ""
        a, b = (span[0], span[1]) if span[0] != "" else (row["start"], row["end"])
        hit = [c for c in cues if min(float(c["end"]), b) - max(float(c["start"]), a) > 0.15]
        out.append("\t".join(map(str, [row["id"], row["start"], row["end"], row["speaker"], verdict, round(ratio, 3), *span, row["en"],
                                       ",".join(c["id"] for c in hit), ",".join(c["spk"] or "?" for c in hit), " || ".join(c["en"] for c in hit)])))
    (cfg.out / "dialogue_yield.tsv").write_text("\n".join(out) + "\n", encoding="utf-8")
    verdicts = [line.split("\t")[4] for line in out[1:]]
    print({v: verdicts.count(v) for v in sorted(set(verdicts))}, len(verdicts))


if __name__ == "__main__":
    main()
