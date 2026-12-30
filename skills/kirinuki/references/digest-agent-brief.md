# Brief for drafting one batch of a digest

You draft one batch of a catch-up digest: for each episode a header card, and the clips that tell a viewer what
happened in it. You do not download or render anything. Whoever gave you this checks your draft against the
transcripts and renders the video.

## Input

`batch_<X>.input.json`: a list of episodes with `slug`, `key`, `date`, `series`, `title`, `transcripts` (paths) and
`notes` (a path or null).

Read every transcript completely, from the first line to the last. Large files take several reads. With two
transcripts of one episode read both. Read the notes for structure, segment titles and names. For exact times use the
helper instead of guessing:

```sh
<skill_dir>/scripts/run.sh cues.py <transcript> --window START-END
```

Times are seconds in the original recording.

## What to write per episode

1. A header card: `["<series> #<n> (M/D)", "<hosts>", "<one or two lines on what the episode covered>"]`. Keep lines
   short, about 30 characters. `\n` starts a second line.
2. Clips in broadcast order, usually 2 or 3 for a main episode and 1 for a bonus track. In this order of priority:
   what the episode was mainly about and the best moment inside it; real reactions, teasing, stories and slips;
   concrete news (releases, dates, guests) as one short clip. Never greetings, title calls, sponsor reads or songs.
3. For each clip:
   - 8 to 60 seconds. Start on the setup line and end just after the punchline or reaction. Never cut mid-sentence.
     `ranges` drops silence over about 3 s, or a tangent that kills the moment.
   - `tag`: the headline viewers read. A quote, or exactly what happens. Never "面白いシーン".
   - `note`: 2 or 3 lines, because the viewer has not heard the episode. Line 1 is the segment. Line 2 is what led to
     the moment. Line 3, if needed, is who is who, or the background of a name or in-joke. Every name in the subtitles
     must be explained by the note or the card.
   - `cues`: `[start, end, speaker, text]` inside the clip's span. Text comes from the transcript, lightly cleaned. A
     word you cannot make out becomes "…". Never write words that are in no transcript. At most 2 lines (`\n`), about
     20 characters a line, about 3 s of speech.
   - Names: correct a garbled name only when the notes or the same transcript spell out that person in a clear line.
     Never infer a name from context. If you are not sure, write 「…さん」. A wrong name is worse than a blank.
   - Speakers: a named code only when the transcript makes the speaker unambiguous (a solo show, or somebody saying
     their own name). Otherwise `U`. `S` is for sounds such as （悲鳴）. Define named codes in `speakers`.

## Output

Write exactly one JSON file to the path you were given:

```json
{
  "speakers": {"H": {"label": "ホスト", "color": "#f08a00"}},
  "episodes": [
    {
      "slug": "lunch-talk", "key": "ep_01", "date": "2030-01-07",
      "label": "Lunch Talk #1", "color": "#f08a00",
      "card": ["Lunch Talk #1 (1/7)", "ホスト（ソロ）", "…"],
      "clips": [
        {"tag": "…", "note": "お便りコーナー\n…", "start": 123.4, "end": 160.0,
         "cues": [[123.5, 126.0, "H", "…"]]},
        {"tag": "…", "note": "…\n…", "ranges": [[300.0, 330.5], [342.0, 361.0]],
         "cues": [[300.2, 303.0, "U", "…"], [342.1, 345.0, "U", "…"]]}
      ]
    }
  ]
}
```

`ranges` replaces `start` and `end` with spans played back to back. Cue times stay in the original timeline, and the 60 s
limit counts the total of the ranges. Pick one `color` per series and keep it.

Run `<skill_dir>/scripts/run.sh validate_parts.py <folder of the batch>` before you finish and fix what it lists for your batch. Reply
with the output path and one line per episode with its clip tags, nothing else.
