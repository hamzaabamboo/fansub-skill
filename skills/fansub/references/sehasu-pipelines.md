# Sehasu pipelines: from tracked graphics and reviewed sheets to the ASS the verifiers read

Closes the path `graphic_track.py → graphic_edges.py → graphic_motion.py` → **graphics ASS** → gates, and `review/part-NN.tsv` → **cues** → **merged ASS** →
variants → candidate → burn → `final_verify.py`. Methods and measured limits are in `sehasu.md`; this file is the exact commands and schemas.
All commands run from `skills/fansub/scripts/` as `./run.sh <script> <episode_dir>` (or `uv run` with the same `--with` set). Nothing here needs a dependency
beyond `requirements.txt` plus system `ffmpeg`, `ffprobe`, `mpv`. Subpackages: `sehasu_graphics/` (graphics) and `sehasu_dialogue/` (dialogue); each
script bootstraps `scripts/` onto `sys.path`, so shared modules (`fansub_lib`, `graphic_*`, `graphics_gate`, `review_rows`) import normally.
Placeholders: `examples/sehasu/` (`graphics.config.example.json`, `kinds.example.json`, `inventory.example.tsv`, `entrances.example.json`,
`episode.sehasu.example.json`). They carry no real names, colours or coordinates; measure every value from the episode.

## 1. Graphics

Layout: `<ep>/build/graphics/` holds every file below; `<ep>/fonts/` the fonts; `<ep>/<video>` the 1080p master (constant frame rate).

| # | Command | Reads | Writes |
|---|---|---|---|
| 1 | `graphic_track.py <video> <inv.tsv> <kinds.json> <out> [ids] [--chain short:long]` | inventory, kinds | `tracks_raw.json`, `tracks/<id>.npz` |
| 2 | `graphic_edges.py <video> <out> [--partial kinds] [--wipe id:ground=r,g,b:bar=r,g,b:probe=x0,x1:centre=x]` | tracks | `edges.json` |
| 3 | `graphic_motion.py <video> <out> <spec.json>` or `sehasu_graphics/entrances.py <video> <out> <spec.json>` (adds `card`, `rise`, `also`) | tracks | `motion.json` |
| 4 | `sehasu_graphics/export_tracks.py <ep>` | 1-3 + inventory + config | `telops_tracked.json`, `telops_en.tsv`, `telop_coverage.json` |
| 5 | `sehasu_graphics/typeset.py <ep>` | `telops_tracked.json`, config, video frames | `graphics.ass`, `graphics_layout.json`, `graphics_inventory.tsv` |
| 6 | `graphics_gate.py <graphics.ass> <graphics_inventory.tsv> <ep>/fonts 1920x1080 <duration> [dialogue.ass]` | 5 | exit 1 on any error: **graphics gate** |
| 7 | `graphic_contain.py <video> <graphics.ass> <inventory.tsv> <kinds.json> <out>` | 5 | `contain.json`; exit 1 on a failing cover frame: **containment gate** |
| 8 | `sehasu_graphics/render_check.py <ep> <name> ref\|motion\|<id>:<frame>,...` | 5, video | `sheets/render_<name>_NN.jpg` (source above render; evidence to open, not a gate) |
| 9 | `sehasu_graphics/yields.py <ep>` | tracked, `whisper_words.json`, sheets | `dialogue_yield.tsv` (candidates for `layout.yield_to`) |

Step 7 takes the inventory with its **tracker** columns (`inventory.tsv`), step 6 the generated `graphics_inventory.tsv`. Also run `plate_check.py` for plates and
`gate_motion.py` for slide-ins as `sehasu.md` §6-§7 describe; they are unchanged.

### Files
- `inventory.tsv` (tab-separated, header, no quoting): `id kind first last box ink edge speaker jp en`. `first`/`last` seconds the graphic is known to be on screen;
  `box` = `x,y,w,h` or empty (then the kind's `roi`); `ink` = `r,g,b;r,g,b` or empty (then the kind's); `edge` = `light|dark` or empty. `jp`/`en` carry the
  source text and the reviewed English (`\N` = explicit line break). Ids are `[A-Za-z0-9_]`, unique, and become the ASS `Name` field.
- `kinds.json` (tracker): `{kind: {"roi": [x,y,w,h], "ink": [[r,g,b]], "motion": "none|scale|flip|slide|shift", "edge": "light|dark|null"}}`.
- `graphics.config.json` (typeset; keys documented in `sehasu_graphics/config.py`): `video`, `fonts {round, serif}`, `kinds` (per tracker kind: `skill_kind`
  `talk|card|narration|comment|plate_role|plate_name`, `form` `caption|boxed`, `family`, `stack`, `ink`, `edge`, `cap`, `height`, `squeeze`, `rigid`, `lines`,
  `cover` `fixed|bubble`, `notch`, `entry_rule` `sliding|title|plate`, `soft`, `speech`, `hinted`, `motion_blur`, `normalise_fill`, `caption {size,min_size,room_min,gap}`),
  `stacks`, `covers {fixed, plates, centred, flag, bubble}`, `panel_titles`, `chains`, `fades`, `lines`, `accents`, `splits`, `anchors`, `stack_above`, `skip_layers`,
  `drops`, `talk_floor`, `fade_floor`, `coverage_notes`. Every inventory kind must exist in both `kinds.json` and `kinds` here. Fixed cover rectangles and bubble band colours
  are measured on gridded source frames (`sehasu.md` §6); a kind with neither a `covers.fixed` entry nor `cover: bubble` stops typeset with a named error.
- `entrances` spec (`entrances.example.json`): `{id: {"method": shift|panel_edge|profile|card|rise, ..., "also": [ids]}}`; parameters in the `entrances.py` and
  `graphic_motion.py` docstrings. Output `{id: {"motion": {frame: [match,dx,dy,sx,sy,1]}, "hold_first": settled}}`.
- `edges.json` per id: `{fade {frame:[alpha,corr]}, alpha {frame: a}, partial {head,tail}, reveal {frame:[x0,x1]}}` (`alpha` only when the ramp qualifies).
- `telops_tracked.json` row: tracker fields plus `jp en speaker kind(skill kind) kind_detail(tracker kind) start end edge outline_px rim motion alpha reveal motion_type cps`.
  `motion_type` is `cut|move|fade|wipe|still-edge`; `rejected_motion_frames` counts frames the kind's entry rule dropped.
- `graphics.ass` event contract (what steps 6-7, `merge.py` and `final_verify.py` read): `PlayResX/Y` equal to `size`, `WrapStyle: 2`, `ScaledBorderAndShadow: yes`,
  styles `GfxCap GfxPlain GfxSign GfxShape` (fonts from config `fonts`, present in `<ep>/fonts`), events with `Name` = inventory id. Boxed kinds: layer 10 cover
  (`GfxShape`, `\1c&H00BBGGRR&`, `\p1`, optional `\clip(x0,0,x1,1080)`, `\alpha` on faded frames) and layer 11 English. Captions: layers 20+.
  Frame `n` boundaries are written `(n - 0.5) / fps` so centisecond rounding cannot reach a neighbour.
- `graphics_inventory.tsv`: `id kind status jp en`; `status` is `typeset` (an event with that Name exists) or `dropped:<reason>`. Only config `drops` creates a drop;
  an untracked or eventless id exits 1 in steps 4 and 5 and fails step 6. Drop only with approval and say so in the reason.

## 2. Dialogue

Inputs: `whisper_words.json`, `asr_segments.json`, `review.txt` (`run_whisper.py`, `asr_speakers*.py`, `segment_asr.py`), `src/source.m4a`, episode.json (§3).
This is a separate route from `build.py`/`gate.py`/`render.py` (the telop route), which does not read `graphics.ass`/`graphics.inventory`; only `sehasu_dialogue/build_ass.py` merges them.

| Command (`sehasu_dialogue/…`) | Effect |
|---|---|
| `build_ass.py <ep> asr` | prints ASR seam / overlap / hallucination flags |
| `build_ass.py <ep> sheet` | `build/review/part-NN.tsv` (refuses over existing sheets) |
| `build_ass.py <ep> import` | `build/translation-*.json` into blank `en` cells (schema in `sheets.py`) |
| `decision_ledger.py <ep> build\|apply\|check` (shared script) | `speakers/decisions.tsv`, speaker codes into the sheets |
| `build_ass.py <ep> check` | all gates in order, writes nothing |
| `build_ass.py <ep> build` | the same gates, then `<stem>.ass`, `<stem>.srt`, `build/timing_report.json` |
| `variants.py <ep> [top-pick] [neutral]` | per-variant `variant.ass/srt`, `sheets.tsv`, `gates.json`, `source-hashes.json` |
| `candidate.py <ep> prepare <variant> [--replace]` | manifest with hashes; requires empty error lists and a known-issues file |
| `encode.py <ep> <variant> [--length S]` | frozen prepared `input.ass` + hash-checked source/audio → mpv/libass burn + original AAC copy → `render.mp4` (or a speed sample) |
| `candidate.py <ep> check <variant> <mp4>` | runs `candidate_checks.py` into `<variant>-candidate/checks.json` |
| `final_verify.py <ep> <mp4> --ass <variant>-candidate/input.ass [--source video]` (shared script) | per-frame proof using the exact frozen variant ASS, including Neutral fill; use the full path below `build/variants/` |
| `candidate.py <ep> export <variant> <mp4>` | requires current hash-matched decode/structure checks, then copies frozen ASS/SRT and moves the MP4 |

Sheet header `id start end spk mode voice jp en note` is the one `review_rows.py` checks (`sehasu.md` §10-§11 for semantics). `spk` is a cast `code`, `A/C`, `B:A+C` or `-`.

### Local master setup

Put the unchanged local video at the path named by `episode.json` `video` (the example uses
`build/src/source_1080.mp4`). Create `build/src/`, then extract the audio with these separate commands:

```sh
ffmpeg -nostdin -v error -threads 2 -i <master.mp4> -vn -c:a copy <ep>/build/src/source.m4a
ffmpeg -nostdin -v error -threads 2 -i <ep>/build/src/source.m4a -ac 1 -ar 16000 <ep>/build/src/full_16k.wav
```

The first command requires AAC audio for the m4a/copy route. For another input codec, explicitly
choose an AAC conversion and use that same extracted audio as the later candidate's source-audio
reference. Keep its timestamp origin aligned with the video. `fetch.py` is the separate URL-download
route; a placeholder `example.invalid` URL is not a local-master input.

### Reviewer-authored speaker evidence

`decision_ledger.py build` combines review decisions with model opinions; it does not author identity
evidence. Prepare these files under `<ep>/build/speakers/` after reviewing source-linked rows:

- `decisions.src`: headerless space-separated `id code level reason`, one line per kept sheet row;
  `reason` is the remaining text. `code` equals the sheet speaker value; `level` is C/S/M/W. Keep
  uncertain rows W rather than inventing confirmed identity.
- `caption_truth.tsv` (optional): headerless tab-separated `id start end speaker similarity first-last words caption asr`.
  `speaker` is a configured cast name. `first-last` is an inclusive pair of zero-based indices into
  nonempty Whisper words flattened and sorted by start time, exactly as `decision_ledger.load` does.
  This is source-reviewed caption/word correspondence, not an automatic guarantee from OCR.
- `rows.tsv.scores.json` (or the explicit final CLI argument): `{row_id: {"centroid": {cast_name: cosine},
  "classifier": {cast_name: probability}}}`. It must cover every kept row. Assemble this adapter from
  the actual scored spans: `vote_speakers.py` supplies per-model cosine columns in `rows_vote.tsv`;
  an independently configured classifier can supply per-row probability scores. Check matching row IDs, spans and
  model provenance. They are different schemas; neither file is directly interchangeable with this
  JSON. A missing model opinion remains an empty dictionary, never an invented score.

Then run `decision_ledger.py <ep> build [scores.json]`, review its output and run `check`. The strict
builder requires C/S/M evidence; explicitly selected candidate variants preserve W rows separately.

`cached_speaker_bench.py` is an optional advanced consumer of precomputed embeddings, not a fresh-episode
score producer. It additionally requires `voice.reference` (workspace-relative reference episode),
`voice.models` (ordered, equal-width embedding blocks), and `build/speakers/embeddings.npz` keyed
`<episode-directory-name>:<start:.3f>:<end:.3f>` (start clamped to zero, end at least start + 0.6 s).
Supply vectors for every anchor, held-out truth span, reference caption cue and scored review row.
`bench_truth.tsv` is headerless `id start end cast_name`; reference `cues.json` must match caption
decisions in reference `build/speaker_stats.json` (`why: caption`, `new`, `id`, `jp`). No bundled
producer writes that concatenated embedding-cache schema. An operator must construct it from
compatible model outputs with recorded provenance; skip this optional benchmark when those inputs
are unavailable. Its `cached-benchmark.json` `rows[id].scores` can then feed the classifier adapter.
Same-data model selection is diagnostic, not independent held-out final evaluation.

### Which entrypoint gates what
| Gate | Entrypoint | Fails on |
|---|---|---|
| Row gate | `review_rows.py <ep>`; also first in `build_ass.py check` | ASR word edges, segment ownership, evidence, English charset |
| Speaker evidence | `decision_ledger.py <ep> check`; also in `build_ass.py check` | any kept row without C/S/M evidence equal to its sheet speaker |
| Dialogue gate | `build_ass.py check\|build` | overlap, cps > 20, floor 0.8 s, > 84 chars, line fit, reply over main line |
| Graphics gate | `graphics_gate.py` standalone; `build_ass.py check\|build` through `merge.py` | PlayRes/WrapStyle, fonts, style collisions, ids without events, bad times, undefined styles |
| Merge | `merge.py` (`build_ass.py`) | missing graphics inputs, graphics ASS equal to the output, any graphics gate error |
| Yield gate | `build_ass.py check\|build` (`merge.yield_errors`) | `layout.yield_to` cue unknown, graphic without events, any gap in the graphic's coverage of the cue |
| Containment | `graphic_contain.py` | cover side over foreign pixels or a frame line, any live frame |
| Output integrity | `build_ass.py build` | ASS changed outside the build (hash in `timing_report.json`) |
| Candidate | `candidate.py prepare\|check` | gate errors, cps, changed sources, missing known-issues file, stream/audio/frame mismatch |
| Delivered picture | `final_verify.py` | missing cast-fill text on an interior frame, changed pixels outside cues and graphics |

`yields.py` only proposes: a talk caption that carries the same utterance may let its dialogue cue yield; compare meanings first (`sehasu.md` §2, §8).

Variant gates record the exact ASS/SRT hashes. `prepare` refuses changed outputs or stale source
inputs; regenerate variants instead of editing generated ASS. Replacement validates both prior
export hashes before touching either frozen input. Prepared and last-exported hashes are separate;
repeated preparation before an export retains the last successful export's ASS/SRT/MP4 hashes.
Export validates all three targets before copying either sidecar. Strong C/S/M rows must still match their evidence
decision; a candidate policy changes only unresolved W rows. Neutral fill defaults consistently to
`&H00C0C0C0&` when omitted, including in delivered-picture verification.

## 3. episode.json keys used (see `examples/sehasu/episode.sehasu.example.json`)
`output_stem`, `video`, `size`, `review_part_seconds`, `encoder`, `encoder_options`, `speakers.<Name> {code, confirmed, fill, edge, deep, anchor}`, `both {fill, edge, deep}`,
`layout {font, size, spacing, outline, rim, shadow, align 8|2, x, margin_v, overlap_y, max_width, zones[{from,to,y,overlap_y}], width_overrides, yield_to}`,
`graphics {ass, inventory}`, `variants {dir, picks, neutral_fill, label, known_issues}`, `asr_glossary`. `confirmed` must name on-video evidence for the speaker.
`picks` is a tab-separated file `id speaker` covering every weak row. Encoder thread settings should respect the two-thread cap.

## 4. What has been run
Verified on a synthetic 1920×1080 clip with two instances (no real media): tracker → edges (fade ramp) → export → typeset → graphics gate → containment → sheet → decisions →
`build_ass check/build` with a yield → variants → candidate prepare/check → 5 s burn → `final_verify.py`; negative runs: blank sheet, untracked inventory id, yield not covering
a cue, hand-edited output ASS. Not exercised on real footage: bubble/notch detection, flip/slide/scale motion mapping, wipes, `card` and `rise` on a real entrance,
`render_check.py` sheets, the full-length encode. Not included: the 480p signature scan and OCR cross-check, gridded measurement sheets, and the
caption-band colour and voice-evidence scripts.
