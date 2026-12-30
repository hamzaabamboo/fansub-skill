"""Burn a variant's ASS into the source with mpv/libass and mux the ORIGINAL audio (stream copy) -> <variant folder>/render.mp4.

The route: mpv (2 decoder threads, episode fonts, external subtitle tracks off) -> matroska pipe -> ffmpeg `-c copy` of the
source audio, `-shortest`. Encoder and options come from episode.json `encoder` and `encoder_options` (for example libx264 with
`crf=18,preset=veryfast,threads=2`). `--length S` encodes only the first S seconds to measure speed; the result JSON records frames, wall seconds and
the extrapolated full-render time (encode only, excluding decode verification). The render is a candidate: run candidate.py check on it,
never export it unchecked. One heavy job at a time.
usage: run.sh sehasu_dialogue/encode.py <episode_dir> <variant> [--length SECONDS]
"""
import json
import subprocess
import sys
import time

import _bootstrap
from candidate import digest
from kit import episode, probe


def encode(ep, source_ass, target, log, length):
    tail = ["--length=" + str(length)] if length else []
    with log.open("w", encoding="utf-8") as stream:
        with subprocess.Popen(["mpv", "--no-config", "--really-quiet", f"--sub-file={source_ass}", "--sub-ass=yes", f"--sub-fonts-dir={ep.fonts}",
                               "--sub-auto=no", "--no-audio", "--vd-lavc-threads=2", *tail, "--of=matroska", f"--ovc={ep.cfg['encoder']}",
                               f"--ovcopts={ep.cfg['encoder_options']}", "-o", "-", str(ep.video)], stdout=subprocess.PIPE, stderr=stream) as video:
            duration = ["-t", str(length)] if length else []
            mux = subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-y", "-threads", "2", "-i", "pipe:0", "-i", str(ep.audio), "-map", "0:v:0",
                                  "-map", "1:a:0", "-c", "copy", *duration, "-shortest", "-movflags", "+faststart", str(target)],
                                 stdin=video.stdout, stderr=stream)
            video.stdout.close()
            code = video.wait()
    if code or mux.returncode:
        sys.exit(f"mpv={code}, ffmpeg={mux.returncode}; see {log}")


def main():
    ep = episode()
    args = sys.argv[2:]
    length = float(args[args.index("--length") + 1]) if "--length" in args else None
    if not args or args[0].startswith("--"):
        sys.exit(__doc__)
    folder = ep.root / ep.cfg["variants"]["dir"] / args[0]
    prepared = folder.parent / f"{args[0]}-candidate"
    manifest = json.loads((prepared / "manifest.json").read_text(encoding="utf-8"))
    source_ass = prepared / "input.ass"
    inputs = {source_ass: manifest["ass_sha256"], ep.video: manifest["source_sha256"], ep.audio: manifest["audio_sha256"]}
    if any(digest(path) != expected for path, expected in inputs.items()):
        sys.exit("prepared ASS, source video or audio changed; prepare the candidate again")
    target = folder / ("render-sample.mp4" if length else "render.mp4")
    started = time.monotonic()
    encode(ep, source_ass, target, folder / f"{target.stem}.log", length)
    if any(digest(path) != expected for path, expected in inputs.items()):
        sys.exit("prepared inputs changed during encoding; output is not eligible for export")
    elapsed = time.monotonic() - started
    video = next(s for s in probe(target)["streams"] if s["codec_type"] == "video")
    seconds, frames = float(video["duration"]), int(video["nb_frames"])
    full = float(probe(ep.video)["format"]["duration"])
    result = {"path": str(target), "seconds": seconds, "frames": frames, "wall_seconds": elapsed, "speed": seconds / elapsed,
              "full_render_minutes": full / (seconds / elapsed) / 60, "extrapolation": "encode only; excludes full decode and verification"}
    (folder / f"{target.stem}.json").write_text(json.dumps(result, indent=1), encoding="utf-8")
    print(json.dumps(result, indent=1))


if __name__ == "__main__":
    main()
