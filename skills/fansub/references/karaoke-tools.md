# Karaoke producers

Scripts under `scripts/karaoke/` turn supplied lyric text plus the episode audio into song cues
(`kind: "song"`, `source_kf`) that `maps_to_cues.py` merges (`episode.json` `cue_map.songs`). Singer names, colours,
segment ids and file locations are explicit inputs. No aligner weights, third-party aligner code, lyrics or audio are
included. Lyrics belong to their authors: use them with permission, and do not publish them with your project. Read the method caveats in
`production-methods.md` ("Karaoke timing and singer data") first.

## Pipeline

```
lyrics/<id>.tsv ──align_lyrics.py──> <id>_words.json (turbo candidates)
whisper_words.json + <id>_words.json + whisper-small pass ──verify_rows.py──> manifest.json (candidates, status)
manifest.json + reviewed.json + optional anchors + singers.json ──song_cues.py──> song_cues.json + songs.ass
song_cues.json ──render_proof.py──> proof/<name>.mp4        song_cues.json ──maps_to_cues.py──> cues.json
```

All files are under `<episode>/build/karaoke/` unless noted.

## Inputs

`lyrics/<id>.tsv` (supplied, never rewritten): blocks headed `@start end` (source seconds, 0–30 s),
then rows `JP<TAB>EN<TAB>singer code`. Lyric text and singer codes are preserved as given.

`segments.json`: `{"segments": [{"id", "music": [s, e], "vocal_blocks": [[s, e], ...], "prefer_asr"?: bool, ...}]}`.
Segment order is processing order. `prefer_asr` (default false) stages exact ASR words ahead of model agreement for that
segment; it helps where singing is close to speech. Other keys (title, references, identification evidence) are free.

`singers.json`: `{"codes": {"<code>": {"members": [names in layout.json member_colours], "voices": [cast IDs in layout.json heads]}}}`.
`members` colour the rim in `member_colours` order; `voices` are only cast confirmed singing in the recording (may be `[]`, no portrait lights).
An unlisted code is one member named by the code with no voices; a name missing from `member_colours` aborts.

`reviewed.json` (optional): `[{"segment", "row", "words": [{"word","start","end","p"}], "evidence"}]`, measured repairs.
`verified.tsv` (optional): `segment<TAB>row<TAB>source<TAB>evidence`, rows whose sync was checked against audio/render.
Anchor files (optional, any forced aligner or hand measurement): `{"episode"?, "segment", "rows": [{"row", "words": [...]}]}`.

## CLI

| Script | Usage |
|---|---|
| `align_lyrics.py` | `align_lyrics.py <ep>... [--model NAME_OR_PATH] [--online]` → `<id>_words.json` |
| `verify_rows.py` | `verify_rows.py <ep>... [--model M] [--small-model M] [--online]`; `verify_rows.py --rejudge <ep>...` (no model) → `manifest.json` |
| `song_cues.py` | `song_cues.py <ep>... [--anchors DIR]... [--anchor-glob '*_anchors.json'] [--id-prefix S] [--no-ass] [--join 0.8 --tail 0.3 --min-duration 1.0 --slack 0.3]` → `song_cues.json`, `songs.ass` |
| `render_proof.py` | `render_proof.py <ep> <cue json> <seconds> <name> [start]` → `proof/<name>.mp4` |

Library modules: `kf.py` (`kf`, `source_kf`, `plain`, `highlighted_text`), `singers.py`, `stage.py` (throw-away stage for composer runs).
`song_cues.json`: `{"required", "cued", "check_by_eye": ["<segment> <row>"], "cues": [...]}`; each cue has `id` (`<prefix>-<segment>-<row>`),
`kind`, `role`, `voices`, `singer`, `colours`, `source`, `source_kf` (relative to `start`), `target`, `start`, `end`, `speech_end`
(sung end), `timing_source` (`anchor|asr|turbo|small|reviewed`).

## Dependencies

`uv run --no-project --no-build --with faster-whisper --with 'av>=15,<17' python3 ...` for `align_lyrics.py` and `verify_rows.py`
Add `--offline` only after uv dependencies are cached; it controls package resolution, while the scripts' `--online` controls model downloads.
(numpy, and a cached `large-v3-turbo` CT2 model plus `Systran/faster-whisper-small`; `--online` permits downloads, only when the task allows it).
`song_cues.py`, `kf.py` and `singers.py` need only the standard library plus `fansub_lib` (fugashi/unidic-lite per `requirements.txt`).
`render_proof.py` and the `songs.ass` step call `compose.py` (or `episode.json` `composer`) and need layout, telops, assets and fonts; the proof also needs mpv and ffmpeg.
`build/src/full_16k.wav` and `build/whisper_words.json` come from the main pipeline (`fansub_lib.Episode`). Threads are capped at one per model.

## Limitations (carried over, not fixed)

- Every timing source here is Whisper cross-attention. `find_alignment` is an internal faster-whisper API; words are contiguous, so
  instrumental gaps are absorbed into words, and edge rows of a block take the block boundary. Agreement between sources, probability
  thresholds (`p < 0.1`, a quarter of words) and the `cost` tuple in `song_cues.py` are triage heuristics, not measured error. Agreement
  alone was never confirmed by ear or by a synced render; `verify_rows.py` marks every unverified row
  `failed`, and `song_cues.py` does not read that status.
- `reviewed.json` repairs reach `manifest.json` only through `--rejudge`; `song_cues.py` reads `reviewed.json` itself.
- Anchor (forced-aligner) words are displayed as given: if they are kana units rather than the lyric characters the highlight text differs
  from the source text. `song_cues.py` lists such rows in `check_by_eye`, it does not repair them.
- A line ends at its sung end (+`--tail`, at least `--min-duration`), joined to the next row across gaps ≤ `--join`; no instrumental
  detection exists beyond that.
- `songs.ass` is composed through the portrait compositor in a stage and never viewed in a render by these scripts; run `render_proof.py`
  and inspect frames. Nothing here was run on audio, a model or the composer after packaging; only syntax, import and synthetic
  pure-function checks (tags, anchoring/matching, judging, block parsing) were done. Production quality is not claimed restored.
