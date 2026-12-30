# Sehasu: subtitles for live-footage variety graphics

Sehasu is the name of a style here: a Japanese variety programme that ships its own on-screen graphics, with coloured
speech captions, cast name plates, narration panels, a rules table, comment chips, cards, an opening wordmark and an
end card. Read this before you subtitle such a video. It records what two full-length productions in this style
(called A and B; both 1080p, a six-person cast plus staff voices) established about typography, source layers, motion,
covers, timing, colour, voice attribution and delivery, which code implements each method, and what each method does
**not** prove. Colours are measured values, not palettes to reuse: every episode measures its own (see `style.md`).

Numbers here were seen once and are no guarantee. "Verified" states what the code guarantees when it passes.

Contents: [method selection](#1-which-method-for-which-task), [episode policies](#2-the-two-productions-and-their-different-policies),
[source layers](#3-source-layers-inventory-first), [logos](#4-programme-logo-and-wordmark-handling),
[typography](#5-typography-ink-and-raster-geometry), [covers](#6-covers-geometry-opacity-and-per-frame-containment),
[motion](#7-motion-and-frame-boundaries), [timeline](#8-timeline-completeness-and-caption-suppression),
[caption colour](#9-colour-detection-captions-as-speaker-ground-truth), [voices](#10-voice-attribution),
[wording](#11-asr-translation-and-wording-review), [exports](#12-exports-and-player-behaviour),
[failure modes](#13-failure-mode-catalogue), [limits](#14-what-a-finished-check-does-not-cover),
[code coverage](#15-coverage-where-each-method-lives), [workflow](#16-reproducing-the-workflow-on-a-new-episode).

## 1. Which method for which task

| Task | Start with | Notes |
|---|---|---|
| Typeset the video's own captions, plates, panels over live footage | `scripts/telop_signs.py` (+ `telop_graphics.py`, `telop_ink.py`, `telop_layout.py`, `telop_optical.py`, `telop_measure.py`) | OCR route: OCR rows in `telops_en.tsv`, frame-exact spans from `telop_dense.py` |
| Frame-exact span, motion and colours of many graphics when OCR cannot read them per frame | `scripts/graphic_track.py` → `graphic_edges.py` → `graphic_motion.py` | tracking route: template tracking of each instance's own lettering, no per-frame OCR |
| Prove covers stay inside their panel on every frame | `scripts/graphic_contain.py`, `scripts/plate_check.py` | different mechanisms, see §6 |
| Prove English follows source motion | `scripts/gate_motion.py` (`verify_slide`), `gate.py` entry check | §7 |
| Gate the graphics inventory against the graphics ASS | `scripts/graphics_gate.py` | §8 |
| Turn tracked JSON into the graphics ASS (covers, captions, motion, fades) | `scripts/sehasu_graphics/export_tracks.py` → `typeset.py` | commands and schemas: `sehasu-pipelines.md` |
| Row sheets to cues, merged ASS, variants, candidate, burn | `scripts/sehasu_dialogue/build_ass.py`, `variants.py`, `candidate.py`, `encode.py` | `sehasu-pipelines.md` §2 |
| Row-ledger review sheets and speaker evidence | `scripts/review_rows.py`, `scripts/decision_ledger.py` | §10 |
| Prove the delivered file | `scripts/final_verify.py`, `scripts/candidate_checks.py`, `scripts/sweep.py` | §12 |
| Dropped speech, replayed audio | `scripts/asr_gaps.py`, `scripts/audio_repeat.py` | §9, §10 |

The OCR route (production A) and the template-tracking route (production B) are alternatives for the same job; pick by whether the
graphics are readable by OCR on every frame (use OCR) or are many short, animated, fading or partly occluded instances (track).

## 2. The two productions and their different policies

| | A | B |
|---|---|---|
| Graphics route | about 300 rows in `telops_en.tsv` → `telop_dense.py` → `telop_signs.py` | about 230 instances of 16 kinds in an inventory → template tracker → generated graphics ASS |
| Dialogue layout | top band (the only region free of captions and plates in all three frame layouts), English over Japanese, karaoke off | top-centre, English only, lowered by 11 `layout.zones` where a frame header occupies the top; bottom is reserved for source captions and plates |
| Caption vs dialogue | a talk caption that repeats a dialogue cue carries its English and the dialogue line yields (one English text per utterance) | the caption's English is a separate bottom layer; a dialogue cue yields (`layout.yield_to`) only when one graphic covers its full span and means the same thing |
| Speaker evidence | caption-colour ground truth → classifier (85% held out) | caption truth + three-model ensemble + evidence ledger; unresolved rows stay listed |

Both policies are valid; the lesson is to decide per episode, record it, and not carry a retired duplicate-suppression rule across
(a candidate once flagged captioned lines as duplicates of dialogue; that was withdrawn because the two layers carry different
information). Compare meanings before calling coexistence a duplicate; suppress a dialogue cue only when source evidence
establishes the same utterance and the covering graphic spans the whole cue (`graphics`/`cues` gates fail otherwise).

## 3. Source layers: inventory first

Inventory every on-screen Japanese before translating. Kinds seen in both episodes, with the look and motion that matter:

| Kind | Look | Motion | Handling |
|---|---|---|---|
| talk caption | heavy rounded gothic, fill in the speaker's colour, thick white border, thin dark outer edge; pale-grey and charcoal captions belong to two different speakers | pop-in scale | English sits above the measured lettering (`telop_signs.py` captions) or on a fixed baseline (`typeset.py`) |
| name plate: role line + name box | role in a serif on a pale card, name in white on a member-colour box; each is its own row with its own box | flips in over about 4-5 frames (x-scale shrinks, y squashes slightly) | boxed replacement, covers start on the first settled frame |
| title tab + main title | tab with a serif title; main title in white on a coloured bar | slides in from the side or rises | boxed replacement per section |
| narration panel: title, body, border, decoration | serif body in navy on a pink panel with a lotus frame and a crimson caption bar | slides from the right or rises | fit each region independently; border and decoration untouched |
| rules table, score sidebar | static graphic that comes and goes | cut | preserve the frame geometry; translate readable rules/table labels when in scope ; sign spans detect when it is up (`scripts/sign_spans.py`) |
| comment chip / tag | dotted navy frame, notched lotus corner | pop scale | cover follows the measured bubble (`covers.py` method, §6) |
| interstitial card | plain card over footage | glides sideways | boxed replacement with measured shift |
| teaser, arrow | red lettering with soft edge | slide with motion blur | caption with speed-scaled blur |
| victory graphic | gold gradient lettering with outline and glow | scale-up | gradient bands + outline/glow layers (`telop_graphics.gold`) |
| end bar, end card, copyright | bar wiped open, pink/white lettering | wipe or shift | clip-window reveal; copyright line at minimum size |

Keep, do not translate (record each as a deliberate drop in `telop.dropped` or the inventory `status` as
`dropped:<reason>`, with a note who approved it; "dropped by design" is not an approval):
- the programme logo/wordmark in the corner, the opening title animation and the end-card wordmark (original art stays);
- text printed on physical objects: tags, framed goods, whiteboard sketches, script sheets, shirts, packaging, instruction
  sheets and other props (a prop is not a programme-generated graphic or a rules table);
- constant graphics with no readable lettering to translate (score digits, bands).
An inset thumbnail of another video is a judgment call: read it at full resolution, typeset it as a card, and ask. An uncertain OCR reading is corrected by eye against the frame, never guessed (a list of such fixes
belongs in the episode notes).

Coverage gate semantics (`scripts/telop_coverage.py`, `gate.py`): every OCR reading is translated, reviewed non-text, or dropped;
logos are matched through `coverage_aliases` so a logo OCR mismatch is resolved in the matcher, not by deleting the row. A coverage
list that is empty only shows the OCR sampling found nothing more.

## 4. Programme logo and wordmark handling

- Never repaint or cover an original logo or wordmark. Keep the original; a separately approved short English gloss next to a
  Roman wordmark is an episode decision, not a default (`telop.leave_logos`, `telop.logo_captions`, `telop.caption_anchor`).
- Fit the gloss to the wordmark by ink, not by box: measure the wordmark's navy ink in the source and the English ink in the
  render, compare the **ink-to-ink gap at every occurrence** (`gate_colour.logo_word_dimensions` supplies
  the dimensions). A CPS pass says nothing about glyph size.
- Finding a logo's stable ink: decode a crop of the logo at about 11 times spread across the programme (chosen outside the opening
  animation), keep pixels that match a colour test in every frame (an all-frames AND), then locate the white rim as the 2×2 block
  present in all frames next to that ink; that gives a pixel-exact anchor for the English.
- A logo caption with an entry or exit animation is a motion track like any other graphic (§7).

## 5. Typography, ink and raster geometry

**Fonts.** Every glyph the English needs must exist in the episode's font. Check its cmap and rendered output explicitly:
`Styles.width` estimates missing glyphs and `Styles.ink` skips them, so neither proves glyph coverage. A
fallback glyph can render oversized. `max_width` is in `Styles.width` units, which can exceed rendered pixels (one
rounded font measured 1.395×), so a line that passes the width gate can still wrap earlier on screen. Check rendered bounds.

**Size from source lettering** (`telop_signs.source_size`): English cap height equals the source glyph height (minus outline
top and bottom) times the font's H-to-kana ink ratio, then shrunk so one line fits the caption width; below the minimum size the
check reports `unmeasured` or `width_limited` and `gate.py` fails. `telop.size_from` maps a caption to the sub-box whose lettering
sets the size (a card whose title line is too large to fit is sized from its smaller lines). One-line Japanese stays one line:
shrink or widen, never wrap. The tracking route squeezes English in narrow tabs with `\fscx`, with floors of 0.62 for panel
titles and 0.80 for tags. Look at such text on a rendered frame: a strong squeeze is hard to read.

**Boxed text** (plates, panels): fit both measured dimensions from glyph outlines (`fit_box`, binary search
on ink width ≤ box width − 2·margin, cap on ink height), centre by ink offset; `replace_full`, `clamp_box`, `panel_span` and
`glyph_box` derive the cover from the measured background, the glyph-free margin strips and the panel colour span, so heavy strokes
cannot shrink the cover. The tracking route uses `size = min(box_h / lines × 1.12, kind cap)` then horizontal squeeze to 94%
of the box width, and rigid kinds ignore scale changes during motion (slide only).

**Ink colours.** Sample each caption's fill, outline and shadow from its own lettering, never from a per-speaker table or from a
box that includes background (`telop_ink.py`, `track.colours`): fill = median of the eroded ink core; `rings` = median colour at
chessboard distance 1…14 from the ink gives outline width, edge colour and a darker rim. Decode with BT.709 limited range
(`scale=in_color_matrix=bt709:in_range=tv`) or the measured colours drift. Static skin or wood behind a caption reads as fill: a
background-subtraction fill pass and stable-pixel sampling both failed on about one caption in six, so they were removed. Production B
**normalised each speaker's caption fills to the speaker median** when a sample strayed more than 25 per channel
(`speaker_ink`, recorded as `sampled_fill`): this suppresses sampling noise but departs from per-caption measurement, so state which
policy an episode used. Report low source contrast; do not repaint lettering.

**Caption stack** (`typeset.py`): drop-shadow layer (black, offset `max(3, 0.07·size)`), white stroke layer (2× stroke),
fill layer with dark edge, stroke `max(2.5, 0.06·size)`; two stacked captions raise the lower baseline by 0.95 size; a caption is
clamped inside 20…1900 px and squeezed to 1860 px. Teaser/arrow: shadow + fill; end card: pink/white/pink.
Gold gradient lettering: N horizontal clip bands each with its measured fill, plus an outline layer and a glow layer
(`bord = outline + glow`, blur = glow), outline and glow scaled by rendered-height/source-height, blur from the scale ratio.

**Raster geometry** (`telop_raster.py`, `telop_layout.py`, `telop_optical.py`, `gate_layout.py`): render the sign through libass
once, take the ink bounds of the actual raster, and fit that to a measured target (centre within 1 px; inside the target box for
box fits; a fixed gap above the source lettering for beside fits). `place_optical` slides a caption by the minimum clearance of the
source's top contour (a 1-D contour per column, 255 = none) so curved or stepped lettering keeps a uniform optical gap rather than a
bounding-box gap; the gate recomputes the clearance from the raster and fails on any difference. Collisions are tested pairwise
between rendered ink boxes for all signs live at the same time.

## 6. Covers: geometry, opacity and per-frame containment

A cover is an opaque `\p1` rectangle (or notched path) in the panel's own modal colour (12-level quantised mode, then the median of
that bin) placed under the English. Rules that held in both episodes:

- Measure the rest geometry on gridded full-resolution crops (a 25-px coordinate grid sheet, `grid` helper pattern) or from the
  graphic's own colours; never from font metrics. Production B stored fixed rectangles per instance plus: a speech-bubble tag cover derived
  from its two dotted navy bands (rows where a ≥150 px navy run exists, ≥5 rows thick, two bands 60-170 px apart whose ends agree
  within 40 px; the cover is the gap between them, trimmed 14 px / 12 px at the dark ends) and a notch outline at the lotus corner
  (pink-pixel percentile of the corner patch). Bubbles are measured per instance, not shared.
- A cover shows only on frames where the graphic sits at the measured geometry, or it tracks the graphic (per-frame events with
  `\pos`/`\fscx`/`\fscy` or `\clip`). Plates slid in over ~4 frames, so covers start on the first settled frame (`replace_settle`,
  `M.settled`). Long-lived `\p1` events are chunked (`max_shape_event`, 10 s works) because libass drops a long shape after a seek.
- Fades: the source fade alpha per frame (graphic_edges `alpha`) scales the cover's opacity. The rule is `opacity = min(1, alpha / 0.3)`:
  fully opaque once the source is at 30% or more, linear below. Faded frames are **not judged** by `graphic_contain.py`. On a tail
  frame with alpha under 0.3 the Japanese can still be faintly visible beside the English.
- Per-frame containment (`scripts/graphic_contain.py`): sample the cover outline 2 px inside, each side separately, every live
  frame, inside any `\clip`. A sample is ground (within 30 of the cover colour), source lettering (within 75 of a kind ink colour)
  or foreign. A side fails above 12% foreign (the cover ran onto something that is not panel) or above 45% lettering (a border
  or frame line is under the cover). In production B about 95% of the judged
  cover frames passed, and 35 of 81 covers were flagged at least once.
- `scripts/plate_check.py` is the other mechanism: render the span and the source through one mpv encode so both share a frame grid,
  then per frame check cover edge overrun, unchanged 4-px ring and English-to-cover fill. Use it for plates; use `graphic_contain`
  for generated graphics ASS (it needs no render).
- Known failure modes: edges misfit on plate flip entrances (5 frames); covers on translucent bars (an opaque cover on a bar that is
  wiping open); a cover that hides part of an animated object crossing the title; right-side flags on a long run whose cause was not
  confirmed (looked clean on sampled renders); an unfaded cover under a faded source. None of these were silenced; all stayed in
  the issue list.

## 7. Motion and frame boundaries

**Frame grid.** Frame `n` is shown at `n / fps` (CFR only; normalize variable-rate footage to CFR first; remuxing alone does not do that). ASS times have centisecond
resolution, so a boundary is written a fraction of a frame early so rounding cannot land on the neighbour: the OCR route uses
`(frame − 0.25) / fps`, the tracking route `(frame − 0.5) / fps`, both rounded to centiseconds, safe because the offset exceeds the rounding error.
A span of frames `[a, b]` becomes `[stamp(a), stamp(b+1)]`. Seek a source frame to `(n − 0.5) / fps`: both ffmpeg and mpv return the
first frame whose pts is at or after the seek time.

**Tracker** (`scripts/graphic_track.py`). Per instance:
1. Reference frame = middle of the known window. Template = pixels near the kind's ink colours that stay put (±28 per channel)
   across two anchor frames, restricted to the region of interest, minus anything that also matches an outside frame (background),
   minus components under 12 px; for captions only ink enclosed by a white (or near-black) outline, restricted to the main text
   band (`main_band`, gaps 18 px / 110 px). Ring = 3-px halo minus the 1-px halo.
2. Hold = frames where ≥ 0.80 of both the ink and ring samples match in place (tolerance 42). The hold edges extend only through
   gaps of at most three frames.
3. Outside the hold, search the kind's transform for up to 45 frames each way: translate ±48 px; `scale` 0.40-1.80 (centre-based);
   `flip` x-scale 0.08-1.20 with y-scale 0.9-1.05; `slide` any dx over the frame width plus dy ±300; seeded with the previous
   frame's result, refined at 2 px/0.02 then 1 px/0.008. A frame counts when the match ≥ 0.55 (or luminance correlation ≥ 0.75 and
   still-score ≥ 0.3); two consecutive misses end the walk.
4. Output first/last frame, hold edges, `motion {frame: [match, dx, dy, sx, sy, correlation]}`, ink/ring colour profile,
   and the template coordinates for later steps.
`--chain short:long` handles progressive captions: the long caption starts on the first frame, walking back, where the lettering it
**added** matches (≥ 0.7); the short one ends the frame before. Pixel similarity alone lets neighbouring captions and static
backgrounds extend each other (which is why the OCR route reads the lettering on every frame instead).

`graphic_edges.py` adds the fade alpha ramp (regression of frame luminance on the reference; accept ≥ 3 frames, first two ≥ 0.6, some
frame ≤ 0.5), partial progressive lettering (head or tail 22% matches before the onset) and bar wipe windows. `graphic_motion.py`
refines entrances the generic search cannot: `shift` (template translation grids), `panel_edge` (panel body sliding in, edge run
test), `profile` (soft lettering by column-profile correlation). Two measurements that were episode-hardcoded and are described
only: a card whose two coloured boxes scale in (per frame, the horizontal extent of the two box colours inside the card rows; `sx` =
extent / rest extent; `dx` recentres the card on its measured centre) and a vertical rise (patch matched at increasing dy).

**Mapping motion to ASS** (`telop_graphics.slide_track`, `typeset_graphic`; `sehasu_graphics/typeset.py`):
- Group consecutive frames with identical `(dx, dy, sx, sy)` into one event; each gets `\pos` from the box centre transformed by the
  state, `\fscx = sx · squeeze`, `\fscy = sy`; rigid panels keep scale 1.
- `\blur = min(14, round(speed / 14))` for teasers with horizontal speed; fading frames get `\alpha&H<255·(1−alpha)>&` per frame;
  wipes get `\clip(x0,0,x1,1080)` from the reveal window.
- Verify the English moves like the source: `gate_motion.verify_slide` compares the English column profile (rendered minus source)
  to the settled profile shifted by the expected dx (search ±8, must agree within 3 px and score ≥ 0.70, blur-aware); gate `entry`
  is the same idea for slide-ins at ±2 px. Per-frame source-above-render sheets (`graphics render_check` pattern) show entry, hold
  and exit for each instance.

**Motion screening is triage.** One boundary screen decoded 480×270 area-scaled frames, built a similarity map per sign
(`1 − max channel difference / 65` against the sign's fill), compared the mid-span reference with the frames from 16 before to 12 after
the start and from 12 before to 16 after the end, and tested translations up to ±8 / ±5 px at 480×270 (±32 / ±20 px at 1080p, stride 2).
A frame is a motion candidate at correlation > 0.53 with a gain > 0.09 over the unshifted match and a full-scale displacement ≥ 8 px; two
or more candidates flag a sign. This is a window around the boundaries, **not** every frame of every sign. A claim that the motion matches needs a check of
every frame of that graphic (`gate_motion.py`), not this screen.

## 8. Timeline, completeness and caption suppression

- **Spans from the lettering itself.** Each caption's start and end come from its own pixels, frame by frame (OCR route: RapidOCR on the
  caption box every frame, resolving disagreements between every-Nth reads down to the exact frame; a frame belongs to the caption
  that reads best there, so similar neighbours cannot swallow each other; tracking route: template tracking). Not from the 1 fps scan, not a
  guessed midpoint. Compare consecutive frames at every handover; check overlaps in time and position over the whole duration.
- **Boundary protocol:** for each instance render sheets at start−1, start, middle, end, end+1. Re-check every flagged one on a
  strip of consecutive frames. In production B the first pass flagged one instance in five, so do not skip it.
- **Completeness is not proven by the tracker.** Production B cross-checked with the 0.5-s OCR (per-instance detected boxes become region
  hints and expose OCR samples that fall outside a span) and a 480p per-frame colour-signature scan (white outline touching black in
  the caption band; pink panel; navy tag band; red arrow): any run of ≥ 4 frames above 0.8 × the 3rd percentile of that kind's own hold
  values and not covered by a tracked span is listed. It cannot see text sharing frames with a tracked instance, and off-band text
  under 4 frames escapes it. It found no new Japanese; that is evidence of sampling, not of completeness.
- **Dialogue vs graphics:** `yields` pattern: match each talk caption's Japanese against ASR words within ±2 s (similarity: ≥ 0.75
  yield, ≥ 0.45 review, else unmatched; glossary and kana normalisation applied). Collisions between graphics and dialogue
  are a separate check.
- **Dialogue timing** (row-sheet pipeline, constants in `sehasu_dialogue/cues.py`): cue on = first word; off =
  `max(end + 0.6, start + 1.2, min(start + chars/20 + 0.02, end + 1.5))`, bounded by the next same-mode cue; main lines hold to the
  next through gaps ≤ 1.2 s, ≤ 3 s when a reply occurs and the same voices continue; floor 0.8 s on screen; ≤ 84 chars, ≤ 2 lines,
  ≤ 20 cps on final timing; a reply must not share a voice with the line it interrupts, and must not sit over the main line.
  A strict onset (`strict_dialogue_onset`) makes the previous cue yield even when it falls under the minimum. Loudness and file
  timestamps are not speech onset. To test a start, render with and without subtitles and find the first frame whose
  difference exceeds 200 pixels: it has to be frame `ceil(start·fps)`, and the one before has to be clean.
- **Repeats:** the same wording on two physical captions that overlap only while both are visible (same words, two colours)
  are tracked per instance by colour, position and frame range; check the frame immediately before and after each cut in
  the delivered export (per frame, the intersection-over-union of the rendered mask with the reference mask
  must be > 0.65 exactly inside the expected frames).
- **Run gates before the full encode:** preview affected regions first; reuse valid measurements.

## 9. Colour detection: captions as speaker ground truth

The video colours each caption in the speaker's nameplate colour, which makes captions free, independent speaker labels.
- `telop_colours.py`: every 0.5 s count pixels of each speaker's `telop_rgb` that sit next to a white border inside
  `telop_band`; grey speakers are matched more tightly and reported weak.
- Another route, described only: OCR the caption band every 0.5 s but skip frames with fewer than 80
  fill-coloured pixels beside a white outline (the cheap gate before OCR); for each OCR row classify by counting pixels of each
  speaker's measured fill that are 1-2 px beside a white outline and eroded once; two speakers share near-neutral colours (a pale
  grey fill and a charcoal fill), so a tinted speaker wins only when its share exceeds 1.2% of the box area, otherwise the neutral
  speakers compete. Merge consecutive reads into runs (text similarity ≥ 0.5, vertical position within 20 px, gap ≤ 1 s, majority of
  weighted votes), keep runs whose box height is at least 55 px (speech, not small labels), and match each run to the ASR word run it
  repeats (normalised similarity ≥ 0.55; words within `start − 1.6 … end + 0.8`). An eye-checked override file corrects single runs or
  drops a run that is not speech.
- Always inspect the colour crops: a caption box over a similarly coloured background, a neutral-grey speaker and a staff colour are
  the usual errors. Sample fills inside the lettering only (§5).

## 10. Voice attribution

What the two productions measured, on lines whose speaker a coloured caption confirmed (nobody listened to every line):
- A: nearest centroid on one model 75%, two models 77%, both concatenated 81%, class-balanced logistic regression 85% held out.
  Self-training on confident guesses did not help.
- B, leave-one-out inside the same episode: about 73% with anchors from another episode, 82% with anchors from this one, 85% with
  the classifier. Utterances of a second or longer reached 94%, shorter ones 57%. A third model family was much worse and was
  marked unreliable. Accuracy differs a lot between speakers, so report it per speaker, and do not call a test inside the
  training episode a held-out result.

Method that carries over:
1. **Evidence levels** (`scripts/decision_ledger.py`): C caption colour (or a correlated repeat of a captioned line), S voice and
   context agree strongly, M one clear source with consistent context, W weak or conflicting. A C row must have caption words of its
   speaker inside its span or cite a caption; the gate fails otherwise. `check` passes only C/S/M with a decision for every kept row
   and equal speaker codes in the sheets. W rows go to a listening pass; never present a classifier output as confirmed.
2. **Self-identification** needs the actual utterance (referring to someone is not identifying oneself); nameplates establish who
   is on screen, not who is speaking.
3. **Structure tools:** `scripts/audio_repeat.py` finds a replayed clip (cold-open recaps repeat earlier audio; evidence from one copy
   transfers to the other); a staff voice is tested against the control distribution of that speaker's own caption-confirmed turns by
   length bucket (does a turn sit inside the speaker's usual cosine range?). Cached embeddings are keyed by episode, span and model.
4. **Policy first.** Production B used two explicit policies: *neutral* (unresolved rows drawn in a distinct grey,
   contrast against the cast edge ≥ 3.0 and distinct from both unison and every cast fill) and *top pick* (the ensemble's best
   candidate colour). Only rows where every voting model agreed with margin ≥ 0.15 were merged into the sheets; splits were not
   adopted. A top-pick label is a guess and is labelled so. A candidate exception never promotes weak
   speakers or flagged covers to a release pass.
5. **Not evidence:** on-camera mouth movement, a gesturing person, turn-taking plausibility, politeness, and two models agreeing when
   they share inputs. Lip and face interpretation is
   not attribution.
6. **Dedicated bundled tools:** `vote_speakers.py`, `ensemble_speakers.py`, `cached_speaker_bench.py`, `overlap_voices.py`,
   `speaker_stats.py`, `speaker_classify.py` (methods and limits in `production-methods.md`).

## 11. ASR, translation and wording review

- Chunked transcription (300 s chunks with 3 s context, a segment kept by its midpoint, `vad_filter=False` can invent text over
  music) puts duplicate or dropped speech at seams: listen at each seam; `scripts/asr_gaps.py` lists seams and VAD speech spans
  with no ASR words (≥ 0.8 s).
- Doubtful rows (translator notes matching "unclear, tentative, garbled, missed, low confidence …") plus manually chosen priority
  windows are re-decoded with a second checkpoint in merged windows (≤ 28 s, padded to ≥ 8 s). **Agreement between checkpoints is
  not verification; nothing in that pass was listened to.** Burned captions support a reading but are edited and timed to the
  graphics; homophone or panel-derived spellings are orthography, not hearing.
- Decisions live in a table (`id status start end reviewed_jp evidence`) with statuses such as superseded, dropped hallucination,
  kept; a coverage figure ("translator notes decided N/M", VAD spans not rechecked) is printed. An unsupported English line is
  removed from display while its ASR, time and unresolved speaker data stay; that is not a claim the audio is silent.
- Wording doubts are carried as an issue list with the competing readings, never smoothed into confident English.
  Uncertain proper names, counted objects and jokes are the usual cases; auto-captions corroborate a reading, they do not replace
  ASR or listening.
- English constraints enforced by gates: printable ASCII plus accented Latin, curly quotes, `…♪♡♥☆★`; no dashes or brackets or ASS
  markup; ≤ 84 chars; ≤ 20 cps on final timing; ≤ 2 lines; ≥ 0.8 s on screen. Write natural English per Japanese row, no filler.

## 12. Exports and player behaviour

- A default ASS track in a container can stay hidden in a player; when the review file must show captions regardless of settings,
  **burn in**, then judge frames decoded from the delivered file with subtitle rendering disabled (`--sid=no` in mpv; same-stem
  `.ass`/`.srt` next to an MP4 are auto-loaded by players and double the picture otherwise).
- Route used: mpv/libass burn (2 decoder threads) → matroska pipe → ffmpeg `-c copy` mux of the **original** AAC with `-shortest`;
  libx264 crf 18, preset veryfast, threads 4. Time a 60 s sample first. An available hardware encoder is not a
  measurement of the actual route.
- Ordering: freeze ASS → graphics gate → dialogue gate → gates → sample encode → full encode into a **candidate** file → full decode
  → verifier → rename only on success (`render.sh` pattern, `render.py` refuses on gate failure). Existing outputs are replaced
  only with an explicit flag and only if the on-disk ASS still matches the recorded hash; a build refuses when the output ASS was
  changed outside the build (move edits into the review sheets or graphics source).
- Candidate record (`scripts/candidate_checks.py`): `candidate: true, release_accepted: false`, hashes of the exact ASS, source and
  audio, frame count equal to the source, audio packet hash parity, A/V end difference, full-decode exit, ten extracted frames marked
  not inspected until someone looks. Known issues ship beside the artifact (unresolved speakers, flagged covers, wording doubts).
- `scripts/final_verify.py` differences the delivered video against the source over the dialogue block area on every frame: each
  line of each cue shows cast-fill ink at ≥ 202 px of ≥ 759 changed (at 1080p) on every interior frame, nothing changes outside cues
  and graphics events. It proves that coloured text of the right size is where the ASS puts it; it does not prove words, speaker,
  translation, sync, graphics fit or collisions between graphics and dialogue, and a dark fill over a dark background can fail
  though it rendered.
- Corrections to a layer: identify source lettering, English front layer, English offset rear layer, dialogue and telop separately,
  match the exact time and crop in source and render, and remove **only** the rejected event. A doubled outline, for example, was an offset
  rear layer: removing exactly those events left every other event bit-identical. A covering rectangle was the wrong fix. Render the single corrected frame with the delivery renderer and look before any full encode.
- A reduced-resolution variant re-rendered from the same ASS has its own artifact record; the other resolutions go stale and must be
  listed as stale. Invalidate old screenshots and counts after every replacement.

## 13. Failure mode catalogue

| Symptom | Cause | Remedy |
|---|---|---|
| Neighbouring captions extend each other's span | pixel similarity on static backgrounds | read the lettering per frame; chain progressive captions |
| OCR dies after hundreds of calls, or the system recogniser throws | a platform recogniser limit | RapidOCR for dense reads and the 1-s scan |
| Cover spills past the frame during a plate slide | covers placed at the settled geometry | start covers on the first settled frame; per-frame containment |
| English drifts from source motion | generic transition used | measure per-frame offsets; verify with column-profile gates |
| Source Japanese faintly visible with English | cover opacity above source alpha near fades | scale cover alpha with the source ramp; count as residual |
| Long shape vanishes after a seek | libass drops long-lived `\p1` shape | chunk into ≤ 10 s events |
| English visibly smaller than the lettering | size from a box or from font metrics | size from measured glyph height and H-to-kana ratio |
| Sizes needing many previews | guessing and iterating | measure the container, render once, measure ink, scale uniformly |
| Wrong colour fill | box includes background, per-speaker table, wrong matrix | sample lettering interiors; BT.709 limited range decode |
| Same caption wording flagged as a duplicate | layers carry different information | compare meaning; yield only for one covering graphic of the same meaning |
| Hidden subtitles in review file | default ASS track not shown | burn in and verify decoded frames with rendering off |
| A "verified" count that only samples | sampled boundaries, previews, 0.5-s OCR | report checked/total with the sampling scheme; state what is not covered |

## 14. What a finished check does not cover

Say next to every result what was not checked. In both productions these stayed open after all gates were green:

- listening to the whole episode, and the translation of the whole episode;
- every frame of every caption's motion, as opposed to the boundaries and the slides that were tested;
- completeness of the on-screen text, because the scans sample;
- Japanese that is still faintly visible in the last frames of a fade;
- objects that pass in front of a title, and motion blur that the English does not have;
- text squeezed into narrow tabs;
- rows without a confirmed speaker, and wording doubts.

A full decode settles that the file plays, and frame counts settle its structure. Neither says anything about the content.
Keep derived frames and evidence folders out of version control: they reach hundreds of megabytes.

## 15. Coverage: where each method lives

| Method | Implementation |
|---|---|
| Boxed replacement, fit, covers, settle | `telop_signs.py` `place_boxed`, `telop_measure.py` |
| Source-matched caption size, one line, anchors | `telop_signs.py` `source_size`, `caption_anchor`, `size_from` |
| Optical gap, raster fit, collisions | `telop_optical.py`, `telop_layout.py`, `telop_raster.py`, `gate_layout.py` |
| Gold gradient, panel sections, entry and slide tracks | `telop_graphics.py`, `telop_ink.py` |
| Colour equality of source and render | `gate_colour.py` (ΔE2000 ≤ 6) |
| Slide verification | `gate_motion.py`, `gate.py` entry |
| Repeat suppression | `caption_repeat.py` |
| Frame-exact spans of reappearing graphics | `sign_spans.py` |
| Template tracking, fades, partials, wipes, entrances | `graphic_track.py`, `graphic_edges.py`, `graphic_motion.py`, `sehasu_graphics/entrances.py` (card, rise) |
| Tracked JSON export, covers, caption/boxed typesetting, inventory status | `sehasu_graphics/export_tracks.py`, `covers.py`, `typeset.py` |
| Dialogue yield candidates; source-above-render sheets | `sehasu_graphics/yields.py`, `render_check.py` |
| Sheets to cues to merged ASS, merge and yield gates | `sehasu_dialogue/cues.py`, `sheets.py`, `merge.py`, `build_ass.py` |
| Neutral / top-pick variants, hash-tied candidate, burn | `sehasu_dialogue/variants.py`, `candidate.py`, `encode.py` |
| Per-frame cover containment | `graphic_contain.py` |
| Graphics inventory gate | `graphics_gate.py` |
| Row ledger and evidence ledger | `review_rows.py`, `decision_ledger.py` |
| Delivered-file proof and candidate record | `final_verify.py`, `candidate_checks.py`, `sweep.py` |
| Dropped speech and replayed audio | `asr_gaps.py`, `audio_repeat.py` |
| Speaker models, votes, benchmarks | `vote_speakers.py`, `ensemble_speakers.py`, `cached_speaker_bench.py`, `speaker_classify.py` |

Parameterised in `graphics.config.json` (values measured per episode, never bundled): fixed cover rectangles, bubble band and corner colours,
per-id motion specs, ink and edge colours, caption stacks (`sehasu-pipelines.md` §1). Described only, not
bundled: the caption-band OCR/colour pipeline of §9, the 480p signature scan and OCR cross-check, listening sheets, embedding
models, fonts and media.

## 16. Reproducing the workflow on a new episode

1. Read `SKILL.md`, `quality-rules.md`, `style.md`; choose the OCR route or the tracking route (§1) and write down the
   caption-versus-dialogue policy (§2).
2. Probe the source (CFR, size, matrix); write `episode.json`; inventory every graphic (§3) and the colours of each cast caption.
3. ASR first (`run_whisper.py`), then `asr_gaps.py`; segment, voice-score, review in the row sheets (`review_rows.py` passes).
4. Typeset graphics: tracker → edges → motion → `export_tracks.py` → `typeset.py` → `graphics_gate.py` → `graphic_contain.py`/`plate_check.py` → motion gates
   (exact commands and file schemas: `sehasu-pipelines.md`).
5. Speaker evidence ledger and policy; `decision_ledger.py check`.
6. Dialogue/graphics gates, one-frame delivery-renderer previews, then candidate render, `final_verify.py`, `candidate_checks.py`;
   open every sheet and record inspection; keep the issue list next to the artifact.
