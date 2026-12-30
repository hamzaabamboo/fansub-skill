# Concerts, song videos and subtitles in a web player

For a concert or song video, burned in or drawn by a web player over an embedded video. The numbers come from one
concert of about three hours with some thirty songs. Lyrics belong to their authors: use and publish them only with
permission, and keep them out of a public repository.

## A layout that worked

- Top of the picture: the English translation, in the singer's colour. Then a large gap. Bottom, downwards: romaji,
  furigana, kanji.
- Only the romaji is karaoke: one smooth left-to-right wipe with a light glow behind it. The kanji is plain, still and
  smaller than the romaji. Effects on every letter, and effects on the kanji, made the lines hard to read.
- A lyric already printed on the video stays untouched. Put furigana above it and the romaji above that. Tinting or
  redrawing printed letters looks like subtitles on subtitles. `lyric_trace.py` turns still, printed lettering into ASS
  drawings for the case where you must cover it exactly.
- One singer: that person's colour. Two to five voices: a gradient through their colours, blended in OKLab. Everybody:
  one group colour, never a rainbow.
- Talk between songs carries no glow. The glow belongs to sung lines.
- One size for the whole site: talk about 2.2% of the picture width. In ASS units at 1080p the translation was 27, romaji
  32, kanji 54 and furigana 28. Sizes 13 to 15% larger were too big. Keep the plain captions in the same fonts and sizes.
- Keep the stage free: the lyric layer used the top 14% and the bottom 19%. Look at close-ups before delivery.

## Data

- Who sings what comes from a singer chart, matched to the lyric lines by length and time. Never derive it from elapsed
  time. When no chart says who has which line, use the group colour.
- A live version often runs on the studio backing track. Cross-correlate 12 s windows (24 s for a room recording), keep
  offsets that at least two windows agree on, and move known cue times by them. A single odd window is a false match. One constant offset
  over most windows means finished lines can be moved as they are.
- A steady drift instead of a constant shift means the camera's sound runs slightly slow.
- What was sung wins over the lyric sheet. Search the vocal transcript for clear words no line covers: introductions, shouts
  and spoken parts are on no sheet. Leave out Japanese words that stay uncertain. The English still shows.
- Do not give Whisper a list of names as `initial_prompt` on short or noisy clips. It returns the list as speech.

## Timing

- Before you move a line's start, ask three witnesses: a clean recording, a published cue time if there is one, and the
  loudness of the vocal stem. Move it when two agree within 0.3 s.
- A recogniser's start time for the first word of a phrase is no witness: it is stretched back over the breath before it, by
  up to 0.9 s, and two recognisers make the same mistake together. Use the forced alignment of the known words
  plus the rise in the vocal stem, and test the method on lines whose start is certain.
- Align a new song line by line inside known windows. One alignment over a whole song is good in solo parts and drifts by up
  to 20 s in shouted refrains. Fall back to the known start when an aligned start is more than 1.2 s away from it.
- An aligner without a pause before the line starts too early, inside the last words of the line before it.
- The aligner fails on very slow singing. Put those times in by hand, with the evidence.
- With several videos of the same recording, align each and vote one set of times per song. The vote also exposes a first
  syllable that one alignment stretched back over the breath.
- A line's wipe stays inside the time the line is visible, and the line stays up while the last note is held.
- Check every line's time on screen against its length, not only the wipe against the line. A long line up for half a
  second, a line that starts late and a colour sweep pressed into the last moment all pass a check of the wipe alone.
- A printed line cannot start before the one before it has left the picture. Compare the singer chart with the lines: a
  recogniser reads a repeated refrain line as the line before it.

## Traps

- A web renderer may size a font by OS/2 `usWinAscent + usWinDescent` and not by the `hhea` values. Where the two differ,
  computed widths are wrong, lines sit off centre and the colour runs ahead of the letters. A gate that compares computed
  numbers with each other passes anyway. Measure one rendered line against the computed width first.
- A spoken line inside a song belongs to the talk subtitles only. Compare the two layers, or the same line shows twice.
- Reading rules that match substrings hit inside longer words: a rule for 間に also matches 時間に. After any change write out
  all readings before and after, compare them, and read every kanji that has two readings.
- Printed song titles need their place. Measure their edges and move the translation aside while they are up.
- Do not simply lengthen a plain caption that is too fast, because it then runs over the next one.
- Repeated glyph outlines made one file 20 MB. Plain text events with one animated `\clip` per line brought it to 4 MB,
  about 580 KB compressed.
- Never rebuild a shared web font from one video's letters. Keep every letter that is already in it.

## Web player

- Below about 480 px of picture width a styled layer is unreadable, so let the player show the plain cue track there. Then
  both must be complete, in every language. Count cues per song and language before a release: an empty song in one
  language is a hole.
- The plain track has no signs. Put the few signs that carry the message into it, and leave out lyrics the video prints.
- Raise talk above names or lines printed at the bottom only while those show, and keep it on one line over a row of faces.
- A static host may compress `.txt` and not `.ass`. A file named `<id>.<language>.ass.txt` then loads several times faster.
- Test in a real browser with its disk cache off: jump to given times and save what the player drew. Use a fresh browser
  every few runs, and delete its profile at the end.
- Many downloads in a row trigger a video site's robot check for the whole network. Fetch few files, and do not use account
  cookies to get past it.
