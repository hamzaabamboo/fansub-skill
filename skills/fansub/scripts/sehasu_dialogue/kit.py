"""Episode loader for the row-sheet pipeline: `video` (relative to the episode directory) is probed and checked against `size`."""
import json
import subprocess
import sys

import _bootstrap
import fansub_lib


def probe(path):
    return json.loads(subprocess.check_output(["ffprobe", "-v", "error", "-show_streams", "-show_format", "-of", "json", str(path)]))


def episode():
    ep = fansub_lib.episode_from_argv()
    ep.video = ep.root / ep.cfg["video"]
    picture = next(s for s in probe(ep.video)["streams"] if s["codec_type"] == "video")
    if [picture["width"], picture["height"]] != ep.cfg["size"]:
        sys.exit(f"{ep.video} is {[picture['width'], picture['height']]}, episode.json size is {ep.cfg['size']}")
    ep.fps = fansub_lib.probe_fps(ep.video)
    return ep


def duration(ep):
    return min(float(probe(p)["format"]["duration"]) for p in (ep.video, ep.audio))
