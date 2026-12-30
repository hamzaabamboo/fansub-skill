# Portrait composition and state-based telops

Use this branch only for an explicitly selected portrait layout. It is the implementation
behind `render_composed.py`, made for radio videos with four voices. It is not a universal layout or a
replacement for the normal subtitle renderer. A file that decodes cleanly can still have wrong speakers or missing lines.

## Files and entrypoints

- `scripts/compose.py`: `preview`, `ass`, and `pipe` modes. `pipe` emits YUV4MPEG video without audio.
- `scripts/lifecycle.py`: portrait speech lifetime, separate from the subtitle's reading hold.
- `scripts/portrait_signs.py`: reviewed stable-state catalogue to translated signs, TSV and ASS.
- `scripts/render_composed.py`: gate, composition, libass rasterization, encoding and source-audio mux.
- `examples/portrait-layout.example.json`: configuration skeleton with placeholder cast and assets.
- `scripts/portrait_tools/`: state scan, face centring, export/overlap verification and contact sheets; see `portrait-tools.md`.
- `scripts/karaoke/`: song-cue producers feeding `source_kf` cues; see `karaoke-tools.md`.

Set `episode.json` `composer` to the workspace-relative or absolute path to `scripts/compose.py`.
Set `FANSUB_WORKSPACE` consistently for the renderer. Copy the layout skeleton into the episode's
`build/layout/layout.json`, then replace its geometry, styles, asset references and cast mapping
with source-derived values. The compositor reads `font` and `portrait_image` relative to the episode.
It expects a 1920×1080 source and exactly four portrait slots; other formats require adaptation.

Keep these episode-owned inputs:

| Path | Contract |
|---|---|
| `build/src/source_v.mp4`, `source.m4a` | Video and original audio, with matching time origin |
| `cues.json` | Object with `cues`; fields below |
| `build/timing_report.json` | Cue IDs and reviewed speech/display times |
| `build/layout/layout.json` | Portraits, font, zones, cast and style configuration |
| `build/telops/telops_en.tsv` | Headerless rows: start, end, x, y, width, height, kind, speaker, JP, EN, fade-in ms, fade-out ms |
| `build/telops/states_map.json` | `episode` key used in `order`/`photos`, numeric `guest_first_visible`, and `states` mapping for the sign assembler |
| `build/telops/telops.ass` | Source-derived sign styles and events, consumed by the compositor |
| `build/cues_report.json` | Completeness report required by the full composed-render gate |

## Cue and portrait lifetime

`speaker` is one configured cast ID. `voices` overrides it with one ID or a list of distinct IDs.
Actual unison lists every independently established voice; ambiguous alternatives are separate
attribution candidates. Speech requires at least one cast ID. Song cues may use an empty list for
non-cast singers. Distinct simultaneous utterances remain separate cues and IDs.

`source` and `target` hold reviewed Japanese and English; `kind` is `speech` or `song`;
`role` is `main` or `overlap`; `start`/`end` use source seconds. Optional `source_kf` carries
Japanese karaoke tags relative to cue onset. Optional `colours` supplies singer colours in the
selected canonical order, independently of the radio cast.

The timing report overrides display bounds by cue ID. `lifecycle.lit_end` uses explicit
`portrait_end` when present; otherwise speech lighting ends at the earlier of `speech_end` and
display end. Song lighting follows the displayed song interval. A reading hold must not imply that
the portrait is still speaking. Verify the transition frames, not only the ASS text.

Before `guest_first_visible`, the guest portrait is absent and its slot stays empty. A cue assigning
that guest earlier is rejected. Determine the visibility boundary from source evidence; a face crop
or a detector score does not establish identity.

## Placement and raster path

Portrait crops are drawn at 4× size, masked to circles, given source-selected rings/name tags and
downsampled. Idle portraits are desaturated, dimmed and scaled. Precomputed layers encode the active
voice set, layout zone and guest visibility.

Dialogue placement considers every concurrent cue, source-text rectangle and configured reserved
rectangle. It tries configured text scales, candidate bottom edges and columns; a placement must
avoid all occupied rectangles. Failure stops assembly instead of dropping a cue. Font measurement
is a placement input; actual libass ink still requires rendered checking.

English wraps on words; Japanese wraps on phrases/punctuation and splits oversized phrases by
character. Multi-singer rim colours split the text width into equal clipped regions. Karaoke tags
are removed from the rear rim while remaining on the front layer.

The portrait timeline uses the probed rational frame rate and centisecond-quantized boundaries.
An ffconcat sequence drives the layer changes. Source and portrait layers are composed before the
renderer scales and rasterizes ASS. Confirm that order in actual output: native-scale typography
and output-scale typography produce different pixels.

The implementation regenerates portrait PNGs for preview/pipe modes. Run a single composition
operation at a time and freeze/copy its inputs before exporting; a concurrent preview could delete
layers in use. Layer names alone do not validate cache freshness after changing assets or geometry.

## Stable-state sign assembly

`portrait_signs.py` consumes `states.json` (`frames`, `fps`, `states` with `start`, `end`, `image`),
`states_map.json` (`states`: image to catalogue key or object with `key`), and `catalog.json`.
Catalogue `states` entries contain `telops` and optional `segment`, `kind_jp`, `outro`; top-level
`static` and `header` hold shared lettering. Each text item declares `jp`, `en`, `box`, `kind`,
and a `place` referring to `layout.telop` (`an`, `pos`, `style`, `max_width`). Static name entries
also declare `colour` (cast ID) and `lines`. The layout has `corner` geometry and ASS `styles`.

The assembler rejects unmapped stable images, merges adjacent identical states and derives fade
durations from their transitions. Guest labels obey the source-derived reveal. Long shape events
are split into ten-second chunks to avoid libass seek disappearance.

A state scan covers only its selected regions. It can miss animated lettering elsewhere, and
interpolated crossfade bounds are not frame-exact OCR evidence. Inventory the omitted regions and
inspect actual transition frames before accepting sign coverage. Adapt the assembler's fixed
segment-kind box if it does not fit the new source; that geometry is not configuration-driven yet.

## Acceptance limits

The composed renderer's timing/completeness checks do not replace the standard telop geometry,
contrast and coverage checks. Reconcile those applicable checks explicitly. Never report a
candidate with known omissions as a gate-passed release. Preview and final render must use the same
composer, frozen ASS and layers. Verify final streams, duration, audio, decoded subtitles, reveal
transitions, concurrent blocks and sung/display lifetime independently. Full decode proves playback,
not translation or speaker accuracy.
