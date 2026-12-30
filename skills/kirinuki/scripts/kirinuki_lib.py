"""Shared helpers: JSON files, times, clip ranges and episode names. Imported, not run."""
import argparse
import json
from pathlib import Path


def parser(doc):
    return argparse.ArgumentParser(description=doc, formatter_class=argparse.RawDescriptionHelpFormatter)


def read_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def write_json(path, data):
    Path(path).write_text(json.dumps(data, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")


def name_of(episode):
    return f"{episode['slug']}__{episode['key']}"


def clock(seconds):
    t = int(seconds)
    return f"{t // 3600}:{t % 3600 // 60:02d}:{t % 60:02d}" if t >= 3600 else f"{t // 60}:{t % 60:02d}"


def ranges_of(clip):
    return clip.get("ranges") or [[clip["start"], clip["end"]]]


def length_of(clip):
    return clip.get("seconds", 4) if clip.get("card") else sum(b - a for a, b in ranges_of(clip))
