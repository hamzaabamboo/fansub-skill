# Production methods: multi-voice radio and karaoke

Use this reference for multi-episode production, voice-model ensembles, word-reference translation maps, portrait composition, karaoke or an authorized accelerated render route. It records methods used on two episodes of a radio show with several hosts and a guest, and their limits. Episode-specific layouts, colours, names and model paths remain episode data.

Read [`validation-limits.md`](validation-limits.md) before reusing a production route. It preserves
the code/data audit's failure mechanisms without implying that extraction repaired every one.

## Production order

1. Inventory source media, existing transcripts, cached models, actual dependencies and the requested delivery profile. Record the chosen source, resolution, codec/audio target and authoritative portrait assets.
2. Assign independent translation and graphics work immediately, with disjoint outputs. One person or agent does the integration and the encode. Give every release-blocking decision to somebody who can make it.
3. Select the compute route from installed support, measured remaining work and available resources. A one-thread local safety restriction is a resource choice, not a permanent backend requirement. Reuse an already working route when authorized.
4. Process audio and maintain explicit translation/word mappings. Reuse completed results. Fix wording and attribution from completed tranches while later audio runs.
5. Apply the episode's attribution policy, reconcile omissions, review the selected layout and fix concrete failures once. Freeze inputs for the full export.
6. Encode, inspect the actual output, verify its streams/duration/full decode, and deliver the files. Derive ETA from the real job. A separate benchmark is useful only when it answers an unresolved route choice; it is not a repeated approval stage.

When several people or agents work on one episode, an instruction in a queue is not work done, and an old result is not current progress. Read the running job and its output before you report status.

## Audio and translation interfaces

- `run_whisper.py`: full audio to word timestamps. Pin the working dependency environment in the documented command; one tested environment needed `--no-build` and `av>=15,<17`. Check the current script's Python requirement before choosing an interpreter.
- `redecode_windows.py`: explicit short windows to incremental results. Preserve complete rows and resume only identical completed windows; a changed window is new work. Record source/model hashes, backend, resolved compute type and parameters with results. Write atomically.
- Segment/word references and flat word references are different schemas. Declare the schema and validate bounds, order, unique ownership and explained gaps before conversion.
- Read/write TSV with an agreed quoting policy. Consumer parsing must match producer parsing; a tab-split count does not validate a CSV reader that joins quoted fields across physical lines.
- Caption locators identify source text, not word boundaries. Unmapped speech stays in a complete row ledger until recovered or explicitly resolved. A short substring match is a search lead, not evidence that a response duplicates another cue.
- Use corrected Japanese only through a recorded source review. One draft row mapping to one cue is not itself a review marker. Compare alignment failure rates by text provenance.

## Speaker models and decisions

`asr_speakers_onnx.py` produces word/cue evidence; `vote_speakers.py` combines model scores; `review_packets.py` prepares review data; `maps_to_cues.py` assembles final cues. Read their current help text before running them, and `validation-limits.md` for what is known to be weak.

Use distinct compatible cached models, such as CAM++, ERes2NetV2 and TitaNet-large, when the episode calls for a three-model ensemble. Load one large local model at a time and reuse embeddings. Cache identity includes the audio, model, preprocessing and span, not just start/end or model basename. A split cue invalidates its old span's evidence.

Anchor and cue normalization must agree. In the centred path, compare `unit(cue - centre)` against `unit(mean(anchors) - centre)`. Keep trusted enrollment independent of predicted labels. Adding predicted lines to the enrollment amplified the model's existing bias towards one voice.

Retain every candidate's score, each model's first choice/margin, the ensemble rule and diagnostic flags. Raw cosine margins from different models are not calibrated probabilities. Equal rank aggregation is a documented baseline; arbitrary reliability multipliers are not measured weighting.

Record the episode's attribution policy before interpreting confidence flags:

- Validated classification: use the established classifier and representative held-out source labels. Preserve actual failures and resolve concrete conflicts.
- Agreed closest match: assign the closest ensemble candidate, retain uncertainty diagnostics, and apply arrival constraints. Low margin, short duration, a 2–1 vote or a tied rank sum alone does not invent a new listening-only gate. Describe the output as model attribution, not verified identity.

Context can expose an inconsistency, but politeness, mention of a person's name, a plausible question/answer role or presumed turn continuation do not establish that person's voice. An override needs explicit identity evidence, such as an unambiguous self-identification within that cue or a direct correction by somebody who knows (`user_confirmed`). Record the exact source evidence, validate its boundaries, and clear stale `voices` metadata when assigning a single speaker. Two likely candidates are alternatives, not proven unison.

Check actual conversation as well as clean introductions. A handful of correctly named formal sign-offs did not measure host-to-host confusion, overlap, laughter or short backchannels. Report those evaluation limits. Never describe model agreement or transcript inspection as listening.

## Portrait/telop compositor

Read [`portrait-compositor.md`](portrait-compositor.md) for the bundled `compose.py`, `lifecycle.py`
and `portrait_signs.py` implementations, their configuration contracts and known limitations.

The episode declares its actual composer and renderer. A portrait preview is not integrated if the final renderer omits portraits. Keep source geometry, translated telop geometry, portrait zones and dialogue zones explicit.

Use supplied photos as assets when selected; do not reinterpret them as ordering hints. Record the image-to-person mapping and per-episode order. An available face detector can locate crops; the detector does not establish identity.

Store guest visibility as source-derived data. Hide both the added portrait and added name before that onset while preserving the other slots. Compare before/after states.

A region-based full-frame-count scan detects changes only in its chosen regions. Record those regions and producer hash with state output. A changed scan geometry invalidates the old state inventory. Keyframe inspection of a separate art area is not every-frame coverage.

Each render gets immutable ASS, layer files and input hashes. Preview generation must not delete a live render's PNG layers or overwrite the ASS it is reading. Compositor checks include translated telop boxes, horizontal bounds and actual concurrent text, not source obstacles alone.

## Karaoke timing and singer data

Producer scripts and their schemas: `karaoke-tools.md`. Portrait state scan and verification scripts: `portrait-tools.md`.

Inventory every sung occurrence across translation and lyric tables, including jingles, birthday responses and ad-libs. Count full-song excerpts separately from these extra rows. Reconcile each occurrence once; a phrase appearing in supplied lyrics and a dialogue draft is not two occurrences.

Preserve the supplied lyric text and singer labels. Group songs may include singers outside the show's cast. Map member colours from the selected authoritative data; group membership, portrait activation and lyric colours are separate fields.

Retain candidate provenance per line: exact ASR match, forced alignment, singing-aligner result or a reviewed repair. One model's ASR and forced alignment are not independent confirmation. Agreement and weak-word thresholds are triage diagnostics rather than measured timing error.

A singing aligner (SOFA) on a separated vocal stem (Hybrid Demucs) improved one 14-second pilot but was not run over all final lines. The final cues combined that pilot, ASR and earlier forced alignments. Keep such differences visible. A prepared script or syntax check is not an executed full-song method.

Track three quantities separately: cue onset, sung end and display end. `source_kf` is relative to the cue onset. Held notes need highlight duration through the hold. Clear long instrumentals according to the selected style; do not stretch a highlight over silence or use a blanket hold-until-next rule. Distinct overlapping/echo lyric lines need separate positions rather than truncating one before its sung end.

Dialogue alignment/linger rules must leave released karaoke timing intact. Verify source text equals highlight text, nonnegative durations, no literal karaoke tags, complete occurrence coverage and the latest rendered lifetime. Shorten English when necessary without moving sung boundaries. Keep remaining weak timing visible in the release report.

## Compute and delivery

Local processing is the default. Use a hosted GPU only when it was asked for; record its scope and cost. Use the existing authenticated route, transfer only required inputs, verify retrieved results, then stop the task-created runtime. Capture and redact CLI errors before displaying proxy URLs or tokens. A terminated runtime is not evidence that other credentials were never exposed.

For an accelerator switch, preserve completed results and release the old model before loading another local copy. Check actual supported operations, not an advertisement alone: a short probe on Apple's MPS backend worked, while the decoder failed later in generation.

Keep composition and encoding bottlenecks distinct. An available NVENC encoder on a hosted GPU did not make the raw-pipe/mpv route fast; the full run initially progressed at about 0.01×. The successful local route used VideoToolbox. Record the actual encoder, raster/scale order, bitrate, duration, size and elapsed time instead of carrying the planned NVENC profile into the delivery report.

Choose the requested output profile once and verify it with the final file. Static radio art may compress poorly under a fixed hardware bitrate relative to its source; lightweight delivery needs measured file size and readable final text. Changing the backend does not silently change the requested resolution or accepted typography.

Before delivery, reconcile the completeness report, input freshness, actual speaker policy, karaoke issues and timing/layout gates using the selected renderer. A passing decode proves decodability, not translation, speaker accuracy, visible subtitles or sync. Inspect frames extracted from the delivered MP4 with external subtitles disabled. Report these evidence layers separately.

## Evidence and retirement

Keep an audit index per series whose coverage ledgers distinguish completed reads from omissions. Retain failed-method results, exact producing revisions and measured costs so they are not repeated as new experiments. Promote reusable code from an episode's `build/` into shared modules only after its interface and known defects are addressed. Retire duplicate cue assemblers and stale pass/fail manifests rather than leaving several incompatible production routes.

## Additional failure modes from production

- Treat configured song inputs as required files. Missing song data must fail assembly before final
  cues are rewritten; interpreting a disappeared file as an empty song list silently drops content.
- Reconcile source-linked speech rows as well as cue counts. A replacement render can fix speaker
  labels while still omitting untimed speech, jingles or ad-libs. Preserve those independent deficits.
- A one-pass separator may still change output-channel identity across internal segments. Confirm
  the actual decoder branch, segmentation and channel continuity on the source pilot; a model name
  or an input window length alone does not establish separation behavior. Two-source models cannot
  establish three-source recovery. Mixture alignment cannot prove independent overlapping voices.
- Keep failed separation or decoding controls frozen while repairing plumbing. Timestamp padding,
  token slicing and segment offsets can corrupt an otherwise completed decode. Validate emitted
  times against window bounds and source words before using them for mora or speaker boundaries.
- A source trim begins at the actual show opening, including visuals, music and introductions.
  First speech is a different boundary. Record the selected origin and shift every subtitle,
  graphic, portrait and audio timeline consistently.
- Preserve whole lexical units when changing speaker boundaries. A majority voice over a whole
  span cannot exclude a short overlapping response. Decode newly exposed gaps rather than merely
  relabeling adjacent cues. Unknown wording remains blank/unresolved until source-supported.
- A paused local model can retain its memory. Release owned model processes before loading a
  replacement; distinguish composition throughput, model inference and encoding bottlenecks.
