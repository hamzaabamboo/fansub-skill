"""Split a manifest (episodes.py) into reading batches -> <parts_dir>/batch_<A..>.input.json.

Episodes of one series stay together. A batch closes before its transcripts pass --limit bytes of text.
"""
import string
from pathlib import Path

from cues import text_of
from kirinuki_lib import parser, read_json, write_json

KEEP = ("date", "slug", "series", "key", "title", "transcripts", "notes")


def main():
    p = parser(__doc__)
    p.add_argument("manifest")
    p.add_argument("parts_dir")
    p.add_argument("--limit", type=int, default=140_000)
    a = p.parse_args()
    by_series = {}
    for episode in read_json(a.manifest):
        by_series.setdefault(episode["slug"], []).append(episode)
    batches, current, size = [], [], 0
    for episode in (e for episodes in by_series.values() for e in episodes):
        weight = sum(len(text_of(t).encode()) for t in episode["transcripts"])
        if current and size + weight > a.limit:
            batches.append(current)
            current, size = [], 0
        current.append(episode)
        size += weight
    if current:
        batches.append(current)
    Path(a.parts_dir).mkdir(parents=True, exist_ok=True)
    names = [x + y for x in ["", *string.ascii_uppercase] for y in string.ascii_uppercase]
    for name, batch in zip(names, batches, strict=False):
        write_json(Path(a.parts_dir) / f"batch_{name}.input.json", [{k: e.get(k) for k in KEEP} for e in batch])
        print(name, len(batch), [f"{e['slug']}:{e['key']}" for e in batch])


if __name__ == "__main__":
    main()
