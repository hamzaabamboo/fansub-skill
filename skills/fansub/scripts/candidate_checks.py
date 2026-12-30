"""Candidate export checks tied to exact hashes: what a hardsubbed file proves about itself, and what it does not.

Compares a delivered candidate MP4 with its source video and source audio, and writes <out_dir>/checks.json:
  structure   exactly one h264 and one aac stream, size equals the source, duration within 0.15 s of the source, frame count
              equal to the source's decoded frame count (cached by source hash), end-of-stream difference of the two tracks <= 0.15 s
  audio       the AAC payload was copied, not re-encoded: every candidate packet's sha256 equals the same-index source packet's,
              per-packet pts drift <= 1.5 samples. Proves audio is untouched and in sync with the source, not that subtitles are
  full decode `ffmpeg -xerror -f null` exit code (decode proves decodability only)
  frames      ten evenly spaced seconds (+ extra seconds named with --at) extracted from the CANDIDATE with external subtitles
              not loaded; written `inspected: false`, to be opened and judged by a person or a reviewing agent, then set true with
              findings. The count of inspected frames is recorded, so un-inspected sheets never read as passes
  hashes      ass_sha256 (the ASS the candidate was rendered from), source_sha256, audio_sha256, so any later edit invalidates the report
The report always carries `candidate: true, release_accepted: false`; acceptance is a separate decision that names the open
issues (unresolved speakers, flagged covers, wording doubts) next to the artifact. A neutral unknown-speaker style must be distinct
from every cast fill and from unison; check the ASS values before encoding.
usage: uv run --no-project python3 candidate_checks.py <source.mp4> <source_audio.m4a> <candidate.mp4> <input.ass> <out_dir> [--at seconds ...]
"""
import hashlib
import json
import subprocess
import sys
import time
from pathlib import Path


def digest(path):
    value = hashlib.sha256()
    with open(path, "rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            value.update(block)
    return value.hexdigest()


def probe(path):
    return json.loads(subprocess.check_output(["ffprobe", "-v", "error", "-show_streams", "-show_format", "-of", "json", str(path)]))


def packets(path):
    raw = subprocess.check_output(["ffprobe", "-v", "error", "-select_streams", "a:0", "-show_packets", "-show_data_hash", "sha256",
                                   "-show_entries", "packet=pts_time,duration_time,data_hash", "-of", "json", str(path)])
    return json.loads(raw)["packets"]


def grab(video, seconds, target):
    subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-threads", "2", "-filter_threads", "2", "-sn", "-ss", str(seconds), "-i", str(video),
                    "-frames:v", "1", "-threads", "1", "-q:v", "2", "-y", str(target)], check=True)


def frame_count(source, out_dir, source_hash):
    cache = out_dir / "source-frames.json"
    if cache.exists():
        data = json.loads(cache.read_text())
        if data["source_sha256"] == source_hash:
            return data["frames"]
    data = json.loads(subprocess.check_output(["ffprobe", "-v", "error", "-threads", "2", "-select_streams", "v:0", "-count_frames",
                                               "-show_entries", "stream=nb_read_frames", "-of", "json", str(source)]))
    frames = int(data["streams"][0]["nb_read_frames"])
    cache.write_text(json.dumps({"source_sha256": source_hash, "frames": frames}, indent=1))
    return frames


def main():
    args = sys.argv[1:]
    extra = []
    if "--at" in args:
        i = args.index("--at")
        extra = [float(v) for v in args[i + 1:]]
        args = args[:i]
    if len(args) != 5:
        sys.exit(__doc__)
    source, audio, candidate, ass, out_dir = (Path(a) for a in args)
    out_dir.mkdir(parents=True, exist_ok=True)
    started = time.time()
    source_hash = digest(source)
    reference, actual = probe(source), probe(candidate)
    tracks = {s["codec_type"]: s for s in actual["streams"]}
    picture, sound = tracks["video"], tracks["audio"]
    original = next(s for s in reference["streams"] if s["codec_type"] == "video")
    assert len(actual["streams"]) == 2, "expected one video and one audio stream"
    assert (picture["codec_name"], sound["codec_name"]) == ("h264", "aac"), (picture["codec_name"], sound["codec_name"])
    assert (picture["width"], picture["height"]) == (original["width"], original["height"]), "size differs from the source"
    wanted, duration = float(reference["format"]["duration"]), float(actual["format"]["duration"])
    assert abs(duration - wanted) <= .15, (duration, wanted)
    expected_frames = frame_count(source, out_dir, source_hash)
    assert int(picture["nb_frames"]) == expected_frames, (picture["nb_frames"], expected_frames)
    before, after = packets(audio), packets(candidate)
    assert len(after) <= len(before)
    matched = sum(a["data_hash"] == b["data_hash"] for a, b in zip(before, after))
    assert matched == len(after), f"{len(after) - matched} audio packets differ from the source"
    drift = max(abs(float(a["pts_time"]) - float(b["pts_time"])) for a, b in zip(before, after))
    assert drift <= 1.5 / int(sound["sample_rate"]), drift
    end_difference = abs(float(picture["start_time"]) + float(picture["duration"]) - float(sound["start_time"]) - float(sound["duration"]))
    assert end_difference <= .15, end_difference
    decode = subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-xerror", "-threads", "2", "-i", str(candidate), "-f", "null", "-"]).returncode
    assert decode == 0, f"full decode exit {decode}"
    times = [wanted * (i + .5) / 10 for i in range(10)] + extra
    checks = []
    for index, seconds in enumerate(times, 1):
        target = out_dir / f"frame-{index:02}-{seconds:.3f}.jpg"
        grab(candidate, seconds, target)
        checks.append({"time": seconds, "path": str(target), "inspected": False})
    report = {"candidate": True, "release_accepted": False, "full_decode_exit": decode, "duration": duration, "source_duration": wanted,
              "duration_difference": duration - wanted, "frames": int(picture["nb_frames"]), "source_frames": expected_frames,
              "audio_packets_matched": matched, "audio_packets_total": len(after), "source_audio_packets": len(before),
              "max_audio_pts_drift_seconds": drift, "av_end_difference_seconds": end_difference,
              "sync_check": "AAC payload and per-packet timestamps preserved from the source audio; no lip-based attribution",
              "wall_seconds": time.time() - started, "frame_checks": checks, "inspected_frames": 0, "total_frame_checks": len(checks),
              "ass_sha256": digest(ass), "source_sha256": source_hash, "audio_sha256": digest(audio), "candidate_sha256": digest(candidate)}
    (out_dir / "checks.json").write_text(json.dumps(report, indent=1))
    print(json.dumps({k: v for k, v in report.items() if k != "frame_checks"}, indent=1))


if __name__ == "__main__":
    main()
