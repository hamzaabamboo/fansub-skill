"""Turn the agent-reviewed transcript into <episode>/cues.json.

Inputs in build/: curated_*.tsv (SPK<TAB>m|o<TAB>JP[<TAB>@seconds]; SPK = a speaker `code` from
episode.json (default its first letter), or B for unison) and en_*.txt (one English line per curated line, same
order). Each line is aligned, in order, to Whisper's characters. Outputs cues.json and
build/curated_align.txt; exits non-zero if any line is unmatched or the English count differs.
usage: curated_to_cues.py <episode_dir>
"""
import difflib
import json
import sys

from fansub_lib import episode_from_argv, norm, whisper_chars

ep = episode_from_argv()
aliases = [tuple(x) for x in ep.cfg.get("match_aliases", [])]
SPK = {c: s for s, c in ep.code.items()}


def n(text):
    return norm(text, aliases)


chars, times = whisper_chars(ep, n)
W = "".join(chars)

rows = []
for f in sorted(ep.build.glob("curated_*.tsv")):
    for line in f.read_text(encoding="utf-8").splitlines():
        if line.strip():
            p = line.split("\t")
            rows.append({"spk": SPK[p[0]], "role": "main" if p[1] == "m" else "overlap", "jp": p[2],
                         "hint": float(p[3][1:]) if len(p) > 3 and p[3].startswith("@") else None})
en = [l for f in sorted(ep.build.glob("en_*.txt")) for l in f.read_text(encoding="utf-8").split("\n") if l != ""]
if en and len(en) != len(rows):
    sys.exit(f"en_*.txt has {len(en)} lines, curated has {len(rows)}")

ptr, out, report, bad = 0, [], [], 0
for i, r in enumerate(rows):
    a = n(r["jp"])
    st = en_ = None
    how = "hint"
    if r["hint"] is not None:
        st, en_ = r["hint"], r["hint"] + max(0.6, 0.12 * len(a))
    else:
        lo = max(0, ptr - 15)
        hi = min(len(W), ptr + (2 * len(a) + 15 if len(a) <= 8 else 3 * len(a) + 60))
        blocks = [b for b in difflib.SequenceMatcher(None, a, W[lo:hi], autojunk=False).get_matching_blocks() if b.size >= 2 or (b.size and len(a) <= 3)]
        clusters, cur = [], []
        for b in blocks:
            if cur and b.b - (cur[-1].b + cur[-1].size) > 6:
                clusters.append(cur)
                cur = []
            cur.append(b)
        if cur:
            clusters.append(cur)
        blocks = max(clusters, key=lambda c: (sum(x.size for x in c), -c[0].b)) if clusters else []
        matched = sum(b.size for b in blocks)
        how = f"match {matched}/{len(a)}"
        if blocks and matched >= max(1, 0.4 * len(a)):
            first, last = blocks[0], blocks[-1]
            s_idx = max(0, min(lo + first.b - first.a, len(W) - 1))
            e_idx = max(s_idx, min(lo + last.b + last.size - 1 + (len(a) - last.a - last.size), len(W) - 1))
            st, en_ = times[s_idx][0], times[e_idx][1]
            if r["role"] == "main":
                ptr = lo + last.b + last.size
        else:
            how = "UNMATCHED " + how
            bad += 1
            prev = out[-1]["end"] if out else 0.0
            st, en_ = prev + 0.05, prev + 0.05 + max(0.6, 0.12 * len(a))
    out.append({"id": f"{i:04d}", "start": round(st, 3), "end": round(en_, 3), "speaker": r["spk"], "role": r["role"],
                "source": r["jp"], "target": en[i] if en else "", "align": how})
    report.append(f"{i:04d} {st:8.2f} {en_:8.2f} {ep.code[r['spk']]} {r['role'][0]} {how:22} {r['jp']}  ||  {en[i] if en else ''}")

ep.path("curated_align.txt").write_text("\n".join(report) + "\n", encoding="utf-8")
mains = [c for c in out if c["role"] == "main"]
backwards = [(a["id"], b["id"]) for a, b in zip(mains, mains[1:]) if b["start"] < a["start"] - 0.05]
(ep.root / "cues.json").write_text(json.dumps({"source": "faster-whisper words + speaker model, reviewed line by line (build/curated_*.tsv, build/en_*.txt)", "cues": out}, ensure_ascii=False, indent=2), encoding="utf-8")
print(len(out), "lines;", bad, "unmatched;", sum(r["hint"] is not None for r in rows), "hinted; out of order:", backwards)
sys.exit(1 if bad or backwards else 0)
