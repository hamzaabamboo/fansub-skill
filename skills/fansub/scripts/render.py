"""Burn the ASS into the source video with mpv/libass and mux the source audio.

Runs gate.py before encoding and replaces the episode MP4 only after a clean decode.

episode.json `trim_end` (seconds) ends the output there, with a 100 ms audio fade at the cut.
--look <name> burns build/looks/<name>.ass (same cues and signs as the gated ASS) to <stem>.<name>.mp4.
usage: render.py <episode_dir> [--small] [--look <name>]
"""
import json
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from fansub_lib import SKILL, episode_from_argv

ep = episode_from_argv()
t0 = time.time()
small = "--small" in sys.argv
encoder, encoder_options = (
    ("h264_videotoolbox", "b=1800000,allow_sw=0,prio_speed=1")
    if small else ("libx264", "crf=18,preset=veryfast,threads=4")
)


def log(*parts):
    print(time.strftime("%H:%M:%S"), f"+{time.time() - t0:6.0f}s", *parts, flush=True)


def probe_duration(path):
    out = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(path)], capture_output=True, text=True)
    return float(out.stdout.strip() or 0)


def time_pos():
    try:
        with socket.socket(socket.AF_UNIX) as s:
            s.settimeout(1)
            s.connect(str(sock_path))
            s.sendall(b'{"command":["get_property","time-pos"]}\n')
            reply = json.loads(s.recv(4096).split(b"\n")[0])
            return reply.get("data")
    except (OSError, ValueError):
        return None


trim = ep.cfg.get("trim_end")
look = sys.argv[sys.argv.index("--look") + 1] if "--look" in sys.argv else None
ass = ep.build / "looks" / f"{look}.ass" if look else ep.ass
out = ep.mp4.with_name(f"{ep.stem}.{look}.mp4") if look else ep.mp4
total = trim or probe_duration(ep.video)
log("gate start", ep.ass.name)
subprocess.run([sys.executable, str(SKILL / "scripts" / "gate.py"), str(ep.root)], check=True)
with tempfile.TemporaryDirectory(dir=ep.build) as directory, tempfile.TemporaryDirectory(prefix="fsr") as socket_dir:
    candidate = Path(directory) / out.name
    sock_path = Path(socket_dir) / "mpv.sock"
    log("burn start", ass.name, f"source {total:.1f}s")
    mpv = subprocess.Popen(["mpv", "--no-config", "--really-quiet", f"--input-ipc-server={sock_path}", f"--sub-file={ass}", "--sub-ass=yes",
                            f"--sub-fonts-dir={ep.fonts}", "--no-audio", "--of=matroska", "--vd-lavc-threads=3", *([f"--end={trim}"] if trim else []),
                            f"--ovc={encoder}", f"--ovcopts={encoder_options}",
                            "-o", "-", str(ep.video)], stdout=subprocess.PIPE)
    audio = ["-t", f"{trim}", "-i", str(ep.audio)] if trim else ["-i", str(ep.audio)]
    codec = ["-c:v", "copy", "-af", f"afade=t=out:st={trim - 0.1:.3f}:d=0.1", "-c:a", "aac", "-b:a", "256k"] if trim else ["-c", "copy"]
    mux = subprocess.Popen(["ffmpeg", "-v", "error", "-y", "-threads", "2", "-i", "pipe:0", *audio, "-map", "0:v:0", "-map", "1:a:0",
                            *codec, "-shortest", "-movflags", "+faststart", str(candidate)], stdin=mpv.stdout)
    mpv.stdout.close()
    burn_start = time.time()
    try:
        while mpv.poll() is None:
            time.sleep(5)
            pos = time_pos()
            if pos is None:
                continue
            speed = pos / max(1e-6, time.time() - burn_start)
            eta = (total - pos) / speed if speed else 0
            size = candidate.stat().st_size / 1e6 if candidate.exists() else 0
            log(f"burn {pos:7.1f}/{total:.1f}s {100 * pos / total:5.1f}% {speed:4.2f}x eta {eta:4.0f}s {size:6.0f}MB")
        if mux.wait() or mpv.returncode:
            raise SystemExit(f"burn/mux failed: mpv={mpv.returncode}, ffmpeg={mux.returncode}")
        log("mux done", f"{candidate.stat().st_size / 1e6:.0f}MB")
    finally:
        for process in (mpv, mux):
            if process.poll() is None:
                process.terminate()
                process.wait()
    log("decoding candidate")
    subprocess.run(["ffmpeg", "-v", "error", "-xerror", "-threads", "4", "-i", str(candidate), "-f", "null", "-"], check=True)
    candidate.replace(out)
log(out, "duration", f"{probe_duration(out):.3f}", "decode clean")
