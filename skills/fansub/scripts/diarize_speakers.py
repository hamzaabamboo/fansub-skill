"""Second, context-aware speaker opinion from whole-episode diarization.

Runs sherpa-onnx offline diarization (pyannote segmentation-3.0 + an embedding model) over the full episode,
maps each diarization cluster to the speaker that holds most of its confident rows (`agree` rows of the
latest build/speakers/ensemble-v*.json plus caption truth), then labels every review row by the cluster with
the largest time overlap. Accuracy is reported on caption truth with each truth row's own label removed from
the cluster mapping. Writes build/speakers/diarize.json and build/speakers/diarize.tsv
(id, ensemble pick, ensemble status, diarization pick, overlap share).
usage: uv run --no-project --with sherpa-onnx --with numpy python3 diarize_speakers.py <episode_dir> [threshold] [embedding.onnx]
"""
import json
import sys
from collections import Counter, defaultdict

import numpy as np
import sherpa_onnx

from fansub_lib import episode_from_argv, load_audio

SR = 16000


def diarize(ep, wav, threshold, embedding):
    config = sherpa_onnx.OfflineSpeakerDiarizationConfig(
        segmentation=sherpa_onnx.OfflineSpeakerSegmentationModelConfig(
            pyannote=sherpa_onnx.OfflineSpeakerSegmentationPyannoteModelConfig(
                model=str(ep.path("models/sherpa-onnx-pyannote-segmentation-3-0/model.onnx"))), num_threads=4),
        embedding=sherpa_onnx.SpeakerEmbeddingExtractorConfig(model=str(embedding), num_threads=4),
        clustering=sherpa_onnx.FastClusteringConfig(num_clusters=-1, threshold=threshold),
        min_duration_on=0.2, min_duration_off=0.3)
    result = sherpa_onnx.OfflineSpeakerDiarization(config).process(wav.astype(np.float32)).sort_by_start_time()
    return [(s.start, s.end, s.speaker) for s in result]


def cluster_of(segments, a, b):
    share = defaultdict(float)
    for s, e, k in segments:
        share[k] += max(0.0, min(b, e) - max(a, s))
    if not share:
        return None, 0.0
    k = max(share, key=share.get)
    return k, share[k] / max(b - a, 1e-6)


def main():
    ep = episode_from_argv()
    threshold = float(sys.argv[2]) if len(sys.argv) > 2 else 0.5
    embedding = sys.argv[3] if len(sys.argv) > 3 else ep.path("models/3dspeaker_speech_eres2netv2_sv_zh-cn_16k-common.onnx")
    latest = sorted(ep.path("speakers").glob("ensemble-v*.json"))[-1]
    ens = json.loads(latest.read_text())["rows"]
    truth = [(k, float(a), float(b), n) for k, a, b, n in
             (l.split("\t") for l in ep.path("speakers/bench_truth.tsv").read_text().splitlines())]
    segments = diarize(ep, load_audio(ep, SR), threshold, embedding)
    labelled = [(k, r["start"], r["end"], r["speaker"]) for k, r in ens.items() if r["status"] == "agree"]
    labelled += truth

    def mapping(skip=None):
        votes = defaultdict(Counter)
        for k, a, b, name in labelled:
            if k == skip:
                continue
            c, _ = cluster_of(segments, a, b)
            if c is not None:
                votes[c][name] += b - a
        return {c: v.most_common(1)[0][0] for c, v in votes.items()}

    hits = 0
    for k, a, b, name in truth:
        c, _ = cluster_of(segments, a, b)
        hits += mapping(k).get(c) == name
    full = mapping()
    rows = {}
    for k, r in ens.items():
        c, share = cluster_of(segments, r["start"], r["end"])
        rows[k] = {"ensemble": r["speaker"], "status": r["status"], "diarize": full.get(c, ""), "share": round(share, 3)}
    clusters = len({k for _, _, k in segments})
    ep.write("speakers/diarize.json", {"threshold": threshold, "clusters": clusters, "truth_correct": hits,
                                       "truth_total": len(truth), "rows": rows})
    with ep.path("speakers/diarize.tsv").open("w") as f:
        f.write("id\tensemble\tstatus\tdiarize\tshare\n")
        for k, r in rows.items():
            f.write(f"{k}\t{r['ensemble']}\t{r['status']}\t{r['diarize']}\t{r['share']}\n")
    print("threshold", threshold, "clusters", clusters, "truth", f"{hits}/{len(truth)}")


if __name__ == "__main__":
    main()
