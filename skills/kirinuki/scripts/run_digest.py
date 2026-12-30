"""Render a merged spec (merge_parts.py) one episode at a time: get its media, render its clips, drop the download, join.

A month of video does not have to fit on the disk at once. Files named by `media` are read where they lie and never
deleted; only downloads in <scratch_dir> are. The run is resumable: a clip whose spec entry, speakers and media did not
change is taken from <scratch_dir>/work. If an episode's media cannot be fetched, nothing is joined and the run exits 1.
"""
import hashlib
import json
import subprocess
from itertools import groupby
from pathlib import Path

from fetch_media import discard, fetch
from kirinuki_lib import length_of, name_of, parser, read_json
from make_kirinuki import ACCENT, Renderer


def stem_of(clip, spec, episode):
    inputs = [clip, spec["speakers"], spec.get("crf"), spec.get("fonts"), spec.get("time_label"),
              episode and [episode.get(k) for k in ("media", "url", "background")]]
    return f"c{clip['id']:03d}_{hashlib.sha1(json.dumps(inputs, sort_keys=True).encode()).hexdigest()[:8]}"


def main():
    p = parser(__doc__)
    p.add_argument("spec")
    p.add_argument("manifest")
    p.add_argument("scratch_dir")
    p.add_argument("out", help="mp4 to write")
    a = p.parse_args()
    spec, episodes = read_json(a.spec), {name_of(e): e for e in read_json(a.manifest)}
    spec["sources"] = {}
    r, parts, failed = Renderer(spec, Path(a.scratch_dir) / "work"), [], []
    for name, clips in groupby(spec["clips"], key=lambda c: c.get("src")):
        episode = episodes.get(name)
        todo = [(c, stem_of(c, spec, episode)) for c in clips]
        done = [r.work / f"{stem}.mp4" for _, stem in todo]
        parts += done
        missing = [(c, stem) for (c, stem), path in zip(todo, done) if not path.exists()]
        if name and missing:
            try:
                spec["sources"][name] = fetch(episodes[name], a.scratch_dir)
            except (OSError, KeyError, subprocess.CalledProcessError) as e:
                failed.append(name)
                print(f"[fail] {name}: {e!r}", flush=True)
                continue
        for clip, stem in missing:
            if clip.get("card"):
                r.card(clip["card"], length_of(clip), stem, clip.get("color", ACCENT))
            else:
                r.clip(clip, stem)
        if name:
            discard(episode, a.scratch_dir)
            print(f"[done] {name} ({len(todo)} clips, {len(missing)} rendered)", flush=True)
    if failed:
        raise SystemExit(f"not joined, no media for: {failed}")
    r.join(parts, a.out)
    print(f"[out] {a.out} parts {len(parts)}")


if __name__ == "__main__":
    main()
