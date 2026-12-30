# Portrait producers and verifiers

Scripts under `scripts/portrait_tools/` produce and check the inputs of the portrait branch described in
`portrait-compositor.md`. They take paths and geometry from the
episode directory; none of them ships a model, font, photo or episode data.
Every script takes `<episode_dir>` (contains `episode.json` with `output_stem`) and resolves
`build/...` below it. Run one at a time; ffmpeg runs with at most two threads.

## Data flow

```
build/src/source_v.mp4 --state_scan.py--> build/telops/states.json + states/*.jpg
        states.json + states_map.json + catalog.json --portrait_signs.py--> telops_en.tsv, telops.ass, signs.json
assets photo --face_centres.py--> layout.json photos.<episode>.<name>
        layout + telops + cues --compose.py ass/pipe--> build/layout/composed.ass, portrait video pipe
        delivered <stem>.mp4/.ass/.srt --export_check.py--> build/export/*
        composed.ass + timing --overlap_proof.py--> build/turns/overlap_proof*.{tsv,json}
frame dirs --contact_sheet.py--> labelled sheets
```

## CLI

| Script | Usage | Writes |
|---|---|---|
| `state_scan.py` | `state_scan.py <ep> --regions regions.json [--threshold 14] [--block 20] [--stable 8] [--hwaccel videotoolbox]` | `build/telops/states.json`, `states/<first-frame>.jpg` (old jpgs there are deleted) |
| `face_centres.py` | `face_centres.py <det_10g.onnx> <ep>... [--threshold 0.5] [--faces 4]` | `photos.<key>.<name>` in `build/layout/layout.json` |
| `export_check.py` | `export_check.py <ep> [--previous-timing T.json] [--previous-cues C.json]` | `build/export/{boundary_frames.tsv,text_frames.tsv,summary.json}` |
| `overlap_proof.py` | `overlap_proof.py <ep> [--final] [--x264]` | `build/turns/overlap_proof[_final].{tsv,json}`, temp `build/turns/proof/*.mkv` |
| `contact_sheet.py` | `contact_sheet.py <frames_dir> <out_dir> [--step N --cols 4 --rows 6 --width 480 --crop x,y,w,h --font f.ttf]` | `sheet_NNN.jpg` |

`portrait_common.py` is the shared module (ring masks, lit-portrait test, ASS dialogue parsing, frame arithmetic);
it is imported, not run.

## Schemas

`regions.json` for `state_scan.py`: `{"<name>": [x, y, w, h]}` in 1920×1080 source pixels. The scan halves them
to a 960×540 frame, trims each region to whole `--block` pixels and compares against the state's first frame.
`states.json`: `frames`, `fps`, `regions`, `threshold`, `block`, `stable`, `states[]` with `first`, `last`,
`changed`, `start`, `end` and `image` (set only when a state lasts more than `--stable` frames).
`portrait_signs.py` reads `frames`, `fps` and `states[].{start,end,image}`.

`layout.json` fields these scripts read (the rest belongs to `compose.py`): `portrait_image`, `order[<key>]` (four cast IDs
left to right), `heads[<ID>].colour` (`#rrggbb`), `bubble.{size,circle,ring,face_zoom,zones.{default,end}.{x,y,pitch}}`,
`member_colours` (karaoke tools). `<key>` is `build/telops/states_map.json` `episode`. `telops_en.tsv` rows with kind `card`
(column 7) select the `end` zone.

`export_check.py` and `overlap_proof.py` expect `cues.json`, `build/timing_report.json` (cue id, `disp_start`, `disp_end`,
`speech_start`, `speech_end`, optional `portrait_end`), `build/telops/{states_map.json,telops_en.tsv}`, the source
`build/src/source_v.mp4`, the delivered `<stem>.mp4`, `<stem>.ass`, `<stem>.srt`, `<stem>.ja.srt`, and (overlap proof)
`build/layout/composed.ass` from `compose.py ass`. Lifetime is `lifecycle.lit_end`, the same function the compositor uses.

## Dependencies

Python: numpy, pillow (all); onnxruntime (`face_centres.py` only); `fansub_lib` and `lifecycle` from `scripts/`
(the scripts add that directory to `sys.path`). Binaries: ffmpeg/ffprobe; mpv for `overlap_proof.py` (non-`--final`).
Model: SCRFD `det_10g.onnx` (InsightFace `buffalo_l` pack), supplied by the operator; check its licence terms before use.
Install line: `uv run --no-project --with numpy --with pillow --with onnxruntime python3 scripts/portrait_tools/<script>.py ...`.

## Behaviour to know

- Frame sizes are fixed: scan 960×540, verification frames 1280×720 (`portrait_common.OUT_W/OUT_H`, scaled 2/3 from the 1920×1080 layout).
  Other canvases need those constants, the ring radius fit (`pitch / 232`) and the probe box offsets changed.
- A portrait counts as lit when more than half of the ring pixels of its slot are within RGB distance 60 of its `heads` colour.
  A cast colour that is close to the idle (dimmed) ring or to a neighbour's colour makes this test unreliable.
- Text presence is a pixel-difference of the delivered frame against the plain source inside a 90×32 (layout px) probe box above each
  event's `\an2\pos`. It detects *some* ink, not correct text, and skips events crowded by neighbours within ±70 ms.
- `overlap_proof.py` re-renders only windows around overlapping speech pairs; its pass says nothing about non-overlapping turns.
  `export_check.py` without `--previous-*` checks every turn's boundary frames (slow); with them only turns that changed.

## Limitations (carried over, not fixed)

- `state_scan.py` compares only the regions you give it. Animated areas outside them are never scanned. Keep `regions` in `states.json` as the record
  and treat region choice as an open decision per episode. Crossfade bounds are scan-frame interpolation, not OCR-timed.
- `face_centres.py` takes the highest-scoring `--faces` detections and sorts them by x; it never identifies anyone. An extra confident face
  (audience, poster) silently displaces a real one. Inspect every crop and the `order` against the photo. The sort assumes one row of faces.
- No gate here replaces `gate.py`, `qa_telops.py` or the OCR coverage checks. Never present these results as a release pass on their own.
- Not exercised after packaging beyond syntax, import and synthetic pure-function checks (state segmentation, face suppression, frame/probe
  arithmetic). No video, ONNX model, mpv render or composer run was performed; production-quality restoration is not claimed.
