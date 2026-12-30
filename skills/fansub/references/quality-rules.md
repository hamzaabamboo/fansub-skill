# Quality rules

What a finished fansub has to satisfy. "Check" names the script or step that enforces a rule. A rule without a script
is yours to check by eye or by ear.

## Text

| Rule | Check |
|---|---|
| Text and timing come from the speech model first. Platform captions and older transcripts only correct what it misheard. | SKILL §2 |
| Read every line of the data yourself. A script that ran is not a review. | SKILL §4 |
| Sentences are not cut mid-thought or mid-word. Interjections are neither jammed into a sentence nor delayed. | `segment_asr.py`, SKILL §4 |
| One English line per Japanese line, in sync. English keeps every meaning and joke and is not word for word. | `curated_to_cues.py` |
| English and Japanese of a line share the speaker's colour. | `build.py` |
| Every spoken line is either shown or listed as omitted with a reason. | `review_rows.py`, `maps_to_cues.py` report |
| Translator's notes carry only facts from outside the video. Never restate the line. | SKILL §5 |
| Wording that somebody supplied is used word for word. | SKILL, Short promos |
| Unknown words stay blank or are marked open. Agreement between models is not proof. | SKILL §4 |

## Speakers

| Rule | Check |
|---|---|
| Speakers come from voice models and from what the video itself confirms, such as coloured captions or a self-introduction. Never from faces, lip movement, politeness or a guess. | `vote_speakers.py`, `speaker_stats.py` |
| Report the measured accuracy, short and overlapping lines separately, and which labels are model guesses. | `speaker_bench.py`, `speaker_classify.py` |
| The cast list and the readings of names come from the video and checked sources. No invented speakers. | SKILL §3 |
| The unison colour is only for lines spoken together. A line shared between two people is split. | SKILL §4 |
| A short reply never has the same speaker as the line it interrupts. | `build.py` |
| An unknown speaker gets a neutral style that differs from every cast colour and from unison. | `sehasu_dialogue/variants.py` |

## Timing

| Rule | Check |
|---|---|
| A line starts with the speech and ends when the speech ends, plus a short linger. Never early, never stuck on screen. | `build.py` |
| Lines appear where they are spoken and never latch onto a neighbour's words. | `curated_to_cues.py`, drift gate in `build.py` |
| The main line stays up while somebody else replies. Nothing jumps when a reply appears, because every line has a fixed position. | `build.py` |
| Short replies stay long enough to read. English stays at or under 20 characters per second, captions included. | `gate.py` cps |
| Dialogue has no fades. Nothing is shown over the black end of a video. | `build.py`, `end_of_video` |
| Karaoke follows the sung words and leaves when the singing ends. | `karaoke/`, [`karaoke-tools.md`](karaoke-tools.md) |

## Everything on screen

| Rule | Check |
|---|---|
| List all on-screen Japanese before translating: captions, name plates, role lines, cards, rules tables, comments, narration bars, titles. The episode is not done while the list has open items. | `telop_coverage.py` |
| Logos stay as they are. Text printed on objects stays too, unless it matters for the scene. | `telop.dropped` with a reason |
| A caption's start and end come from its own lettering, frame by frame. Never from the 1-second scan or a guessed midpoint. | `telop_dense.py`, `sign_spans.py`, `graphic_track.py` |
| Each occurrence of a repeated caption is tracked on its own by colour, position and frames. | `telop_dense.py` |
| A one-line caption stays one line. Boxed text fills its box evenly with a small margin, is never stretched, and leaves border and artwork untouched. | `telop_signs.py`, `plate_check.py` |
| Fill, outline and shadow colours are measured inside the lettering, never taken from a table or a box that includes background. | `telop_ink.py`, `gate_colour.py` |
| The gap between a caption and its translation is the same everywhere, measured between the visible outlines. | `gate_layout.py` |
| The translation moves, zooms and fades with the original. A cover shows only on frames where it fits the graphic. | `gate_motion.py`, `graphic_contain.py`, `telop_motion.py` |
| One English text per utterance. When a caption shows the spoken line, the dialogue line yields. A card that adds information may stand beside it: compare meanings first. | `telop_signs.py`, `caption_repeat.py` |

## Look

| Rule | Check |
|---|---|
| Font, colours and layout come from the video's own style. Offer three rendered options and let the person who asked choose. | SKILL §1 |
| Every glyph exists in the chosen font. A fallback glyph shows up as one oversized letter. | rendered frame |
| Positions are measured, and text is centred to the pixel. | `measure.py`, `sweep.py` |
| Little text at once. The picture stays free. | rendered frame |

## Work

| Rule | Check |
|---|---|
| All checks run before the full encode. A fix is tried on one rendered frame first. | `render.py` refuses without `gate.py` |
| Every visual fix is compared with the source: source crop above, render below, for every affected instance, with numbers. | `box_qa.py`, `qa_telops.py` |
| Fix the pipeline or the reviewed data. Never edit the generated ASS, silence a check or loosen a threshold. | SKILL ground rules |
| Whatever changes shipped data is a script in the repository, not a one-off command. | SKILL Scripts |
| When a method keeps failing, replace the method instead of tuning it again. | [`improvement-loop.md`](improvement-loop.md) |
| A check result older than the build does not count. Look at frames of the final file before you call it done. | `sweep.py`, `final_verify.py` |

## Why some of these exist

- Two models that share an input agree on the same mistake. A second model family, or a caption in the video, is a witness.
- A recogniser reading one frame per second misses captions shorter than a second, so a clean list proves only that the
  sampling found nothing more.
- Pixel similarity lets neighbouring captions and still backgrounds extend each other. Reading the text on every frame does not.
- libass moves lines out of each other's way unless every line has its own `\pos`.
- libass can drop a long-lived drawing after a seek into its middle. `max_shape_event` splits it.
- A cache keyed only on its arguments returns stale results after a code change. `telop_measure.py` hashes its own source.
- mpv prints progress only to a terminal. `render.py` asks it over IPC, with a short socket path because macOS limits the length.
- macOS Vision text recognition can fail after a few hundred requests in one process. RapidOCR on ONNX Runtime did not.
- Hardware decoding can return no frames for an AV1 source. Decode it in software then.
- The fonts that ship with a system may lack an italic. A slant made by libass can break glyphs, so do not mark speakers with italics.
