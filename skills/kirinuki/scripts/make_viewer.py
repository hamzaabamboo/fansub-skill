"""Write <digests_dir>/index.html: one static page with a player and a searchable clip list for every digest.

A digest is a folder in <digests_dir> with `digest_spec.json` and one .mp4. Clip times are laid out from the spec's
lengths and scaled to the real length of the video.
"""
import json
import subprocess
from pathlib import Path

from kirinuki_lib import length_of, parser, ranges_of, read_json

TEMPLATE = Path(__file__).resolve().parent.parent / "assets" / "viewer.html"


def duration(path):
    return float(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(path)],
                                capture_output=True, text=True, check=True).stdout)


def digest(folder):
    spec_path, video = folder / "digest_spec.json", next(iter(sorted(folder.glob("*.mp4"))), None)
    if not spec_path.exists() or not video:
        return None
    clips = read_json(spec_path)["clips"]
    total = duration(video)
    scale, t, episodes = total / sum(map(length_of, clips)), 0.0, []
    for c in clips:
        length = length_of(c)
        if c.get("card") or not episodes:
            title, hosts, gist, *_ = [*c.get("card", [folder.name]), "", ""]
            episodes.append({"title": title, "hosts": hosts, "gist": gist, "color": c.get("color", "#888"), "t": round(t, 2), "clips": []})
        if not c.get("card"):
            episodes[-1]["clips"].append({"tag": c["tag"], "note": c.get("note", ""), "t": round(t, 2),
                                          "source": ranges_of(c)[0][0], "len": round(length)})
        t += length * scale
    return {"id": folder.name, "video": f"{folder.name}/{video.name}", "duration": round(total), "episodes": episodes}


def main():
    p = parser(__doc__)
    p.add_argument("digests_dir")
    a = p.parse_args()
    root = Path(a.digests_dir)
    digests = [d for d in (digest(f) for f in sorted(root.iterdir()) if f.is_dir()) if d]
    if not digests:
        raise SystemExit(f"no folder in {root} has both digest_spec.json and an .mp4")
    data = json.dumps(digests, ensure_ascii=False).replace("<", "\\u003c")
    (root / "index.html").write_text(TEMPLATE.read_text(encoding="utf-8").replace("__DATA__", data), encoding="utf-8")
    print(root / "index.html", len(digests), "digests")


if __name__ == "__main__":
    main()
