"""Force-align supplied lyric text to the episode audio -> <episode>/build/karaoke/<id>_words.json.

Whisper cross-attention alignment (faster-whisper `find_alignment`, an internal API that can change between releases): words come out
contiguous, so instrumental gaps are absorbed into neighbouring words and low probability is not a timing-error measure.
One model load covers every lyrics/*.tsv of every episode given. Audio is build/src/full_16k.wav. Models load from the local cache only
unless --online is given.

input: <episode>/build/karaoke/lyrics/<id>.tsv: blocks headed "@start end" (seconds, at most 30 s),
followed by one "JP<TAB>EN<TAB>singer" row per sung line.
usage: uv run --no-project --no-build --with faster-whisper --with 'av>=15,<17' python3 align_lyrics.py <episode_dir> [...] [--model NAME_OR_PATH] [--online]
"""
import argparse
import json
import sys
import wave
from pathlib import Path

import numpy as np

MODEL = "dropbox-dash/faster-whisper-large-v3-turbo"


class Aligner:
    def __init__(self, name, local_only=True):
        from faster_whisper import WhisperModel
        from faster_whisper.tokenizer import Tokenizer

        self.model = WhisperModel(name, device="cpu", compute_type="int8", cpu_threads=1, local_files_only=local_only)
        self.tokenizer = Tokenizer(self.model.hf_tokenizer, True, task="transcribe", language="ja")

    def __call__(self, root, start, end, lines):
        from faster_whisper.audio import pad_or_trim

        with wave.open(str(root / "build" / "src" / "full_16k.wav")) as wav:
            rate = wav.getframerate()
            wav.setpos(int(start * rate))
            audio = np.frombuffer(wav.readframes(int((end - start) * rate)), np.int16).astype(np.float32) / 32768
        features = self.model.feature_extractor(audio)
        frames = min(features.shape[-1], self.model.feature_extractor.nb_max_frames)
        encoded = self.model.encode(pad_or_trim(features))
        tokens = [self.tokenizer.encode(line) for line in lines]
        words = self.model.find_alignment(self.tokenizer, [sum(tokens, [])], encoded, frames)[0]
        out, i = [], 0
        for line_tokens in tokens:
            taken, used = [], 0
            while i < len(words) and used < len(line_tokens):
                used += len(words[i]["tokens"])
                taken.append(words[i])
                i += 1
            out.append([{"word": w["word"], "start": round(start + float(w["start"]), 3), "end": round(start + float(w["end"]), 3), "p": round(float(w["probability"]), 3)} for w in taken])
        return out


def blocks(path):
    out = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.startswith("@"):
            start, end = map(float, line[1:].split())
            if not 0 < end - start <= 30:
                sys.exit(f"block {line} must span 0-30 s")
            out.append((start, end, []))
        elif line.strip():
            if not out:
                sys.exit(f"{path}: lyric row before the first @start end header")
            out[-1][2].append(line.split("\t")[0])
    return out


def main():
    p = argparse.ArgumentParser()
    p.add_argument("episodes", type=Path, nargs="+")
    p.add_argument("--model", default=MODEL)
    p.add_argument("--online", action="store_true")
    a = p.parse_args()
    aligner = Aligner(a.model, local_only=not a.online)
    for root in (e.resolve() for e in a.episodes):
        for path in sorted((root / "build" / "karaoke" / "lyrics").glob("*.tsv")):
            print(root.name, path.stem, flush=True)
            segments = []
            for start, end, lines in blocks(path):
                aligned = aligner(root, start, end, lines)
                for line, words in zip(lines, aligned):
                    if not words:
                        sys.exit(f"{path.name}: no aligned words for {line!r}")
                    segments.append({"start": words[0]["start"], "end": words[-1]["end"], "text": line, "words": words})
                    weak = sum(w["p"] < 0.1 or w["end"] <= w["start"] for w in words)
                    print(f"{words[0]['start']:8.2f} {words[-1]['end']:8.2f} weak {weak}/{len(words)}", flush=True)
            (path.parent.parent / f"{path.stem}_words.json").write_text(json.dumps({"model": a.model, "segments": segments}, ensure_ascii=False, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main()
