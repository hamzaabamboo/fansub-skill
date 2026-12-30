"""Print a Markdown index of a spec: one table per episode card, one line per clip with its time in the source."""
from pathlib import Path

from kirinuki_lib import clock, parser, ranges_of, read_json


def main():
    p = parser(__doc__)
    p.add_argument("spec")
    p.add_argument("video")
    p.add_argument("title")
    a = p.parse_args()
    lines = [f"# {a.title}", "", f"`{a.video}`. Spec: `{Path(a.spec).name}`."]
    table = False
    for c in read_json(a.spec)["clips"]:
        if c.get("card"):
            lines += ["", f"## {c['card'][0]}", *c["card"][1:2]]
            table = False
            continue
        if not table:
            lines += ["", "| # | clip | source time |", "|---|---|---|"]
            table = True
        lines.append(f"| {c['id']} | {c['tag'].replace('|', '／')} | {clock(ranges_of(c)[0][0])} |")
    lines += ["", "Subtitles come from the transcripts, lightly cleaned. Words nobody could make out are \"…\"."]
    print("\n".join(lines))


if __name__ == "__main__":
    main()
