"""Speech the ASR left without words: VAD speech spans minus word coverage -> stdout and <episode>/build/asr_gaps.json.

Runs the Silero VAD bundled with faster-whisper over the 16 kHz wav, then lists every stretch of detected speech of at least MIN
seconds that no ASR word covers (before the first word, between words, after the last). These are the places to listen for
dropped speech and to re-decode with a second checkpoint (redecode_windows.py). A hit is a lead, not a missing line: music,
laughter and sound effects also trigger the VAD, and a miss proves nothing about speech the VAD itself missed. Also lists chunk
seams (every `chunk` seconds, default 300) with the words around them: chunked transcription keeps a segment by its midpoint, so
a seam can duplicate or drop speech.
usage: uv run --no-project --with faster-whisper --with 'av>=15,<17' --with numpy python3 asr_gaps.py <episode_dir> [min_seconds=0.8] [chunk=300]
"""
import json
import sys
import wave

import numpy as np
from faster_whisper.vad import VadOptions, get_speech_timestamps

from fansub_lib import Episode


def main():
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    ep = Episode(sys.argv[1])
    minimum = float(sys.argv[2]) if len(sys.argv) > 2 else 0.8
    chunk = float(sys.argv[3]) if len(sys.argv) > 3 else 300
    with wave.open(str(ep.wav)) as source:
        rate = source.getframerate()
        audio = np.frombuffer(source.readframes(source.getnframes()), dtype="<i2").astype(np.float32) / 32768
    words = sorted((w for s in json.loads(ep.words.read_text(encoding="utf-8"))["segments"] for w in s["words"]), key=lambda w: w["start"])
    speech = get_speech_timestamps(audio, VadOptions(min_silence_duration_ms=300, speech_pad_ms=0))
    uncovered = []
    for span in speech:
        start, end = span["start"] / rate, span["end"] / rate
        cursor = start
        for w in words:
            if w["end"] <= cursor or w["start"] >= end:
                continue
            if w["start"] - cursor >= minimum:
                uncovered.append([round(cursor, 2), round(w["start"], 2)])
            cursor = w["end"]
        if end - cursor >= minimum:
            uncovered.append([round(cursor, 2), round(end, 2)])
    seams = {int(edge): "".join(w["word"] for w in words if abs(w["start"] - edge) < 6) for edge in np.arange(chunk, len(audio) / rate, chunk)}
    ep.write("asr_gaps.json", {"vad_spans": len(speech), "min_seconds": minimum, "uncovered": uncovered, "seams": seams})
    print(f"{len(speech)} VAD spans, {len(uncovered)} uncovered >= {minimum}s")
    for a, b in uncovered:
        print(f"  {a:8.2f}-{b:.2f} ({b - a:.1f}s)")
    for edge, text in seams.items():
        print(f"seam {edge:6d}s: {text}")


if __name__ == "__main__":
    main()
