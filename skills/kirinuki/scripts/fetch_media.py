"""Locate or download the media of each episode in a manifest (episodes.py) -> <scratch_dir>/sources.json.

An episode with `media` uses that file where it lies. An episode with `url` is downloaded with yt-dlp, at most 720p,
as an anonymous visitor: no cookies, no login, no paid or members-only sources.
Only clip recordings you made yourself or have the rights holder's permission to use.
"""
import os
import subprocess
from pathlib import Path

from kirinuki_lib import name_of, parser, read_json, write_json

FORMAT = "bv*[height<=720][ext=mp4]+ba[ext=m4a]/b[height<=720]/b"
PARTIAL = (".part", ".ytdl", ".temp")


def downloaded(scratch, name):
    return next((p for p in sorted(Path(scratch).glob(f"{name}.*")) if not p.name.endswith(PARTIAL) and p.stem == name), None)


def fetch(episode, scratch):
    source = {}
    if episode.get("media"):
        source["path"] = episode["media"]
    else:
        name = name_of(episode)
        if not downloaded(scratch, name):
            subprocess.run(["yt-dlp", "--ignore-config", "-q", "--no-progress", "--no-playlist", "--socket-timeout", "30", "--retries", "2",
                            "--fragment-retries", "2", "-f", FORMAT, "--merge-output-format", "mp4",
                            "-o", str(Path(scratch) / f"{name}.%(ext)s"), episode["url"]],
                           env={**os.environ, "DO_NOT_TRACK": "1"}, check=True)
        source["path"] = str(downloaded(scratch, name))
    if episode.get("background"):
        source["background"] = episode["background"]
    return source


def discard(episode, scratch):
    if not episode.get("media"):
        for path in Path(scratch).glob(f"{name_of(episode)}.*"):
            path.unlink()


def main():
    p = parser(__doc__)
    p.add_argument("manifest")
    p.add_argument("scratch_dir")
    p.add_argument("names", nargs="*", help="slug__key, default all")
    a = p.parse_args()
    Path(a.scratch_dir).mkdir(parents=True, exist_ok=True)
    sources, failed = {}, []
    for episode in read_json(a.manifest):
        name = name_of(episode)
        if a.names and name not in a.names:
            continue
        try:
            sources[name] = fetch(episode, a.scratch_dir)
            print(f"[ok] {name}", flush=True)
        except (OSError, subprocess.CalledProcessError) as e:
            failed.append(name)
            print(f"[fail] {name}: {e}", flush=True)
    write_json(Path(a.scratch_dir) / "sources.json", sources)
    raise SystemExit(1 if failed else 0)


if __name__ == "__main__":
    main()
