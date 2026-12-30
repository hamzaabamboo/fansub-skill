"""Dialogue lines that repeat a caption already on screen, in Japanese or English. Library of build.py and gate.py."""
import re
import unicodedata
from difflib import SequenceMatcher

TAG = re.compile(r"\{[^}]*\}")
READING_CPS = 20


def text_key(text):
    text = TAG.sub("", text).replace(r"\N", " ").replace(r"\h", " ")
    return "".join(c for c in unicodedata.normalize("NFKC", text).casefold() if c.isalnum())


def japanese_key(text):
    return text_key(text).replace("ていた", "てた")


def dialogue_telops(signs):
    for sign in signs:
        if " talk " not in sign["note"]:
            continue
        line = next((e["text"] for e in sign["events"] if e["layer"] == 9 and "text" in e), "")
        english, japanese = text_key(line), japanese_key(sign["jp"])
        if english or japanese:
            yield round(sign["start"] * 100), round(sign["end"] * 100), english, japanese


def matches(english, japanese, telop_english, telop_japanese):
    if english and english == telop_english:
        return True
    if japanese and japanese == telop_japanese:
        return True
    return min(len(japanese), len(telop_japanese)) >= 8 and SequenceMatcher(
        None, japanese, telop_japanese, autojunk=False).ratio() >= 0.90


def display_fragments(cue, telops):
    english, japanese = text_key(cue["target"]), japanese_key(cue["source"])
    start, end = (round(cue[key] * 100) for key in ("disp_start", "disp_end"))
    covered = sorted((a, b) for a, b, en, jp in telops
                     if a < end and start < b and matches(english, japanese, en, jp))
    if not covered:
        return [cue]
    visible = []
    for a, b in covered:
        if start < a:
            visible.append((start, a))
        start = max(start, b)
    if start < end:
        visible.append((start, end))
    return [{**cue, "disp_start": a / 100, "disp_end": b / 100}
            for a, b in visible if b - a >= max(40, len(cue["target"]) * 100 / READING_CPS)]


def visible_repetitions(ass, signs, seconds):
    telops = list(dialogue_telops(signs))
    failures, tested = [], 0
    for line in ass.read_text(encoding="utf-8").splitlines():
        if not line.startswith("Dialogue:"):
            continue
        fields = line.split(",", 9)
        if fields[3] not in {"EN", "JP", "Overlap"}:
            continue
        start, end = (round(seconds(t) * 100) for t in fields[1:3])
        english = text_key(fields[9]) if fields[3] != "JP" else ""
        japanese = japanese_key(fields[9]) if fields[3] == "JP" else ""
        for a, b, en, jp in telops:
            if start >= b or a >= end:
                continue
            tested += 1
            if matches(english, japanese, en, jp):
                failures.append(f"{fields[1]}–{fields[2]} {fields[3]} {TAG.sub('', fields[9])}")
    return failures, tested
