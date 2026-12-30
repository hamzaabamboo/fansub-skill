"""Second ASR pass over the whole source in overlapping context windows -> <episode>/build/ledger/context_asr.json.

Every second of audio is decoded inside a WINDOW s window (STEP s apart) with no prompt, no VAD filter and no text
carried between windows, so it is independent of the full-run words. Resumable per window; each window records its device.
usage: uv run --no-project --no-build --with faster-whisper --with 'av>=15,<17' python3 context_asr.py [--device=cpu|cuda] <episode_dir>...
"""
import json
import sys
import wave

import numpy as np
from faster_whisper import WhisperModel

from fansub_lib import Episode

MODEL = "dropbox-dash/faster-whisper-large-v3-turbo"
WINDOW = 29.0
STEP = 25.0

device = next((a.split("=", 1)[1] for a in sys.argv[1:] if a.startswith("--device=")), "cpu")
model = WhisperModel(MODEL, device=device, compute_type="int8", cpu_threads=2, local_files_only=True)
print(f"device {model.model.device} compute {model.model.compute_type}", flush=True)
for root in (a for a in sys.argv[1:] if not a.startswith("--")):
    ep = Episode(root)
    out = ep.path("ledger") / "context_asr.json"
    out.parent.mkdir(exist_ok=True)
    doc = json.loads(out.read_text(encoding="utf-8")) if out.exists() else {"model": MODEL, "window": WINDOW, "step": STEP, "windows": []}
    done = {w["start"] for w in doc["windows"]}
    with wave.open(str(ep.wav)) as wav:
        rate, total = wav.getframerate(), wav.getnframes() / wav.getframerate()
        starts = [float(a) for a in np.arange(0, total, STEP) if a == 0 or total - a > WINDOW - STEP]
        doc["duration"] = total
        for i, a in enumerate(starts, 1):
            if a in done:
                continue
            b = min(total, a + WINDOW)
            wav.setpos(int(a * rate))
            audio = np.frombuffer(wav.readframes(int((b - a) * rate)), np.int16).astype(np.float32) / 32768
            segments, _ = model.transcribe(audio, language=ep.cfg.get("language", "ja"), word_timestamps=True, vad_filter=False,
                                           condition_on_previous_text=False, beam_size=5, temperature=0.0)
            segments = list(segments)
            doc["windows"].append({"start": a, "end": b, "device": device, "segments": [
                {"start": a + s.start, "end": a + s.end, "text": s.text, "avg_logprob": s.avg_logprob, "no_speech_prob": s.no_speech_prob, "compression_ratio": s.compression_ratio,
                 "words": [{"start": a + w.start, "end": a + w.end, "word": w.word.strip(), "p": w.probability} for w in s.words or []]} for s in segments]})
            out.write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
            print(f"{ep.root.name} {i}/{len(starts)} {a:.0f}-{b:.0f}", flush=True)
