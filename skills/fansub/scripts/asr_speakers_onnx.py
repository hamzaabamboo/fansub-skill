"""Per-word speaker scores from one local sherpa-onnx embedding model -> <episode>/build/words_spk.json.

Low-memory alternative to asr_speakers.py (no Torch, one thread). Each word gets a 1.2 s embedding scored
against one fixed centroid per speaker, built from the speakers' `anchor` spans of this episode and of every
episode in `anchor_episodes`. `speaker_model` and `anchor_episodes` are paths relative to the workspace (`$FANSUB_WORKSPACE`, default the current directory).
With --rows <tsv> (first column = id, plus `start` and `end` columns) it scores each row's whole span instead
and writes <episode>/build/rows_spk.tsv; needs words_spk.json.
usage: uv run --no-project --with sherpa-onnx --with numpy python3 asr_speakers_onnx.py <episode_dir> [--rows <tsv>]
"""
import csv
import json
import sys
import wave
from pathlib import Path

import numpy as np
import sherpa_onnx

from fansub_lib import WORKSPACE, Episode, episode_from_argv

SR = 16000
WEAK = 0.05
SHORT = 0.8
SHARE = 0.7
ep = episode_from_argv()
model = WORKSPACE / ep.cfg["speaker_model"]
ext = sherpa_onnx.SpeakerEmbeddingExtractor(sherpa_onnx.SpeakerEmbeddingExtractorConfig(model=str(model), num_threads=1))


def unit(v):
    return v / np.linalg.norm(v)


def embed(wav, a, b):
    a = max(0.0, a)
    wav.setpos(int(a * SR))
    seg = np.frombuffer(wav.readframes(int(max(b, a + 0.4) * SR) - int(a * SR)), np.int16)
    stream = ext.create_stream()
    stream.accept_waveform(SR, seg.astype(np.float32) / 32768)
    stream.input_finished()
    return unit(np.array(ext.compute(stream)))


sources = [ep] + [Episode(WORKSPACE / p) for p in ep.cfg.get("anchor_episodes", [])]
spans = {s: [(src, a, b) for src in sources for a, b in src.cfg["speakers"][s]["anchor"]] for s in ep.speakers}
wavs = {src.root: wave.open(str(src.wav)) for src in sources}
cent = {s: unit(np.mean([embed(wavs[src.root], a, b) for src, a, b in v], axis=0)) for s, v in spans.items()}


def scores(a, b):
    e = embed(wavs[ep.root], a, b)
    return {k: round(float(e @ c), 4) for k, c in cent.items()}


def top(score):
    return max(score, key=score.get)


def score_words():
    words = [w for s in json.loads(ep.words.read_text(encoding="utf-8"))["segments"] for w in s["words"] if w["word"].strip()]
    out = []
    for i, w in enumerate(words, 1):
        m = (w["start"] + w["end"]) / 2
        out.append({"w": w["word"].strip(), "s": round(w["start"], 3), "e": round(w["end"], 3), "p": round(w["p"], 3), "score": scores(m - 0.6, m + 0.6)})
        if i % 1000 == 0 or i == len(words):
            print(f"{i}/{len(words)} words, {w['end']:.1f}s", flush=True)
    ep.write("words_spk.json", {"model": model.name, "anchors": {s: [[src.root.name, a, b] for src, a, b in v] for s, v in spans.items()}, "words": out})


def score_rows(table):
    words = ep.read("words_spk.json")["words"]
    rows = list(csv.DictReader(table.open(encoding="utf-8"), delimiter="\t", quoting=csv.QUOTE_NONE))
    out = ["\t".join(["id", "start", "end", "speaker", "margin", "word_share", "flags", *ep.speakers])]
    for r in rows:
        key = next(iter(r.values()))
        if not r["start"]:
            out.append("\t".join([key, "", "", "", "", "", "untimed", *[""] * len(ep.speakers)]))
            continue
        a, b = float(r["start"]), float(r["end"])
        score = scores(a, b)
        first, second = sorted(score, key=score.get, reverse=True)[:2]
        margin = score[first] - score[second]
        inside = [w for w in words if a <= (w["s"] + w["e"]) / 2 <= b]
        share = sum(top(w["score"]) == first for w in inside) / len(inside) if inside else 0.0
        flags = [name for name, on in (("weak", margin < WEAK), ("short", b - a < SHORT), ("mixed", share < SHARE)) if on]
        out.append("\t".join([key, r["start"], r["end"], first, f"{margin:.3f}", f"{share:.2f}", ",".join(flags), *[f"{score[s]:.3f}" for s in ep.speakers]]))
    ep.path("rows_spk.tsv").write_text("\n".join(out) + "\n", encoding="utf-8")
    flagged = sum(bool(line.split("\t")[6]) for line in out[1:])
    print(f"{len(out) - 1} rows, {flagged} flagged")


if "--rows" in sys.argv:
    score_rows(Path(sys.argv[sys.argv.index("--rows") + 1]))
else:
    score_words()
