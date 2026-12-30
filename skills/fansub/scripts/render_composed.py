"""Render an episode whose layout composes video layers plus ASS: composer pipe (1080p layers) -> mpv scales to 720p,
draws the ASS with libass and encodes H.264 (rate capped near 2.5 Mbps) -> ffmpeg adds 96k AAC from the source audio, faststart.

episode.json `composer` is the composer script (relative to the workspace, `$FANSUB_WORKSPACE`, default the current directory) with `ass` and `pipe` modes.
A full export is refused unless timing_report.json is newer than cues.json, its timing gates are zero, cues_report.json
lists no untimed, partly mapped or unresolved sung row, and every
cue's speaker_status is assigned, tie, self_id, user_confirmed or song; it then writes <stem>.mp4 and <stem>.ass.
--seconds N renders only the first N seconds to build/preview/benchmark.mp4 with no gate, never a deliverable.
`tie` speaker cues export with the closest ensemble speaker; their count is logged.
Encodes with h264_videotoolbox at 2 Mbps; --x264 uses libx264 crf 23 instead.
usage: render_composed.py <episode_dir> [--seconds N] [--x264]
"""
import json
import shutil
import socket
import subprocess
import sys
import tempfile
import time
from collections import Counter
from pathlib import Path

from fansub_lib import WORKSPACE, episode_from_argv

TIMING_GATES = ("main_overlaps", "moved_from_curated", "backchannel_speaker_conflict", "en_cps_over_20", "en_over_84_chars", "cut_speech", "delayed_onset", "held_into_turn")
FINAL_STATUS = {"assigned", "tie", "self_id", "user_confirmed", "song"}

ep = episode_from_argv()
seconds = float(sys.argv[sys.argv.index("--seconds") + 1]) if "--seconds" in sys.argv else None
codec, codec_options = (("libx264", "crf=23,preset=veryfast,threads=2,maxrate=2500k,bufsize=5000k") if "--x264" in sys.argv
                        else ("h264_videotoolbox", "b=2000000,maxrate=2500000,allow_sw=0"))
composer = [sys.executable, str(WORKSPACE / ep.cfg["composer"]), str(ep.root)]
cues, timing = ep.root / "cues.json", ep.path("timing_report.json")
inputs = [str(cues), "--timing", str(timing)]
t0 = time.time()


def log(*parts):
    print(time.strftime("%H:%M:%S"), f"+{time.time() - t0:6.0f}s", *parts, flush=True)


def probe_duration(path):
    out = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(path)], capture_output=True, text=True, check=True)
    return float(out.stdout)


def gate():
    stats = json.loads(timing.read_text(encoding="utf-8"))["stats"]
    failed = {k: len(v) if isinstance(v, list) else v for k in TIMING_GATES if (v := stats.get(k))}
    if json.loads((ep.root / "episode.json").read_text(encoding="utf-8")).get("independent_turns") and "cut_speech" not in stats:
        failed["timing_report without turn gates"] = 1
    status = Counter(c["speaker_status"] for c in json.loads(cues.read_text(encoding="utf-8"))["cues"])
    failed |= {f"speaker {k}": v for k, v in status.items() if k not in FINAL_STATUS}
    report = json.loads(ep.path("cues_report.json").read_text(encoding="utf-8"))
    omitted = {"untimed rows": report["left_out"]["untimed"], "partly mapped rows": [k for v in report["incomplete_rows"].values() for k in v], "unresolved sung rows": report["sung_open"]}
    failed |= {name: len(ids) for name, ids in omitted.items() if ids}
    if timing.stat().st_mtime < cues.stat().st_mtime:
        failed["timing_report older than cues.json"] = 1
    if status["tie"]:
        log(f"{status['tie']} tie cues export with the closest ensemble speaker")
    if failed:
        sys.exit(f"{ep.root.name}: full export refused: {failed}")


def time_pos(sock_path):
    try:
        with socket.socket(socket.AF_UNIX) as s:
            s.settimeout(1)
            s.connect(str(sock_path))
            s.sendall(b'{"command":["get_property","time-pos"]}\n')
            return json.loads(s.recv(4096).split(b"\n")[0]).get("data")
    except (OSError, ValueError):
        return None


if seconds is None:
    gate()
total = seconds or probe_duration(ep.video)
output = ep.mp4 if seconds is None else ep.path("preview") / "benchmark.mp4"
output.parent.mkdir(exist_ok=True)
subprocess.run([*composer, "ass", *inputs], check=True)
ass = ep.build / "layout/composed.ass"
with tempfile.TemporaryDirectory(dir=ep.build) as directory, tempfile.TemporaryDirectory(prefix="fsr") as socket_dir:
    candidate, sock_path = Path(directory) / output.name, Path(socket_dir) / "mpv.sock"
    log("burn start", f"{total:.1f}s")
    limit = [] if seconds is None else ["--seconds", str(seconds)]
    pipe = subprocess.Popen([*composer, "pipe", *inputs, *limit], stdout=subprocess.PIPE)
    mpv = subprocess.Popen(["mpv", "--no-config", "--no-audio", "--msg-level=all=error", f"--input-ipc-server={sock_path}", f"--sub-file={ass}", "--sub-ass=yes",
                            f"--sub-fonts-dir={ep.fonts}", "--vf=scale=1280:720", f"--ovc={codec}", f"--ovcopts={codec_options}", "--of=matroska", "-o", "-", "-"],
                           stdin=pipe.stdout, stdout=subprocess.PIPE)
    mux = subprocess.Popen(["ffmpeg", "-v", "error", "-y", "-i", "pipe:0", *([] if seconds is None else ["-t", str(seconds)]), "-i", str(ep.audio),
                            "-map", "0:v:0", "-map", "1:a:0", "-c:v", "copy", "-c:a", "aac", "-b:a", "96k", "-shortest", "-movflags", "+faststart", str(candidate)], stdin=mpv.stdout)
    pipe.stdout.close()
    mpv.stdout.close()
    processes = (pipe, mpv, mux)
    try:
        last = time.time()
        while mux.poll() is None:
            time.sleep(1)
            if time.time() - last < 15 or (pos := time_pos(sock_path)) is None:
                continue
            last = time.time()
            speed = pos / max(1e-6, last - t0)
            log(f"burn {pos:7.1f}/{total:.1f}s {100 * pos / total:5.1f}% {speed:4.2f}x eta {(total - pos) / max(speed, 1e-6):5.0f}s")
        codes = [p.wait(timeout=60) for p in processes]
        if any(codes):
            sys.exit(f"burn failed: composer={codes[0]} mpv={codes[1]} ffmpeg={codes[2]}")
    finally:
        for process in processes:
            if process.poll() is None:
                process.terminate()
                process.wait()
    burned = time.time() - t0
    log("burn done", f"{burned:.0f}s", f"{total / burned:.2f}x", f"{candidate.stat().st_size / 1e6:.1f}MB")
    candidate.replace(output)
if seconds is None:
    shutil.copyfile(ass, ep.ass)
log(output, "duration", f"{probe_duration(output):.3f}")
