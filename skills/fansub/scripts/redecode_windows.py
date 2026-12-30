"""Re-decode unresolved audio windows of one or more episodes with a single Whisper load.

Reads <episode>/build/redecode_windows.tsv (ids<TAB>start<TAB>end, seconds, at most 30 s) and writes
<episode>/build/redecode.tsv (ids, start, end, text, word@time list). Evidence for review only.
usage: uv run --no-project --no-build --with faster-whisper --with 'av>=15,<17' python3 redecode_windows.py [--device=cpu|mps] <episode_dir>...
"""
import sys
import wave

import numpy as np
from faster_whisper import WhisperModel

from fansub_lib import Episode

device = next((a.split("=", 1)[1] for a in sys.argv[1:] if a.startswith("--device=")), "cpu")
model = WhisperModel("dropbox-dash/faster-whisper-large-v3-turbo", device=device, compute_type="int8", cpu_threads=2, local_files_only=True)
print(f"device {device} compute {model.model.compute_type}", flush=True)
for root in (a for a in sys.argv[1:] if not a.startswith("--")):
    ep = Episode(root)
    rows = [line.split("\t") for line in ep.path("redecode_windows.tsv").read_text(encoding="utf-8").splitlines()]
    result = ep.path("redecode.tsv")
    out = result.read_text(encoding="utf-8").splitlines() if result.exists() else ["ids\tstart\tend\ttext\twords"]
    done = {tuple(line.split("\t")[:3]) for line in out[1:]}
    with wave.open(str(ep.wav)) as wav:
        rate = wav.getframerate()
        for i, (ids, start, end) in enumerate(rows, 1):
            if (ids, start, end) in done:
                continue
            a, b = float(start), float(end)
            wav.setpos(int(a * rate))
            audio = np.frombuffer(wav.readframes(int((b - a) * rate)), np.int16).astype(np.float32) / 32768
            segments, _ = model.transcribe(audio, language=ep.cfg.get("language", "ja"), word_timestamps=True, vad_filter=False,
                                           condition_on_previous_text=False, beam_size=5, temperature=0.0)
            segments = list(segments)
            words = " ".join(f"{w.word.strip()}@{a + w.start:.2f}-{a + w.end:.2f}:{w.probability:.2f}" for s in segments for w in s.words or [])
            out.append(f"{ids}\t{start}\t{end}\t{''.join(s.text for s in segments).strip()}\t{words}")
            result.write_text("\n".join(out) + "\n", encoding="utf-8")
            print(f"{ep.root.name} {i}/{len(rows)} {ids}", flush=True)
