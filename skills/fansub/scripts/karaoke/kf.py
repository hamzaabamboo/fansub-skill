"""ASS karaoke tags from word timings, relative to the cue onset.

kf(chunks, words, start): one {\\kfN} per chunk, {\\kN} gaps between words. Chunks and words pair positionally.
source_kf(jp, words, start): cuts the supplied lyric `jp` at the aligner's word boundaries (matched on normalized characters)
so the highlighted text is the supplied lyric, not the aligner's tokens.
highlighted_text(marked): the text with its tags removed, for source-equals-highlight checks.
"""
import re
import sys
from pathlib import Path

sys.path[:0] = [str(Path(__file__).resolve().parents[1])]

from fansub_lib import norm_chars

TAGS = re.compile(r"{[^}]*}")


def plain(text):
    return "".join(c for c, _ in norm_chars(text))


def kf(chunks, words, start):
    parts, clock = [], round(start * 100)
    for chunk, w in zip(chunks, words):
        if not chunk:
            continue
        s, e = max(clock, round(w["start"] * 100)), round(w["end"] * 100)
        if s > clock:
            parts.append(f"{{\\k{s - clock}}}")
        parts.append(f"{{\\kf{max(0, e - s)}}}{chunk}")
        clock = max(s, e)
    return "".join(parts)


def source_kf(jp, words, start):
    positions = [i for _, i in norm_chars(jp)]
    cuts, done = [0], 0
    for w in words[:-1]:
        done += len(norm_chars(w["word"]))
        cuts.append(positions[done] if done < len(positions) else len(jp))
    cuts.append(len(jp))
    return kf([jp[a:b] for a, b in zip(cuts, cuts[1:])], words, start)


def highlighted_text(marked):
    return TAGS.sub("", marked)
