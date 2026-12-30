# Production audit lessons and validation limits

That a script runs does not establish full-episode translation, speaker accuracy, karaoke sync or
rendering on another platform. Files have failed review after passing decode and timing checks, so keep
those kinds of evidence apart.

Apply these checks when using or extending the bundled scripts:

| Area | Failure observed in prior production | Required evidence |
|---|---|---|
| Final playback | A renderer renamed the output without running its earlier full decode | Explicit full-file `ffmpeg -xerror` decode on the delivered file, plus stream/duration checks |
| Custom release gate | A custom composer checked fewer properties than the normal telop gate | Reconcile geometry, coverage, line count, contrast, speaker policy and all omitted speech/song rows |
| Input freshness | An ASS/report mtime comparison ignored layout, lyrics, telops and composer changes | Manifest hashes for every producing input and source revision; regenerate invalidated proofs |
| Text provenance | A single-cue draft row was treated as reviewed Japanese automatically | Per-row source review marker, raw ASR alternative and alignment failures grouped by provenance |
| Identity | A self-name substring was treated as proof of self-identification | Review the actual utterance; distinguish referring to somebody from identifying oneself |
| Speaker evaluation | Method selection and reported holdout reused overlapping audio | Freeze method choices before independent representative evaluation; separate short/overlap rows |
| Vote aggregation | Rank ties used cosine values from uncalibrated model scales | Document the rule and diagnostics; verify it on independent labels before treating it as confidence |
| Embedding cache | A span-only key survived changed audio/model/preprocessing | Hash audio, model, preprocessing, code and exact span; atomic writes and changed-span invalidation |
| Vote freshness | An older vote table took precedence over newer row evidence | Validate row IDs, producing hashes and selected policy before assembly |
| Review packets | A consumer expected a removed review-status label | Check the actual emitted schema/status vocabulary and reconcile every conflict ID |
| Stable-state scans | A script's widened regions did not match an older scan artifact | Record scan geometry and producer hash with output; invalidate its catalogue mapping on change |
| Portrait layers | A preview deleted PNGs used by an export | One person and one operation per episode workspace; freeze ASS/layers before export |
| Composition fit | Source rectangles were checked while translated text or line counts were omitted | Inspect rendered concurrent English/Japanese/sign boxes and count actual lines |
| Karaoke lifetime | Dialogue retiming truncated a sung overlap or shifted relative highlight timing | Preserve onset, sung end, display end and relative `source_kf` through each transformation |
| Karaoke data | Zero-length highlight units and weak pilot rows survived text-equality checks | Record per-line timing provenance, weak units and source review; text equality is only one check |
| ASS content | Raw braces/backslashes altered rendering semantics | Escape reviewed plain text while retaining intentional ASS/karaoke tags separately |
| Resume | Old model, script or stem outputs were reused by basename/window alone | Resume only matching input/model/code hashes; changed windows become new work |
| Audio probes | Changing a declared sample rate changed pitch as well as tempo | Record the actual transformation and model family; distinguish correlated agreement |
| Remote jobs | A shell pipe hid an upstream failure and transferred chunks lacked checksums | Inspect each process exit, checksum transfers, retrieve final results and stop owned runtime |
| Performance | Available NVENC support did not validate the actual mpv/pipe path | Probe the exact composition/raster/encoder route and measure its individual bottlenecks |
| Export size | A hardware bitrate made static art much larger than its source | Measure actual size and decoded text readability against the selected delivery objective |
| Scratch assembly | One-shot row-position edits and overwritten drafts could not reproduce a release | Header-based, idempotent data transformations in project-owned scripts with explicit inputs |

These are reusable failure mechanisms and acceptance checks, not claims that every
listed limitation has been repaired in the extracted code. Read current implementations before use.
