# Fansub style and layout

**There is no template: whoever asked for the subtitles chooses each episode's look from options you present
(SKILL §1).** Every option comes from that video's own style. Fonts, colours, outline/shadow,
sizes, layout and vibe are taken from the video and its channel (its existing captions/telops,
logos, member or host colours), observed in clean frames and written down with the frame each
choice came from. The values below are one episode's answer to the question,
kept as a worked example of the level of care, not a template to reuse. What carries over to
every episode is the method (measure, match, check every frame) and the timing rules.

For translations of visible lettering, sample each sign’s fill, outline and shadow from its source
frame and use those colours in the ASS. Measure the outline width separately. Report low source
contrast without repainting the lettering.
For a layer-specific correction, preserve the accepted front text and source footage. Identify offset
rear text separately from its outline and remove only the rejected event; follow SKILL §9's frame-first
check before changing the rest of the design.
When a translated logo cue accompanies an existing Roman wordmark, fit its rendered ink to that wordmark and measure both in the source and rendered frames. Dialogue and other captions keep their usual size checks.

## Worked example: a two-host radio episode over a still picture

### Look
- Target: the level of a careful anime fansub: speaker-coloured lines, karaoke, everything on screen
  typeset. Base new style choices on real fansubs you have looked at, not on invention.
- Keep the screen uncluttered: one dialogue block (EN over JP), backchannels under pills,
  section pill, signs. Text sized for easy reading at 1080p (EN 50 px, JP 30 px, overlaps 34 px).
- Telop stack on every dialogue line: white fill, speaker-coloured edge, deep outer rim, soft
  shadow. Speaker colours = the colours of the nameplates in the art, and a third colour for unison.
- Font: Rounded M+ 1c Bold (supply a licensed copy in the episode's `fonts/`), chosen for the art's rounded nameplates and
  because it has every sign the text needs (’, …, a Cyrillic letter in the show's name). A font without that
  letter showed an oversized fallback glyph.
- Japanese karaoke (`\kf`) from real word timings: white until sung, pale speaker tint after.
- No fades on dialogue, backchannels or pills; lines cut in and out. Section titles, corner cards
  and signs may fade.
- Section title = cream rounded pill with olive text, top-centre inside the decorative band, vertically
  centred in the band (measured band lines y25/y99 → pill y37–85, text centre ≈61). A corner card
  fades in for 5 s under it at each segment start. A plain outlined label at the top left had looked like an error message.
- Signs: typeset to match the card (olive serif heading in free space, cream band with olive
  hairline sized to the card's message box), readable size, never plain text dropped on art.

## Layout (measure every episode, do not assume)
- Measure from a clean source frame: free band below the episode card, nameplates, pills,
  decorative bands. In the example: card bottom y943 → EN y956–1012, JP y1022–1058 (gaps 13/10/22 px).
- Every line has a fixed `\an2\pos`, so libass never shifts lines when a backchannel appears.
- English stays one line (≤84 chars at 50 px ≈ 19 px/char); measure rendered bounding boxes and
  keep every centre within ±2 px of 960.
- Backchannels: centred under the speaker's own pill.
- End all overlays before the source turns black at the end.

## Timing
- For episodes with `strict_dialogue_onset`, use the later of the reviewed and ASR-aligned
  onset and round up to a centisecond. The previous line yields at the next spoken onset, even
  when that makes its display shorter than the usual minimum. Do not advance short lines based
  on loudness alone.
- When `reviewed_dialogue_edits` is present, retain dialogue by default. Review the transcript
  and the source graphic boundaries before authoring a per-cue fragment or removal. Treat an
  automatic text match as a review finding only.
- Verify reported dialogue lead against matching spoken words in the exported audio. Transcript
  timestamps and matching stream timestamps establish timing references, not speech sync.
- When a review player fails to show an embedded ASS track, deliver a burn-in and inspect
  frames decoded from the delivered file with subtitle rendering disabled.
- Line start = first spoken character; end = last character + 0.6 s (up to +1.5 s for reading),
  minimum 1.2 s, never past the next line.
- Hold a line through a gap ≤3 s only when a backchannel happens and the same speaker continues;
  hold through any gap ≤1.2 s.
- Short interjection lines never delay the next line.
- Backchannels visible ≥1.2 s.
- Reading speed: EN ≤20 cps (shorten the English, not the timing); report JP cps.

## Process
- Everything comes from the ASR and voice models first; the agent then checks every line and
  every frame. Proxy numbers or a few samples are not verification.
- Show frames before spending time on a full render, and answer a flagged screenshot with frames.

## Text fitting (every episode)
- Never wrap a caption, sign or plate whose Japanese is one line: keep one line and shrink the size (or widen the box). Only multi-line Japanese (long narration panels) may be multi-line.
