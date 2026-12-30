"""Singer codes of a lyric table -> member colours and the portrait voices that light for it.

<episode>/build/karaoke/singers.json:
  {"codes": {"<code>": {"members": ["<name in layout.json member_colours>", ...], "voices": ["<cast ID in layout.json heads>", ...]}}}
`members` colour the lyric rim (a code not listed counts as one member named by the code itself); `voices` are only the cast whose singing is
confirmed in the recording and may be [] (no portrait lights). Colours follow layout.json `member_colours` order, whatever order `members` lists.
"""
import json
import sys


def load(ep_root):
    layout = json.loads((ep_root / "build/layout/layout.json").read_text(encoding="utf-8"))
    path = ep_root / "build/karaoke/singers.json"
    codes = json.loads(path.read_text(encoding="utf-8"))["codes"] if path.exists() else {}
    return layout["member_colours"], codes


def resolve(code, colours, codes):
    spec = codes.get(code, {"members": [code], "voices": []})
    missing = [m for m in spec["members"] if m not in colours]
    if missing:
        sys.exit(f"singer {code!r}: no member_colours entry for {missing} in layout.json")
    return sorted(spec["members"], key=list(colours).index), spec["voices"]
