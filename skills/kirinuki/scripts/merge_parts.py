"""Merge drafted batches into one spec, episodes in manifest order, each opened by its header card.

Speaker codes are prefixed with the batch name (`A:H`), because every batch picks its own letters and a shared table
would give one batch's lines to another batch's speaker. Codes a batch never defined become `U` (unattributed).
"""
from pathlib import Path

from kirinuki_lib import name_of, parser, read_json, write_json

PLAIN = ("U", "S")


def main():
    p = parser(__doc__)
    p.add_argument("parts_dir")
    p.add_argument("manifest")
    p.add_argument("spec", help="output, normally digest_spec.json")
    p.add_argument("--crf", type=int, default=26)
    a = p.parse_args()
    order = {name_of(e): i for i, e in enumerate(read_json(a.manifest))}
    speakers, episodes = {}, []
    for path in sorted(Path(a.parts_dir).glob("batch_*.json")):
        if path.name.endswith(".input.json"):
            continue
        part, tag = read_json(path), path.stem.removeprefix("batch_")
        local = {k: v for k, v in part.get("speakers", {}).items() if k not in PLAIN}
        speakers.update({f"{tag}:{k}": v for k, v in local.items()})
        for cue in (q for e in part["episodes"] for c in e["clips"] for q in c.get("cues", [])):
            cue[2] = f"{tag}:{cue[2]}" if cue[2] in local else cue[2] if cue[2] in PLAIN else "U"
        episodes += part["episodes"]
    episodes.sort(key=lambda e: order.get(name_of(e), len(order)))
    clips = []
    for e in episodes:
        clips.append({"id": len(clips) + 1, "card": e["card"], "color": e["color"], "seconds": 4})
        for c in e["clips"]:
            clips.append({**c, "id": len(clips) + 1, "src": name_of(e), "label": e["label"], "color": e["color"]})
    write_json(a.spec, {"crf": a.crf, "speakers": speakers, "sources": {}, "clips": clips})
    missing = sorted(order.keys() - {name_of(e) for e in episodes})
    print(f"{len(episodes)} episodes, {len(clips)} parts, missing {missing}")
    raise SystemExit(1 if missing else 0)


if __name__ == "__main__":
    main()
