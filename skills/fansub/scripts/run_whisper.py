"""faster-whisper large-v3-turbo with word timestamps -> <episode>/build/whisper_words.json.

usage: uv run --no-project --with faster-whisper python3 run_whisper.py <episode_dir>
"""
import json
import sys

from faster_whisper import WhisperModel

from fansub_lib import episode_from_argv

ep = episode_from_argv()
model = WhisperModel("dropbox-dash/faster-whisper-large-v3-turbo", device=ep.cfg.get("asr_device", "cpu"), compute_type="int8", cpu_threads=2)
segments, _ = model.transcribe(str(ep.wav), language=ep.cfg.get("language", "ja"), word_timestamps=True,
                               vad_filter=False, condition_on_previous_text=False, beam_size=5, clip_timestamps=ep.cfg.get("asr_clip", "0"))
out = []
for seg in segments:
    out.append({"start": seg.start, "end": seg.end, "text": seg.text,
                "words": [{"word": w.word, "start": w.start, "end": w.end, "p": w.probability} for w in seg.words or []]})
    print(f"{seg.end:7.1f}", file=sys.stderr, flush=True)
ep.words.write_text(json.dumps({"model": "dropbox-dash/faster-whisper-large-v3-turbo", "segments": out}, ensure_ascii=False, indent=1), encoding="utf-8")
