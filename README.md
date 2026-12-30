# fansub-skill

Two skills for AI coding agents such as Claude Code or Codex, for people who subtitle and clip Japanese video:

- **fansub** turns a video into a fully subtitled one: English in each speaker's colour, Japanese karaoke, translated
  name plates and captions that follow the originals, checks that stop a bad render, and an ASS file plus a hardsubbed MP4.
- **kirinuki** cuts recordings into 切り抜き-style clips and digests: context notes, coloured subtitles, header cards, an
  index and a small web page to browse them.

The scripts also run without an agent. The agent's part is what a person would do otherwise: read, translate, choose, look.

Subtitle, clip and publish only what you made yourself or have the rights holder's permission for. Nothing here logs in
anywhere, and nothing gets around a paywall or copy protection.

## What you need

- [uv](https://docs.astral.sh/uv/), which gets Python 3.12 or newer and the packages by itself
- `ffmpeg` and `ffprobe`. fansub also needs `mpv` built with libass
- a `.ttf` or `.otf` font with Japanese and Latin letters, for example
  [M PLUS Rounded 1c](https://fonts.google.com/specimen/M+PLUS+Rounded+1c) or [Noto Sans JP](https://fonts.google.com/noto/specimen/Noto+Sans+JP)
- `yt-dlp`, only to fetch a public page

Made on macOS. Most of it is plain Python and ffmpeg. [What depends on the Mac](#limits) is listed below.

## Install

Copy or link the skill folders to where your agent looks for skills. For Claude Code:

```sh
git clone https://github.com/hamzaabamboo/fansub-skill && cd fansub-skill
ln -s "$PWD/skills/fansub" "$PWD/skills/kirinuki" ~/.claude/skills/
```

Then ask for it: "subtitle this video in English" or "clip the best bits of this recording".

## Start: fansub

A made-up 12-second episode goes from reviewed lines to a finished MP4 without any speech model:

```sh
cd skills/fansub/scripts
./run.sh demo_episode.py  ~/demo ~/fonts/YourFont.ttf   # draws a video and writes made-up lines
./run.sh curated_to_cues.py ~/demo                      # reviewed lines + word times -> cues
./run.sh telop_signs.py ~/demo                          # translates the name plate and the caption in place
./run.sh build.py ~/demo                                # -> demo.ass, demo.srt, demo.ja.srt
./run.sh render.py ~/demo                               # runs every check, then -> demo.mp4
```

For your own video, make a folder with an `episode.json` (copy `skills/fansub/examples/episode.example.json`), put the video
in `build/src/`, and follow [`skills/fansub/SKILL.md`](skills/fansub/SKILL.md). The speech and voice steps download models, and
each script names what it needs.

## Start: kirinuki

An example with two made-up episodes, one of them without a picture:

```sh
cd skills/kirinuki/examples/project && ./make_media.sh  # draws the test recordings
R=../../scripts/run.sh; mkdir -p ~/digests/2030-01
$R episodes.py kirinuki.json 2030-01-01 2030-01-31 > ~/digests/2030-01/episodes.json
$R merge_parts.py parts ~/digests/2030-01/episodes.json ~/digests/2030-01/digest_spec.json
$R run_digest.py ~/digests/2030-01/digest_spec.json ~/digests/2030-01/episodes.json ~/digests-scratch ~/digests/2030-01/digest.mp4
$R make_viewer.py ~/digests                             # -> ~/digests/index.html
```

For your own recordings, list them in a `kirinuki.json` like the one in that folder and follow
[`skills/kirinuki/SKILL.md`](skills/kirinuki/SKILL.md).

## Find your way

`run.sh <script.py> --help` prints what a script reads, writes and needs, without installing its models.

| Where | What |
|---|---|
| `skills/fansub/SKILL.md` | the steps, all settings, a table of all scripts |
| `skills/fansub/references/quality-rules.md` | what a finished fansub has to satisfy, and what checks it |
| `skills/fansub/references/sehasu.md`, `sehasu-pipelines.md` | Sehasu: live-footage variety graphics, tracked and replaced frame by frame |
| `skills/fansub/references/live-concert-karaoke.md`, `karaoke-tools.md` | concerts, songs, karaoke timing |
| `skills/fansub/references/portrait-*.md` | radio video with round speaker portraits |
| `skills/kirinuki/SKILL.md` | choosing moments, cutting, subtitles, digests, viewer |

Settings from the environment: `FANSUB_WORKSPACE` is the folder that relative paths in `episode.json` start from (default: the
current one), `FANSUB_ASR_MODEL_DIR` the model for `resolve_decode.py`, `KIRINUKI_FONT` and `KIRINUKI_FONT_MEDIUM` the clip fonts.

## Limits

- Speech recognition and voice models make mistakes. The checks find timing, layout and colour faults, not a wrong word or a
  wrong name. Read [`validation-limits.md`](skills/fansub/references/validation-limits.md) before you trust a result.
- Tried on made-up clips for this version: the two starts above and every kirinuki script. The model steps, the tracking route
  and the portrait and karaoke tools come from real projects and have not all been run again in this form.
- Pictures are expected at 1920×1080 in fansub. kirinuki takes any shape and renders 1280×720.
- Mac only: `ocr_telops.py`, `scan_rapidocr.py`, and hardware encoding in `render.py --small` and `render_composed.py` (which has `--x264`).
- `telop_raster.py` looks for libass on the system, then in Homebrew's folder.

## Used, not included

Nobody else's code, fonts, models, lyrics or footage is in this repository. The scripts load these at run time under
their own licences: faster-whisper and Whisper models, sherpa-onnx, SpeechBrain, pyannote segmentation, CAM++ and ERes2NetV2, ReDimNet (its
code is fetched through torch.hub), ReazonSpeech, RapidOCR, InsightFace's SCRFD detector, fugashi with UniDic, and OpenJTalk. Check a model's terms before commercial use.

Good companions by other people, both MIT: [ja-en-translate](https://github.com/A1wace-dev/ja-en-translate) for careful
Japanese-English translation, and [antislop](https://github.com/miqdadbadjuber/anti-slop) for English that does not sound generated.

## Licence

MIT, see [LICENSE](LICENSE).
