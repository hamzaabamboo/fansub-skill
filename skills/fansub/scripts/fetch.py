"""Download source video/audio and extract 16 kHz mono wav into <episode>/build/src.

usage: fetch.py <episode_dir>   (episode.json needs source_url)
"""
import subprocess

from fansub_lib import episode_from_argv

ep = episode_from_argv()
ep.src.mkdir(parents=True, exist_ok=True)
url = ep.cfg["source_url"]
if not ep.video.exists():
    subprocess.run(["yt-dlp", "--ignore-config", "-q", "--no-progress", "-f", "bv*[height=1080][ext=mp4]", "-o", str(ep.video), url], check=True)
if not ep.audio.exists():
    subprocess.run(["yt-dlp", "--ignore-config", "-q", "--no-progress", "-f", "ba[ext=m4a]", "-o", str(ep.audio), url], check=True)
subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(ep.audio), "-ac", "1", "-ar", "16000", str(ep.wav)], check=True)
for p in (ep.video, ep.audio, ep.wav):
    d = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(p)], capture_output=True, text=True).stdout.strip()
    print(p.name, d)
