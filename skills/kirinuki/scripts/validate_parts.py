"""Check drafted batches (batch_<X>.json) against their inputs (batch_<X>.input.json). Exits 1 when anything is wrong.

Per episode: present, with a card and clips. Per clip: 6 to 75 seconds, a note of at least two lines, cues inside the
clip's span. Per cue: at least half of its 4-character pieces occur in the episode's transcripts, so an invented line
shows up as `weak grounding`. A pass does not prove that a line is heard right or that a name is right.
"""
import re
from pathlib import Path

from cues import text_of
from kirinuki_lib import length_of, parser, ranges_of, read_json

PUNCT = re.compile(r"[\s、。，．！？!?「」『』（）()…・〜ー\-:：/／\"'”“`,.\[\]]+")


def norm(text):
    return PUNCT.sub("", text).casefold()


def pieces(text, n=4):
    text = norm(text)
    return {text[i:i + n] for i in range(len(text) - n + 1)}


def clip_errors(clip, text):
    if "start" not in clip and not clip.get("ranges"):
        yield "no start/end or ranges"
        return
    length = length_of(clip)
    if not 6 <= length <= 75:
        yield f"length {length:.1f}s"
    if len(clip.get("note", "").split("\n")) < 2:
        yield "note under 2 lines"
    spans = ranges_of(clip)
    for start, end, _, line in clip.get("cues", []):
        if not spans[0][0] - 0.5 <= start < end <= spans[-1][1] + 0.5:
            yield f"cue outside span {start}-{end} '{line}'"
        wanted = pieces(line)
        found = sum(p in text for p in wanted) / len(wanted) if wanted else 1
        if found < 0.5:
            yield f"weak grounding {found:.0%} '{line}'"


def part_errors(given, drafted):
    episodes = {(e["slug"], e["key"]): e for e in given}
    seen = {(e["slug"], e["key"]) for e in drafted["episodes"]}
    yield from (f"episode missing {k}" for k in sorted(episodes.keys() - seen))
    for e in drafted["episodes"]:
        name, source = f"{e['slug']} {e['key']}", episodes.get((e["slug"], e["key"]))
        if not source:
            yield f"unknown episode {name}"
            continue
        if not e.get("card") or not e.get("clips"):
            yield f"{name}: no card or clips"
        text = norm("".join(text_of(t) for t in source["transcripts"]))
        for i, clip in enumerate(e.get("clips", []), 1):
            yield from (f"{name} clip {i}: {error}" for error in clip_errors(clip, text))


def main():
    p = parser(__doc__)
    p.add_argument("parts_dir")
    a = p.parse_args()
    inputs = sorted(Path(a.parts_dir).glob("batch_*.input.json"))
    if not inputs:
        raise SystemExit(f"no batch_*.input.json in {a.parts_dir}")
    issues = 0
    for path in inputs:
        draft = path.with_name(path.name.replace(".input.json", ".json"))
        try:
            errors = list(part_errors(read_json(path), read_json(draft)))
        except (OSError, ValueError, KeyError) as e:
            errors = [f"missing or invalid: {e!r}"]
        for error in errors:
            print(f"{draft.name}: {error}")
        issues += len(errors)
    print(f"batches {len(inputs)}, issues {issues}")
    raise SystemExit(1 if issues else 0)


if __name__ == "__main__":
    main()
