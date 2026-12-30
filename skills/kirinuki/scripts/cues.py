"""Read a timed transcript and point at candidate moments. It does not choose clips.

Formats: .srt, .vtt, YouTube .json3, a JSON list of {"start", "end", "text"} in seconds, or a JSON object with such a
list under "segments" (Whisper output).
  --window START-END   cues that start inside the window, with exact times (repeatable)
  --gaps N             silences of at least N seconds between cues
  --heat N             the 15 N-second buckets with the most reaction words; --react replaces the pattern
"""
import re
import sys

from kirinuki_lib import parser, read_json

REACT = r"\[(笑い|叫び声|泣き声|拍手|悲鳴|laughter|applause|screaming|cheering)\]|（笑）|ハハ|アハハ|フフ|haha"
TIMES = re.compile(r"((?:\d+:)?\d+:\d+[.,]\d+)\s*-->\s*((?:\d+:)?\d+:\d+[.,]\d+)")
TAG = re.compile(r"<[^>]+>")


def seconds(stamp):
    total = 0.0
    for part in stamp.replace(",", ".").split(":"):
        total = total * 60 + float(part)
    return total


def subtitle_cues(text):
    for block in re.split(r"\n\s*\n", text.replace("\r\n", "\n")):
        lines = block.strip().split("\n")
        at = next((i for i, line in enumerate(lines) if TIMES.search(line)), None)
        if at is not None:
            start, end = TIMES.search(lines[at]).groups()
            yield seconds(start), seconds(end), TAG.sub("", " ".join(lines[at + 1:]))


def json3_cues(data):
    for event in data["events"]:
        start = event.get("tStartMs", 0) / 1000
        yield start, start + event.get("dDurationMs", 0) / 1000, "".join(s.get("utf8", "") for s in event.get("segs", []))


def load(path):
    path = str(path)
    if path.endswith((".srt", ".vtt")):
        with open(path, encoding="utf-8-sig") as f:
            cues = subtitle_cues(f.read())
    else:
        data = read_json(path)
        if path.endswith(".json3"):
            cues = json3_cues(data)
        else:
            cues = ((c["start"], c["end"], c["text"]) for c in (data["segments"] if isinstance(data, dict) else data))
    return [(s, e, t.strip()) for s, e, t in cues if t.strip()]


def text_of(path):
    if str(path).endswith(".txt"):
        with open(path, encoding="utf-8") as f:
            return f.read()
    return "\n".join(t for _, _, t in load(path))


def main():
    p = parser(__doc__)
    p.add_argument("path")
    p.add_argument("--window", action="append", default=[], metavar="START-END")
    p.add_argument("--gaps", type=float, metavar="N")
    p.add_argument("--heat", type=int, metavar="N")
    p.add_argument("--react", default=REACT, metavar="REGEX")
    a = p.parse_args()
    cues = load(a.path)
    for window in a.window:
        lo, hi = map(float, window.split("-"))
        print(f"=== {lo:.0f}-{hi:.0f}")
        for s, e, t in cues:
            if lo <= s < hi:
                print(f"{s:8.2f} {e:8.2f} {t}")
    if a.gaps:
        for (_, end, _), (start, _, _) in zip(cues, cues[1:]):
            if start - end >= a.gaps:
                print(f"gap {end:8.2f} -> {start:8.2f} ({start - end:.1f}s)")
    if a.heat:
        react, buckets = re.compile(a.react, re.IGNORECASE), {}
        for s, _, t in cues:
            hits = sum(1 for _ in react.finditer(t))
            if hits:
                buckets[int(s // a.heat)] = buckets.get(int(s // a.heat), 0) + hits
        for b, n in sorted(buckets.items(), key=lambda x: -x[1])[:15]:
            print(f"{b * a.heat:6d}-{(b + 1) * a.heat:<6d} reactions={n}")


if __name__ == "__main__":
    sys.exit(main())
