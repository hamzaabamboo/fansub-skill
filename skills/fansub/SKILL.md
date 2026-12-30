---
name: fansub
description: Subtitle existing archive episodes or local video masters with natural English, speaker colours and an ASS plus a hardsubbed MP4 at the requested resolution. Translate on-screen graphics and add Japanese karaoke when in scope. Use for new fansubs or corrections to translation, speaker attribution, timing, layout or typesetting. Clip montages go to kirinuki.
---

# Fansub — full-episode subtitles

Expect somebody to look at every frame. Everything comes from the audio and the video's pixels, measured,
then checked line by line by you. Read before step 1:
- [`references/quality-rules.md`](references/quality-rules.md): what a finished fansub has to satisfy, and which script checks it.
- [`references/style.md`](references/style.md): look, layout and timing rules, with one worked example.

Read when the job needs it:

| Job | Reference |
|---|---|
| Several voices, word-reference maps, accelerated exports | [`production-methods.md`](references/production-methods.md), then [`validation-limits.md`](references/validation-limits.md) |
| Live-footage variety graphics, the Sehasu style: plates, panels, coloured captions, per-frame covers and motion | [`sehasu.md`](references/sehasu.md) |
| The connected route for that style, from tracked graphics to gated ASS (`sehasu_graphics/`, `sehasu_dialogue/`) | [`sehasu-pipelines.md`](references/sehasu-pipelines.md) |
| Song cues and karaoke timing | [`karaoke-tools.md`](references/karaoke-tools.md) |
| Concerts, song videos, subtitles drawn by a web player | [`live-concert-karaoke.md`](references/live-concert-karaoke.md) |
| Radio or talk video with round speaker portraits | [`portrait-compositor.md`](references/portrait-compositor.md), [`portrait-tools.md`](references/portrait-tools.md) |
| After a correction, a failed method or a delivery | [`improvement-loop.md`](references/improvement-loop.md) |

The base `build.py`/`gate.py`/`render.py` route and `sehasu_dialogue/build_ass.py` are separate: only the second one
reads a `graphics.ass`. `examples/episode.example.json` is a skeleton with placeholders. `scripts/demo_episode.py`
writes a complete made-up episode to try the route on. Setup and `FANSUB_WORKSPACE`: the repository `README.md`.

Only subtitle and publish what you have the rights to. `fetch.py` reads public pages as an anonymous visitor.

## Ground rules
- **A complaint is about exactly what it names or shows.** Crop that spot from the source and the render before you
  decide what is wrong.
- **Measure, never estimate.** Positions, sizes, colours and times come from pixels or model output.
  Check every instance on every frame it is on screen, including slide-in/out, and report checked/total.
- **Never weaken a check to pass it**, and never keep a defect you noticed without saying so.
- **Fast loop.** Keep long media/model jobs in a monitored foreground session with a persistent log,
  one heavy job at a time, low priority and at most two threads. Report progress and ETA from the live
  process, not an earlier run. Recompute only changed inputs; render the affected frame before a full encode.
- **One owner.** Assign build/encode ownership once; the coordinator checks artifacts independently.
  Label relayed results as relayed.
- **No guessing, no hand fixes.** A wrong line means a wrong pipeline rule or wrong reviewed data: fix
  the script or `curated_*.tsv`/`telops_en.tsv`, never the ASS output.
- Episode dir `<episode_dir>` (any directory) with `episode.json`; work files in its `build/`
  (keep `build/src/` media out of version control). Never /tmp. Check free disk space before heavy steps and keep 5 GiB free.
- Process locally by default. Use a hosted route only when it was asked for in the current task. Record
  scope and cost, verify downloaded results and stop the runtime you started.
  Subagents handle independent slices with disjoint outputs; check each result yourself.
- English reads like a person wrote it. The optional [antislop](https://github.com/miqdadbadjuber/anti-slop) skills
  (`antislop`, `antislop-copywriting`) are a good checklist for that.
- No template look: whoever asked for the subtitles picks each episode's look from options grounded in the video (§1).
  A clear direction, such as dialogue colours matched to costumes, is already a choice.

## Local masters and dialogue-only projects

- Keep the original master in place and read it directly. For dialogue-only delivery, skip telop OCR,
  replacements and Japanese subtitle generation. Budget disk and run one low-priority, thread-capped
  media job at a time. Probe the exact local ASR and encode commands on a short source segment.
- Use local diarization only when a measured evaluation supports its turn boundaries. Attribute actors
  from voice models benchmarked on clearly attributed audio and caption-confirmed samples (§7).
  Lip/face interpretation and mouth-movement active-speaker detection are not attribution evidence.
  Record the selected attribution policy before interpreting confidence flags. Under an agreed
  closest-match policy, retain the ensemble's best candidate and diagnostics; a low score or short reply
  alone does not create a new listening-only gate. Context flags contradictions; speculative turn-taking
  or phrasing does not override voice evidence. See the production-methods decision rules.
- Give every emitted spoken cue its selected model attribution or explicit identity correction before
  burning; preserve the policy and evidence in the report. Split distinct speakers and label actual
  unison membership explicitly. Keep genuine missing speech and mixed-turn defects separate from
  confidence diagnostics. Never describe a model default as independently verified identity.
- Freeze the exact ASS and check all cues for source fidelity, readable English, at most two lines
  and the configured CPS cap. Verify each cast colour and
  every exceptional layout in short renders. Finish the review before burning so corrections do not
  force a restart. Keep genuine group replies and separately colour each voice in a shared cue.
- Only the full-decoded final MP4 establishes playback. Check duration, audio, subtitle coverage and
  actual decoded colours. Retain editable cues, the review data and a decisive proof image. Discard
  reproducible extraction and preview files after validation.
- Review contact sheets in bounded batches at the necessary resolution. Record coverage and only carry
  forward disputed cue numbers, decisions and evidence locations.

## Short promos and animated PVs

- Cut to the scope that was asked for with `trim_end`, the boundary before the first excluded frame, measured with scene
  detection. `render.py` stops the video there and fades the audio over 100 ms.
- Music-heavy audio: run a vocal separation model plus several ASR models, and decode windows with overlapping voices
  separately. Take the wording most models agree on, and onsets from the dips of the vocal stem. Report the minority readings.
- Without a self-introduction that matches the lines, voice models cannot name acted characters. Use one dialogue style
  and record the measured similarity instead of inventing character colours.
- Coexisting on-screen lines need disjoint `telops_en.tsv` boxes, because `telop_dense.py` cuts overlapping boxes at the
  handover. Fold furigana into its base line's row. For thin lettering on plain backgrounds set `caption_anchor` position and
  `size` from the OCR glyph boxes and pin the ink with `ink_regions`. Use `frame_spans` and `fades` when lettering
  fades in before OCR can read it.
- When the source lettering zooms, drifts, blurs or fades: `curated_to_cues.py`, `telop_signs.py`, `telop_motion.py`
  (measure), `telop_motion.py --apply`, `build.py`, `render.py`. The gate's entry check then renders every opaque frame.
  Scale through `\fs`, never `\fscx`.
- A supplied script is authoritative: use it word for word. A line over 20 cps with no timing room goes into `cps_kept`;
  the gate still prints it. A new version of the wording is a new episode directory, and the old one stays untouched.
- Render looks that were not chosen with `render.py --look <name>`.

## Scripts
`run.sh <script.py> --help` prints what any script reads, writes and needs. Run pure-Python steps as
`<skill_dir>/scripts/run.sh <script> <ep>`, and model steps with the `uv` line in their help text. `fansub_lib.py` (episode paths, text normalisation, ASS colours, font widths)
and `telop_measure.py` (cached pixel measurements) are shared modules, not steps.

| Step | Script | Reads | Writes | Speed |
|---|---|---|---|---|
| 0 | `demo_episode.py` | a font file | a complete made-up episode to try steps 5, 8, 9 and 10 | seconds |
| 1 | `fetch.py` | `source_url` | `build/src/` video, audio, 16 kHz wav | minutes, monitored |
| 1 | `measure.py` | source/render frames | printed row/column measurements | seconds |
| 1 | `preview.py` | ASS | `build/frames/<name>.jpg` | seconds |
| 2 | `run_whisper.py` | wav | `whisper_words.json` | ~10 min, monitored |
| 3 | `asr_speakers.py` | words, `speakers.*.anchor` | `words_spk.json` | minutes, monitored |
| 3 | `telop_colours.py` | video, `telop_band` | `telop_speakers.json` (caption-colour speaker hits) | minutes, monitored |
| 3 | `segment_asr.py` | `words_spk.json`, `telop_speakers.json` | `review.txt`, `asr_segments.json` | seconds |
| 3 | `asr_speakers_onnx.py`, `vote_speakers.py` | audio, anchors, cue spans, cached models | word/row speakers, all candidate scores and ensemble diagnostics | cached; one resident local model |
| 4 | `review_packets.py` | vote and cue tables | review packets and conflicts | seconds |
| 4 | `redecode_windows.py` | explicit windows, source audio | incremental word-timed corrections | resumable; record backend |
| 4 | (you) | `review.txt` | `curated_*.tsv` | |
| 5 | (you) | curated | `en_*.txt` | |
| 5 | `curated_to_cues.py` | curated, English, words | `cues.json`, `curated_align.txt` | seconds |
| 5 | `maps_to_cues.py` | word-reference tables, selected attribution policy, identity corrections, songs | cues and completeness/provenance report | seconds; inspect reported omissions |
| 6 | `ocr_telops.py` (macOS Vision, fails on some systems; a RapidOCR scan is the safer route, §6) | video | `ocr.json` (1-s OCR of every on-screen text) | minutes, monitored |
| 6 | (you) | `ocr.json` | `telops_en.tsv` (every caption/plate/sign: time, box, kind, speaker, JP, EN) | |
| 6 | `telop_dense.py` | `telops_en.tsv` | `telops_tracked.json` (frame-exact spans read with RapidOCR, ink colours) | ~8 min first run, resumes from `telops_dense.jsonl` |
| 6 | `telop_coverage.py` | `ocr.json`, `telops_en.tsv` | `telop_coverage.json` (untranslated on-screen Japanese; must be empty or approved in `telop.dropped`) | seconds |
| 7 | `speaker_bench.py` | cues, caption-confirmed lines | `speaker_bench.json` (accuracy per local speaker model) | minutes, monitored |
| 7 | `speaker_stats.py` | cues, `telops_tracked.json` | `speaker_stats.json` (caption-confirmed lines = ground truth); `--apply` writes speakers into `cues.json` | minutes, monitored |
| 7 | `speaker_classify.py` | ground truth, bench embeddings | `speaker_classify.json` (held-out accuracy per C, per-line speaker + probability); `--apply` relabels uncaptioned lines | seconds |
| 8 | `telop_signs.py` | `telops_tracked.json`, cues | `telop_signs.json` (typeset captions, plates, panels) | seconds cached; ~2 min after a `telop_measure.py` change |
| 8 | `telop_motion.py` | tracked spans, `telop.motion` | `telop_motion.json` (per-frame path, zoom, opacity, blur); `--apply` makes the sign follow it | seconds |
| 8 | `sign_spans.py` | video, `sign_detect` | frame-exact spans of repeated graphics written into `episode.json` `signs` | ~1 min |
| 8 | `build.py` | cues, signs, `episode.json` | ASS, SRTs, `timing_report.json` | seconds (`audio_env.npy` cached) |
| 9 | `plate_check.py` | ASS, signs | per-frame red/green for boxed text (cover inside walls, frame ring intact, fill) | seconds per plate span, cached renders |
| 9 | `gate.py` | ASS, signs, `telop_coverage.json`, `episode.json` | exit 1 unless all pass, checked/total each: `plate_check` green, no stacked/overlapping caption pair (plates included), every coverage item an approved drop (`telop.dropped`), dialogue + caption English ≤ 20 cps, speaker EN/JP fill vs outline WCAG contrast ≥ 3.0 | plate spans cached; minutes cold |
| 9 | `box_qa.py` | ASS, signs | `box_qa.json` + source-above-render sheet of boxed text | seconds |
| 9 | `qa_telops.py` | ASS, signs | `telop_qa.json` + sheets: every caption's centring, edge, colour | minutes, monitored |
| 10 | `render.py` | ASS, video, audio | runs `gate.py` first and refuses on failure (no bypass); `<stem>.mp4`; logs burn %, speed, ETA every 5 s | ~5 min, monitored |
| 10 | `render_composed.py` | episode composer, frozen cues/timing/layers, delivery profile | portrait-composed MP4 and ASS | actual local/remote rate; reconcile equivalent gates and omissions |
| 10 | `sweep.py` | MP4, timing report | `sweep_report.json`, sheets at start/middle/end of every line | minutes, monitored |

Additional source-graphics and review tools (schemas and commands in `references/sehasu.md` and each script's `--help`):

| Stage | Scripts | Purpose |
|---|---|---|
| Graphics | `graphic_track.py`, `graphic_edges.py`, `graphic_motion.py` | Template tracks, fades, partial/wipe reveals, refined entrances |
| Graphics QA | `graphic_contain.py`, `graphics_gate.py` | Per-frame cover containment and inventory/ASS consistency |
| Review | `review_rows.py`, `decision_ledger.py` | Row-sheet checks and explicit speaker evidence |
| Audio | `asr_gaps.py`, `audio_repeat.py` | VAD/ASR gaps and matching replayed audio |
| Delivery | `final_verify.py`, `candidate_checks.py` | Delivered-frame differences and hash-tied candidate checks |
| Portraits | `compose.py`, `portrait_signs.py`, `lifecycle.py` | Four-slot composition, state-catalogue signs and speech lighting |
| Portrait inputs/QA | `portrait_tools/state_scan.py`, `face_centres.py`, `export_check.py`, `overlap_proof.py`, `contact_sheet.py` | State inventory, crop centring and delivered portrait/text checks; all paths below `portrait_tools/` |
| Lyric tracing | `lyric_trace.py` | Printed static lyric lettering to ASS drawings, one per character group |
| Karaoke | `karaoke/align_lyrics.py`, `verify_rows.py`, `song_cues.py`, `render_proof.py` | Lyric timing candidates, review manifest, song cues and proof clips; all paths below `karaoke/` |
| Sehasu graphics | `sehasu_graphics/export_tracks.py`, `typeset.py`, `covers.py`, `entrances.py`, `yields.py`, `render_check.py` | Tracker output to graphics ASS, covers and yield proposals; all paths below `sehasu_graphics/` |
| Sehasu dialogue | `sehasu_dialogue/build_ass.py`, `variants.py`, `candidate.py`, `encode.py` | Reviewed sheets to gated merged ASS, frozen candidate encoding and checked export; all paths below `sehasu_dialogue/` |

`graphic_video.py` is the shared frame decoder. `final_verify.py` targets the Sehasu row-sheet
ASS schema (cast-named styles and layer 1), not every renderer; read its contract before choosing it.

## 1. Episode config, source and look
Write `episode.json` (copy `examples/episode.example.json`): `output_stem`, `title`, `source_url`, `speakers`
(nameplate colours, `anchor` = seconds of that person's own self-introduction, optional
`pill_pos`/`overlap_pos`/`telop_fill`), `both`, `layout`, `styles`, `segments`, `signs`,
`asr_glossary`, `match_aliases`, `telop` (see `telop_signs.py` docstring). Copy `fonts/`; check
every glyph you need renders, unusual letters in a name first. Run `fetch.py`. Measure the layout from
clean frames (`measure.py <ep> --source <t> [x]`). Study clean frames from several scenes of THIS
video (its captions, fonts, colours, outlines, where it puts text, how it names people), then show
3 materially different looks grounded in it: the same 4 moments rendered per option
(`build.py --look`, `preview.py --ass`), 2–3 lines each on source frames, strengths, trade-offs.
Wait for their pick; record it and its source frames in `INDEX.md`. Steps 2–7 run meanwhile.
If the direction is already chosen, go straight to source-based previews in that style.

Look options step: write each option as `build/looks/<name>.json` (top-level keys override
`episode.json`; `speakers` merge per speaker), run `build.py <ep> --look build/looks/<name>.json` →
`build/looks/<name>.ass`, then `preview.py <ep> --ass build/looks/<name>.ass` at the same 4 moments.
The picked option's keys are copied into `episode.json`.

`speakers.<name>.first_seen` (seconds): `speaker_classify.py` never assigns that speaker to a line
starting earlier (a person not yet on screen). Record the evidence in `first_seen_evidence`.

`max_shape_event` (seconds, top level): `build.py` splits every `\p1` cover/shape event longer than
this into chunks, because libass drops a long-lived shape after a seek into its middle. 10 works.

`telop` keys for boxed replacements (kinds listed in `replace`: name plates, role lines, narration
panels; the Japanese is covered with the panel's own colour and English set inside):
- `replace` [kinds]: kinds typeset as boxed replacements; every other kind is a caption with English above it.
- `replace_style`: ASS style of the replacement English. Its colour is measured from the Japanese it replaces.
- `replace_settle` [kinds]: start the cover when the graphic stops moving (plates slide in), via `settled()`.
- `replace_full` [kinds]: cover the whole measured box (`background(full)`), then `clamp_box()` snaps it
  to the box walls, measured from the glyph-free margin strips so heavy JP strokes cannot shrink it.
- `replace_grow` [kinds]: widen the cover to the panel's colour span (`panel_span()`), height clipped to
  the JP glyph rows (`glyph_box()`); for role lines on a strip with separators.
- `replace_lotus` [kinds]: keep a notched ornament at the right end of a panel visible.
- `replace_margin` (px, default 4): free space on every side. One-line text gets the largest size whose glyph outlines
  (`Styles.ink`) fit the cover in both directions. Nothing is stretched or squeezed.
Plate order in `telop_signs.py place_boxed()`: settle span → measured background/box
(`replace_full`) → `clamp_box` walls → `replace_grow` panel span and glyph rows → ink sizing
(`fit_box`) → cover event (layer 7) then English (layer 9). Name plate and role line are
separate rows with their own boxes. `plate_check.py` checks the result on every frame.

## 2. ASR first
`run_whisper.py` → `whisper_words.json`: the base for text and timing. YouTube captions and older
transcripts only help correct mishearings.

## 3. Speakers from the voice model
Before adding a model or attribution method, compare current primary-source results and known failures
with the episode's short/overlapping speech and this machine's resources. Benchmark a bounded pilot
before a full run; reuse cached embeddings and record why unsuccessful alternatives were rejected.
`asr_speakers.py` (per-word scores), `telop_colours.py` when the video colour-codes captions by
speaker, then `segment_asr.py` → `review.txt` (lines split at pauses and speaker changes; lowercase
labels are weak; `tel:` shows caption-colour evidence).

## 4. Review every line yourself
Read all of `review.txt`; write `build/curated_*.tsv` (`SPK<TAB>m|o<TAB>JP[<TAB>@seconds]`, SPK = a
speaker `code`, `B` for unison):
- Text: what Whisper heard, mishearings fixed (glossary names exact).
- Speaker: model labels plus caption-colour evidence. List weak rows with their audio evidence and
  uncertainty. Dialogue context alone does not establish identity; explicit self-identification or a
  correction by somebody who knows needs source evidence and valid cue boundaries. Such corrections
  win; speculative overrides do not. Label closest-model defaults honestly under the selected policy.
- `B` only for unison; a line shared between people becomes two lines.
- `o` = backchannel; never the same speaker as the line it interrupts.
- Complete thoughts, cut at clause ends; sentence-final うん。/はい。 stand alone. `@seconds` only for
  speech Whisper missed.

## 5. English, one line per Japanese line
`build/en_*.txt` in the same order: natural English for that line (not word-for-word, nothing carried
into the next line), ≤84 chars, ≤20 cps. TL notes only for outside facts.
`curated_to_cues.py` → `cues.json`; it fails on unmatched lines, count mismatches, order errors.

## 6. Every on-screen text
Run the 1-s scan with RapidOCR, not `ocr_telops.py`: the Vision recogniser fails on some systems.
`scan_rapidocr.py <video> <out_dir> <end_seconds>` expects 1920×1080 at 30 fps and macOS VideoToolbox.
Use `<episode_dir>/build` as its output directory. For other sources adapt the decoder geometry and sampling
to the probed source before running it. Write the same
`build/ocr.json` schema, then write `build/telops_en.tsv` from it: every caption, name plate (name and
role line), card, table, comment and label, with kind and speaker, checked against frames. Then
`telop_dense.py` for frame-exact spans (a frame belongs to the caption that reads best there, so
similar neighbours cannot swallow each other) and `telop_coverage.py`: its list must be empty or
each remaining item approved as a drop.

## 7. Speaker accuracy, measured
Caption-coloured speech gives ground truth. `speaker_stats.py` collects it; `speaker_bench.py`
scores local embedding models on it; `speaker_classify.py --models=<best two> --apply` trains on it
and labels every uncaptioned line. In one seven-voice test a classifier on two models beat the nearest centroid by four
points on held-out lines, and self-training on confident guesses did not help. Report the accuracy table and
which lines are classifier guesses (`speaker_classify.json` probabilities); never present them as confirmed.

Evaluate short/overlapping rows separately with blind known rows representative of the unresolved set.
Keep evaluation spans out of training, including overlapping audio. Report voter identities, margins,
and disagreements; concatenated embeddings share inputs and are not independent confirmation.
Self-training gains without new reliable resolutions do not justify another attribution sweep.
Keep unsuccessful method results so a successor does not repeat them as new experiments.

For the three-model path, preserve all candidate scores and the aggregation rule. Clear formal
introductions do not validate conversational host confusion. Record the episode's best-match or
validated-classifier policy; confidence thresholds stay diagnostic unless that policy establishes a
specific acceptance criterion. Apply guest-arrival constraints before choosing a default.

## 8. Typeset and build
`telop_signs.py` (must print `0 stacked pairs`), `sign_spans.py` for graphics that come and go,
`build.py`. Gates in `timing_report.json`: `main_overlaps` 0, `moved_from_curated` 0,
`backchannel_speaker_conflict` 0, `en_over_84_chars` 0, `en_cps_over_20` 0 (shorten English).
Keep released karaoke onset, sung end and relative `source_kf` timing out of dialogue retiming.
Report every omitted speech/sung row and its disposition; a zero-overlap/CPS report is not completeness.

## 9. Check before rendering
For a screenshot correction, first distinguish source Japanese, translated telop, spoken dialogue,
front glyph/outline and offset rear text/shadow. Match the exact time and crop in source and render.
Inspect the ASS events responsible for that visible element before deciding which layer is wrong.
Remove only a rejected rear layer while preserving the accepted front text, geometry, colour and footage. It is not a
request for a covering rectangle or a new design.

Render the corrected frame with the actual delivery renderer, inspect it and show it before
starting the full encode. Check entry/hold/exit for moving graphics and every affected instance/frame.
Keep the scope distinction explicit: checking one frame is not checking a lifetime, and checking many
frames of an invented design does not establish compliance with the requested correction.

Compare meanings before reporting duplicate English: dialogue and an informational card may legitimately
coexist. Suppress a dialogue cue only when source evidence establishes the same utterance/meaning.

`preview.py` frames at every flagged spot, source above render, defects named per instance.
`plate_check.py` must be all green; `box_qa.py` sheet and `qa_telops.py` sheets opened and read.
`gate.py <ep>` must print `GATE PASSED`; report its checked/total lines. A failure is fixed in the
pipeline or approved as a drop (`telop.dropped`), never by loosening a threshold.

## 10. Render and verify
Use the episode's documented build/render entrypoint; otherwise use `render.py`, which runs `gate.py`
and refuses on failure. Keep the monitored process capped as above, then run `sweep.py`; open every sheet.
Report the MP4 path, duration and full decode result. Update `INDEX.md`.
For a custom composer, reconcile the same applicable completeness, timing, layout and freshness checks
before export. Verify the actual encoder, resolution, audio, size and subtitle raster path; the planned
profile and an available GPU encoder do not establish what the delivered file contains.

Use a candidate exception only when explicitly authorized. Keep unresolved decisions and failed checks
in the manifest/known issues; preserve the official release gates. A neutral unknown-speaker style must
be distinct from every cast style and Both/unison; check the actual ASS values and existing contrast gate
before encoding. A best-pick variant remains a guess.

Tie QA to the exact ASS/output hash and inspected timestamps. After any replacement, invalidate old
screenshots and counts; identify which sidecars/other resolutions remain stale. Extract proof from the
final MP4 with external subtitle tracks disabled. Full decode, stream timestamps and sampled readable
frames prove different things; they do not confirm translation, speaker identity or whole-video quality.
