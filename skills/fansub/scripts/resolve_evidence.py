"""Candidate transcripts per review unit and the two-family support test used to accept a resolution."""
import difflib
import json

from fansub_lib import norm

FILLER = ("ご視聴", "チャンネル登録", "字幕", "おやすみなさい")
SUPPORT = 0.75
EXTRA = ("large", "anime", "parakeet", "qwen", "reazon")


def load_evidence(ep):
    words = {name: [w for s in ep.read(f"whisper_{name}.json")["segments"] for w in s["words"]] for name in ("large", "turbo")}
    return {"words": words, "gap": {g["id"]: g["text"] for g in ep.read("gap_asr.json")["rows"]},
            "parakeet": ep.read("resolve_parakeet.json"), "reazon": ep.read("resolve_reazon.json"),
            "qwen": ep.read("resolve_qwen.json") if ep.path("resolve_qwen.json").exists() else {},
            "anime": ep.read("resolve_anime.json") if ep.path("resolve_anime.json").exists() else {},
            "stems": stem_channels(ep), "extra": extra_decodes(ep)}


def extra_decodes(ep):
    """Later per-span decodes (build/untracked and its subfolders), keyed by their unit; they add to older evidence."""
    held = {}
    for listing in sorted(ep.path("untracked").glob("**/items.json")):
        out = {n: json.loads(path.read_text(encoding="utf-8")) if (path := listing.parent / f"out_{n}.json").exists() else {} for n in EXTRA}
        for item in json.loads(listing.read_text(encoding="utf-8")):
            for unit in item.get("dropped", item["key"]).split(","):
                held.setdefault(unit, {}).update({f"extra_{n}{suffix}": text for n in EXTRA for name, suffix in (("tight", ""), ("context", "_ctx"))
                                                  if (text := out[n].get(f"{name}/{item['key']}", ""))})
    return held


def stem_channels(ep):
    folder = ep.path("mora-work") / "gpu" / "stems"
    if not (folder / "stem_parakeet.json").exists():
        return []
    qwen = {(s["region"], s["channel"]): s["text"] for s in ep.read("qwen_stems.json")["stems"]}
    speaker = {(c["region"], c["channel"]): c["speaker"] for c in ep.read("stem_speakers.json")["channels"]}
    spans = {(s["region"], s["channel"]): (s["start"], s["end"]) for s in json.loads((folder / "manifest.json").read_text(encoding="utf-8"))["stems"]}
    return [{"region": s["region"], "channel": s["channel"], "start": spans[s["region"], s["channel"]][0], "end": spans[s["region"], s["channel"]][1],
             "speaker": speaker[s["region"], s["channel"]], "words": s["words"], "qwen": qwen[s["region"], s["channel"]]}
            for s in json.loads((folder / "stem_parakeet.json").read_text(encoding="utf-8"))["stems"]]


def stem_text(channel, a, b):
    return "".join(w["word"] for w in channel["words"] if a - 0.2 <= (w["start"] + w["end"]) / 2 <= b + 0.2).strip()


def candidates(evidence, key, unit):
    a, b = unit["start"], unit["end"]
    span = {name: "".join(w["word"] for w in words if a - 0.2 <= (w["start"] + w["end"]) / 2 <= b + 0.2).strip()
            for name, words in evidence["words"].items()}
    first = unit["ids"][0]
    second = evidence["parakeet"].get(key) or evidence["parakeet"].get(first) or {}
    third = evidence["reazon"].get(key) or evidence["reazon"].get(first) or {}
    fourth = evidence["qwen"].get(key) or evidence["qwen"].get(first) or {}
    channel = next((c for c in evidence["stems"] if [c["region"], c["channel"]] == unit.get("channel")), None)
    return {"large": span["large"], "turbo": span["turbo"], "gap": " ".join(evidence["gap"][i] for i in unit["ids"] if i in evidence["gap"]),
            "parakeet": second.get("tight", ""), "parakeet_ctx": second.get("context", ""), "reazon": third.get("tight", ""), "reazon_ctx": third.get("context", ""),
            "qwen": fourth.get("tight", ""), "qwen_ctx": fourth.get("context", ""),
            "stem_parakeet": stem_text(channel, a, b) if channel else "", "stem_qwen": channel["qwen"] if channel else "",
            "anime": evidence["anime"].get(f"tight/{key}", ""), "anime_ctx": evidence["anime"].get(f"context/{key}", ""),
            "stem_anime": evidence["anime"].get(f"stem/{channel['region']}:{channel['channel']}", "") if channel else "",
            **evidence["extra"].get(first, {})}


def matches(jp, text):
    a, b = norm(jp), norm(text)
    if not a or not b or any(f in text for f in FILLER) and not any(f in jp for f in FILLER):
        return False
    if a in b:
        return True
    return difflib.SequenceMatcher(None, a, b, autojunk=False).find_longest_match().size >= max(2, round(SUPPORT * len(a))) or \
        difflib.SequenceMatcher(None, a, b, autojunk=False).ratio() >= SUPPORT


def support(jp, found):
    families = {"whisper": ("large", "turbo", "gap", "anime", "anime_ctx", "stem_anime", "extra_large", "extra_large_ctx", "extra_anime", "extra_anime_ctx"),
                "parakeet": ("parakeet", "parakeet_ctx", "stem_parakeet", "extra_parakeet", "extra_parakeet_ctx"), "reazon": ("reazon", "reazon_ctx", "extra_reazon", "extra_reazon_ctx"),
                "qwen": ("qwen", "qwen_ctx", "stem_qwen", "extra_qwen", "extra_qwen_ctx")}
    return [name for name, keys in families.items() if any(matches(jp, found.get(k, "")) for k in keys)]
