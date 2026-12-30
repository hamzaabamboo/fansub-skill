"""List the episodes of a kirinuki.json that were released in a date range -> manifest JSON on stdout.

kirinuki.json: {"episodes": [{"slug", "series", "key", "date" (YYYY-MM-DD), "title", "media" or "url",
"background"?, "transcripts": [...], "notes"?}]}. Paths are relative to the file and come out absolute.
`media` is a video or audio file you already have, `url` a public page that yt-dlp can read without a login.
Exits 1 when a listed file is missing, an episode has neither media nor url, or slug and key repeat.
"""
import datetime as dt
import json
import sys
from pathlib import Path

from kirinuki_lib import name_of, parser, read_json


def resolve(root, episode, errors):
    out = {**episode}
    for key in ("media", "background", "notes"):
        if episode.get(key):
            out[key] = str((root / episode[key]).resolve())
    out["transcripts"] = [str((root / t).resolve()) for t in episode.get("transcripts", [])]
    for path in [out[k] for k in ("media", "background", "notes") if out.get(k)] + out["transcripts"]:
        if not Path(path).exists():
            errors.append(f"{name_of(episode)}: missing {path}")
    if not (episode.get("media") or episode.get("url")):
        errors.append(f"{name_of(episode)}: needs media or url")
    if not out["transcripts"]:
        errors.append(f"{name_of(episode)}: needs at least one transcript")
    return out


def main():
    p = parser(__doc__)
    p.add_argument("config", help="kirinuki.json")
    p.add_argument("first", type=dt.date.fromisoformat, help="YYYY-MM-DD")
    p.add_argument("last", type=dt.date.fromisoformat, help="YYYY-MM-DD")
    a = p.parse_args()
    root, errors, seen, out = Path(a.config).resolve().parent, [], set(), []
    for episode in read_json(a.config)["episodes"]:
        if name_of(episode) in seen:
            errors.append(f"{name_of(episode)}: listed twice")
        seen.add(name_of(episode))
        if a.first <= dt.date.fromisoformat(episode["date"]) <= a.last:
            out.append(resolve(root, episode, errors))
    if errors:
        sys.exit("\n".join(errors))
    json.dump(sorted(out, key=lambda e: (e["date"], e["slug"], e["key"])), sys.stdout, ensure_ascii=False, indent=1)
    print()


if __name__ == "__main__":
    main()
