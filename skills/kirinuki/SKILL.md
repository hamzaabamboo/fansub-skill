---
name: kirinuki
description: Cut your own recordings (streams, radio shows, podcasts, talks) into tight 切り抜き-style clips with burned-in subtitles, context notes and speaker colours. Makes single-episode highlight reels, themed montages, and weekly or monthly catch-up digests with header cards and a browser viewer. Use when asked to clip, 切り抜き, montage, highlight reel, "best bits", weekly or monthly digest, or "what happened this week" as video, from a local video or audio file and its transcript. For a full subtitled episode use fansub.
---

# Kirinuki: clip montages and digests

Every second on screen should be a moment worth watching: no dead air, no generic "funny scene" labels, no
canned intro or outro. Picking the moments is the job. The renderer is mechanical.

Only clip recordings you made yourself or have the rights holder's permission to use. The scripts never log in
anywhere, and never get around a paywall or copy protection.

Run everything as `<skill_dir>/scripts/run.sh <script.py> ...`. `run.sh <script.py> --help` prints what a script
reads and writes. Needs `uv`, `ffmpeg`, `ffprobe`, a Japanese font, and `yt-dlp` only for episodes given by `url`.

## 1. List the episodes

`kirinuki.json` in your project names the recordings, and paths are relative to it. Copy `examples/project/kirinuki.json`:

```json
{"episodes": [
  {"slug": "lunch-talk", "series": "Lunch Talk", "key": "ep_01", "date": "2030-01-07", "title": "Episode 1",
   "media": "media/ep_01.mp4", "background": "media/ep_01.png", "transcripts": ["transcripts/ep_01.srt"], "notes": "notes/ep_01.json"}
]}
```

- `media` is a video or audio file you have. `url` instead is a public page yt-dlp can read as an anonymous visitor.
- `background` (optional) is the picture shown behind audio-only media.
- `transcripts` need times: `.srt`, `.vtt`, YouTube `.json3`, or JSON with `start`, `end`, `text` (Whisper
  `segments`). A plain `.txt` may stand next to them as a second reading. No transcript yet: make one with the
  `fansub` skill's `run_whisper.py` or any Whisper tool.
- `notes` (optional) is any file with the episode's structure, names and segment titles.

For one montage from one file you can skip this and write the spec of §5 by hand.

## 2. Read, then pick

Read every in-scope transcript completely. Notes and summaries give structure, never quotes. With two transcripts
of one episode read both, because one often has the words the other lost. `cues.py` points at candidates and does
not choose for you:

```sh
run.sh cues.py <transcript> --heat 30          # buckets of 30 s with the most reaction words
run.sh cues.py <transcript> --window 541-583   # exact cue times in a window
run.sh cues.py <transcript> --gaps 1.5         # silences you may cut
```

A digest is a catch-up, not a blooper reel. Someone who watched nothing should finish it knowing what happened in
every episode. So for each episode:
- open with a header card of about 4 s: show, episode and date; hosts; one or two lines on what it covered;
- then one clip per main segment, in broadcast order, choosing the moment that shows what the segment was about;
- end with the episode's news as short, one-line clips;
- give every clip a `note`: line 1 the segment, line 2 what led to the moment (the question, the game rules, what they
  had just talked about), line 3 who is who and the background of any name or in-joke in the subtitles. A clip that
  drops a name nobody introduced, or starts mid-topic, is the most common fault. The note is the fix.

What earns a clip: real reactions, teasing and comebacks, personal stories, slips, a running joke that pays off, and
new information that matters, in one line. What never does: greetings and sign-offs, title calls, read-out
announcements, songs (rights), and a setup with no payoff. In a quiet week ship fewer clips. Never fill a quota.

For a reel on one theme, leave out routine news unless the scene itself has a reaction or a payoff.

## 3. Cut tight, and only the edges

- Start on the setup line and end half a second after the punch or the reaction. 8 to 60 s per clip.
- Keep pauses, breaths and overlapping laughter, because the timing is the joke. Use `ranges` only for silence over
  about 3 s or a tangent that kills the moment, never mid-sentence. No zooms, sound effects or emoji.
- Do not cut a line so that it says something the speaker did not say. If the joke needs the sentence before it,
  the sentence before it stays in.
- Cue times stay in the source's timeline. The renderer moves them across cuts.
- Digests and reels are chronological. Order by impact only when somebody asks for a best-of.

## 4. Subtitles

Take text and times from the transcript. Clean only what you are sure of. A word nobody can make out becomes "…":
never write words that are in no transcript. One cue holds at most about 3 s of speech, two lines (`\n`), about 20
Japanese characters a line. Longer lines shrink.

Speaker codes are yours to define per spec (`H` for the host). Name a speaker only when the transcript makes it
unambiguous. Otherwise use `U` (unattributed). `S` is for sounds such as （悲鳴）.

## 5. Spec and render

```json
{
  "sources": {"ep1": {"path": "media/ep_01.mp4"}, "radio3": {"path": "media/r3.m4a", "background": "media/r3.png"}},
  "speakers": {"H": {"label": "ホスト", "color": "#ff3d8b"}},
  "clips": [
    {"id": 1, "card": ["Lunch Talk #1 (1/7)", "Host and guest", "What the episode covered"], "color": "#1f7bff"},
    {"id": 2, "src": "ep1", "label": "Lunch Talk #1", "tag": "「もう一回だけ」が三回目",
     "note": "ゲームコーナー\n負けた人が次の曲を選ぶルール",
     "ranges": [[1215.5, 1236.0], [1238.5, 1266.0]],
     "cues": [[1216.8, 1219.6, "H", "もう一回だけ\nやらせてください"]]}
  ]
}
```

`tag` is the headline viewers read: a quote, or exactly what happens. Never "面白いシーン". `label` is series and
episode. `start` and `end` replace `ranges` for a single span. `make_kirinuki.py --help` lists every key, fonts included.

```sh
run.sh make_kirinuki.py spec.json scratch/work out.mp4 [name=path ...]
```

While you iterate, `"only": [2]` in the spec renders just those clips.

## 6. Many episodes: batches

Reading a month alone does not scale. Split it, and check what comes back:

1. `run.sh episodes.py kirinuki.json 2030-01-01 2030-01-31 > digests/2030-01/episodes.json`
2. `run.sh make_batches.py digests/2030-01/episodes.json digests/2030-01/parts` writes `batch_A.input.json` and so on.
   Give each batch to one agent (or person) with
   [`references/digest-agent-brief.md`](references/digest-agent-brief.md), its input file and the output path `batch_A.json`.
3. `run.sh validate_parts.py digests/2030-01/parts` finds missing episodes, bad lengths, cues outside their clip and
   lines that are not in the transcript. Then read every part yourself: check each name and quote against the
   transcripts, and send back batches that invent, lack context or pick filler.
4. `run.sh merge_parts.py digests/2030-01/parts digests/2030-01/episodes.json digests/2030-01/digest_spec.json`
5. `run.sh run_digest.py digests/2030-01/digest_spec.json digests/2030-01/episodes.json scratch digests/2030-01/digest.mp4`
   works one episode at a time, deletes only what it downloaded itself, and resumes after a stop.
6. `run.sh make_index.py digests/2030-01/digest_spec.json digest.mp4 "January 2030" > digests/2030-01/INDEX.md`
7. `run.sh make_viewer.py digests` writes `digests/index.html`: pick a digest, search it, click a clip to jump there.

Check free disk space first, and keep downloads and work files in a scratch folder outside your repository.

## 7. Look before you report

Extract a frame inside several clips while a cue is up (`ffmpeg -ss <t> -i out.mp4 -frames:v 1 f.png`) and look: text
inside the picture, colours right, nothing cut off. Check that there is sound (`ffmpeg -i out.mp4 -af volumedetect -f null -`).
Fix and render again rather than handing over a known fault. Report the path, the length, the number of clips and what
is not verified: subtitles come from speech recognition, and speakers may be inferred.
