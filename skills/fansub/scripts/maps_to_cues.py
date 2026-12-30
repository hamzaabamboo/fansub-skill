"""Assemble <episode>/cues.json from an audio-timed translation table and the voice-model speaker table.

episode.json `cue_map`: {"table": tsv with start/end columns (first column = id), "jp": column, "en": column,
optional "drafts": tsv (id, jp) and "readings": tsv (id, jp, evidence). `jp` is replaced only by an explicit reviewed
reading of that cue (jp `=` accepts its own drafts) or by its own drafts when they differ in punctuation or kana alone; optional "songs": a {"cues": [...]} file merged in as written, "replaced_by_song": table
ids those song cues cover, "unmapped": a draft row map whose speech rows with status `no_words` are listed as
untimed, "sung": {id: {"voices": [...], "evidence": ..., "jp"?: ...}} timed table rows sung outside the lyric files,
emitted as song cues with exactly those recording-confirmed voices ([] when no voice is confirmed), "sung_open": {id: reason} sung rows still
needing a source check, "bounds": tsv (id, start, end, evidence) of table rows whose timing was corrected against the
recording, "recovered": tsv (id, class, start, end, jp, en, evidence) accounting for rows without a
table timing: `recovered` speech (voiced by the ensemble; `overlap` role when it overlaps, never the voice it
interrupts), `sung` (no portrait), `duplicate` of existing cues, `non_speech`, `replaced` (a cue split into `recovered` turns) or `text` (reviewed
Japanese/English for an existing cue), "english": {id: text} reviewed shorter English for cues whose timing cannot change, "read_hold": {id: reason} turns
too short to read, drawn as backchannels whose text outlasts the speech}. Speakers come from build/rows_vote.tsv, or build/rows_spk.tsv before the vote
(status `provisional`); the closest model ensemble is the label. Context judgement never overrides it. Only
build/speaker_review/identities.tsv (id, speaker, basis `self_id` or `user_confirmed`, exact quote of the cue's
Japanese) does: one speaker, the quote in that cue, a `self_id` quote naming that speaker (`speakers.<name>.self_names`),
no other speaker's self name in the cue, no word gap over IDENTITY_GAP inside it, and not before `first_seen`.
Untimed, song and empty-English rows are left out and listed in
build/cues_report.json.

With --preview <song cues.json> it merges that file instead (staged, unreleased karaoke allowed) and writes only
build/preview/cues_preview.json and build/preview/manifest.json, which lists every open item. Never a final input.
usage: maps_to_cues.py <episode_dir> [--preview <song cues.json>]
"""
import csv
import json
import sys
from collections import Counter
from pathlib import Path

from fansub_lib import apply_glossary, episode_from_argv, norm

IDENTITY_GAP = 1.0

ep = episode_from_argv()
cfg = ep.cfg["cue_map"]
preview = sys.argv[sys.argv.index("--preview") + 1] if "--preview" in sys.argv else None


def lead(voices):
    return voices[0] if len(voices) == 1 else "Both" if voices else "Song"


def read(path):
    with path.open(encoding="utf-8") as f:
        return list(csv.DictReader(f, delimiter="\t", quoting=csv.QUOTE_NONE))


rows = read(ep.root / cfg["table"])
bounds = {r["id"]: r for r in read(ep.root / cfg["bounds"])} if "bounds" in cfg else {}
timed = {next(iter(r.values())): r for r in rows if r["start"]}
bad = sorted((bounds.keys() - timed.keys()) | {k for k, r in bounds.items() if not r["evidence"].strip()})
if bad:
    sys.exit(f"bounds need a timed table row and evidence: {bad}")
for key, r in bounds.items():
    timed[key].update(start=r["start"], end=r["end"])
vote = ep.path("rows_vote.tsv")
speakers = {r["id"]: r for r in read(vote if vote.exists() else ep.path("rows_spk.tsv"))}
drafts = {r["id"]: r["jp"] for r in read(ep.root / cfg["drafts"])} if "drafts" in cfg else {}
shared = Counter(d for r in rows for d in (r.get("draft_ids") or "").split(",") if d)

readings = {r["id"]: r["jp"] for r in read(ep.root / cfg["readings"])} if "readings" in cfg else {}
cues, left_out = [], {"untimed": [], "song": [], "no_english": []}
sung, sung_open = cfg.get("sung", {}), cfg.get("sung_open", {})
missing = (sung.keys() | sung_open.keys()) - {next(iter(r.values())) for r in rows if r["start"]}
if missing:
    sys.exit(f"sung rows not timed in {cfg['table']}: {sorted(missing)}")
for r in rows:
    key = next(iter(r.values()))
    if key in sung:
        spec = sung[key]
        if not spec["evidence"] or not set(spec["voices"]) <= set(ep.speakers):
            sys.exit(f"{key}: sung rows need known voices (or []) and evidence")
        cues.append({"id": key, "kind": "song", "role": "main", "voices": spec["voices"], "speaker": lead(spec["voices"]),
                     "start": float(r["start"]), "end": float(r["end"]), "source": spec.get("jp", r[cfg["jp"]]), "target": r[cfg["en"]].strip(),
                     "speaker_status": "song", "voice_evidence": spec["evidence"]})
        continue
    if key in cfg.get("replaced_by_song", []):
        left_out["song"].append(key)
        continue
    song = r.get("kind") == "song" or "karaoke_owner" in (r.get("flags") or "")
    skip = "song" if song else "untimed" if not r["start"] else "no_english" if not r[cfg["en"]].strip() else None
    if skip:
        left_out[skip].append(key)
        continue
    ids = [d for d in (r.get("draft_ids") or "").split(",") if d]
    reviewed = bool(ids) and all(shared[d] == 1 and d in drafts for d in ids)
    draft = "".join(drafts[d] for d in ids) if reviewed else ""
    reading = readings.get(key)
    if reading == "=" and not draft:
        sys.exit(f"reviewed reading {key}: no draft of its own to accept")
    if reading:
        jp, source = draft if reading == "=" else reading, "reviewed"
    elif draft and norm(draft) == norm(r[cfg["jp"]]):
        jp, source = draft, "draft"
    else:
        jp, source = r[cfg["jp"]], cfg["jp"]
    s = speakers[key]
    cues.append({"id": key, "start": float(r["start"]), "end": float(r["end"]), "speaker": s["speaker"], "role": "main",
                 "source": apply_glossary(jp, ep.glossary), "target": r[cfg["en"]].strip(),
                 "speaker_status": s.get("status", "provisional"), "flags": r.get("flags") or "",
                 "jp_from": source})
incomplete = {}
if "unmapped" in cfg:
    for r in read(ep.root / cfg["unmapped"]):
        if r["kind"] == "speech" and r["status"] != "mapped":
            if r["status"] == "no_words":
                left_out["untimed"].append(next(iter(r.values())))
            else:
                incomplete.setdefault(r["status"], []).append(next(iter(r.values())))
song_ids = {c["id"] for c in json.loads((ep.root / cfg["songs"]).read_text(encoding="utf-8"))["cues"]} if "songs" in cfg else set()
accounted = {}
for r in read(ep.root / cfg["recovered"]) if "recovered" in cfg else []:
    key, kind = r["id"], r["class"]
    if kind not in ("recovered", "sung", "duplicate", "non_speech", "replaced", "text") or key in accounted or not r["evidence"].strip():
        sys.exit(f"recovered {key}: needs one class (recovered, sung, duplicate, non_speech, replaced, text) and evidence")
    accounted[key] = kind
    if kind in ("replaced", "text"):
        found = [c for c in cues if c["id"] == key]
        if not found:
            sys.exit(f"recovered {key}: no cue to {kind}")
        if kind == "replaced":
            cues.remove(found[0])
        else:
            found[0].update(source=r["jp"].strip() or found[0]["source"], target=r["en"].strip() or found[0]["target"])
        continue
    if kind == "duplicate" and not any(i in r["evidence"] for i in {c["id"] for c in cues} | song_ids):
        sys.exit(f"recovered {key}: a duplicate must name the cue that already carries the words")
    if kind in ("duplicate", "non_speech"):
        continue
    start, end = float(r["start"]), float(r["end"])
    if not (end > start and r["jp"].strip() and r["en"].strip()):
        sys.exit(f"recovered {key}: needs a span, Japanese and English")
    cue = {"id": key, "start": start, "end": end, "source": r["jp"].strip(), "target": r["en"].strip(), "flags": kind}
    if kind == "sung":
        cues.append(cue | {"kind": "song", "role": "main", "voices": [], "speaker": lead([]), "speaker_status": "song"})
        continue
    clash = [c for c in cues if c["start"] < end - 0.05 and start < c["end"] - 0.05]
    cues.append(cue | {"speaker": speakers[key]["speaker"], "role": "overlap" if clash else "main", "speaker_status": speakers[key]["status"], "jp_from": "recovered"})
for group in left_out.values():
    group[:] = [k for k in group if k not in accounted]
for group in incomplete.values():
    group[:] = [k for k in group if k not in accounted]
identities = ep.path("speaker_review") / "identities.tsv"
if identities.exists():
    by_id, seen = {c["id"]: c for c in cues}, set()
    words = [w for s in json.loads(ep.words.read_text(encoding="utf-8"))["segments"] for w in s["words"]]
    names = {s: v.get("self_names", []) for s, v in ep.cfg["speakers"].items()}
    for r in read(identities):
        key, speaker, basis, quote = r["id"], r["speaker"], r["basis"], r["quote"]
        c = by_id.get(key)
        if not c or key in seen or c.get("kind") == "song" or speaker not in ep.speakers or basis not in ("self_id", "user_confirmed"):
            sys.exit(f"identity {key}: needs one speech cue, a known speaker and basis self_id or user_confirmed")
        inside = [w for w in words if c["start"] - 0.01 <= (w["start"] + w["end"]) / 2 <= c["end"] + 0.01]
        problems = [text for text, bad in (
            ("quote not in the cue", not quote or quote not in c["source"]),
            ("quote does not name the speaker", basis == "self_id" and not any(n in quote for n in names[speaker])),
            ("another speaker is named in the cue", any(n in c["source"] for s, v in names.items() if s != speaker for n in v)),
            ("silence inside the cue", any(b["start"] - a["end"] > IDENTITY_GAP for a, b in zip(inside, inside[1:]))),
            ("speaker not yet present", c["start"] < ep.cfg["speakers"][speaker].get("first_seen", 0))) if bad]
        if problems:
            sys.exit(f"identity {key}: {', '.join(problems)}")
        seen.add(key)
        c.pop("voices", None)
        c.update(speaker=speaker, speaker_status=basis)
song_doc, song_path = {}, preview or cfg.get("songs")
if song_path:
    songs = ep.root / song_path if not preview else Path(preview).resolve()
    if not songs.exists():
        sys.exit(f"{ep.root.name}: song cues {song_path} are missing; nothing written")
    song_doc = json.loads(songs.read_text(encoding="utf-8"))
    cues += [{**c, "speaker": lead(c["voices"]), "speaker_status": "song"} for c in song_doc["cues"]]
for c in cues:
    if c["id"] in bounds:
        c["bounds"] = "reviewed"
english = cfg.get("english", {})
unknown = english.keys() - {c["id"] for c in cues}
if unknown:
    sys.exit(f"english overrides for unknown cues: {sorted(unknown)}")
for c in cues:
    c["target"] = english.get(c["id"], c["target"])
cues.sort(key=lambda c: (c["start"], c["end"]))
mains = [c for c in cues if c.get("role") == "main" and c.get("kind") != "song"]
for c in cues:
    if c.get("role") != "overlap" or c.get("jp_from") != "recovered":
        continue
    near = {m["speaker"] for m in mains if m["start"] - 0.201 <= c["end"] and c["start"] <= m["end"] + 0.201}
    if c["speaker"] in near:
        ranks = {n: int(v) for n, v in (item.split(":") for item in speakers[c["id"]]["rank_sums"].split())}
        c["speaker"] = min((n for n in ranks if n not in near), key=ranks.get)
        c["flags"] += ",interrupted_voice_excluded"
held = cfg.get("read_hold", {})
bad = sorted(k for k, why in held.items() if not why or k not in {c["id"] for c in cues})
if bad:
    sys.exit(f"read_hold needs a known cue and a reason: {bad}")
for c in cues:
    if c["id"] in held:
        c.update(read_hold=True, role="overlap")
out = ep.path("preview") if preview else ep.root
out.mkdir(exist_ok=True)
doc = {"source": f"{cfg['table']} + {vote.name if vote.exists() else 'rows_spk.tsv'}", "preview_only": bool(preview), "cues": cues}
(out / ("cues_preview.json" if preview else "cues.json")).write_text(json.dumps(doc, ensure_ascii=False, indent=1), encoding="utf-8")
report = {"accounted": {kind: [k for k, v in accounted.items() if v == kind] for kind in sorted(set(accounted.values()))},
          "unrecovered": left_out["untimed"], "sung_voices_unconfirmed": [c["id"] for c in cues if c.get("kind") == "song" and not c["voices"]], "sung_without_kf": [c["id"] for c in cues if c.get("kind") == "song" and not c.get("source_kf")], "sung_open": sung_open,
          "table_rows": len(rows), "incomplete_rows": incomplete, "cues": len(cues), "speaker_status": Counter(c["speaker_status"] for c in cues),
          "speakers": Counter(c["speaker"] for c in cues if "speaker" in c), "jp_from": Counter(c["jp_from"] for c in cues if "jp_from" in c),
          "en_over_84": [c["id"] for c in cues if len(c["target"]) > 84],
          "overlapping": [b["id"] for a, b in zip(cues, cues[1:]) if b["start"] < a["end"] - 0.001], "left_out": left_out}
if preview:
    speech = [c for c in cues if c.get("kind") != "song"]
    report |= {"preview_only": True, "open_speaker_cues": {s: [c["id"] for c in speech if c["speaker_status"] == s] for s in ("tie",)},
               "karaoke": {"source": preview, "staged": [c["id"] for c in song_doc["cues"]], **{k: v for k, v in song_doc.items() if k != "cues"}}}
(out / "manifest.json" if preview else ep.path("cues_report.json")).write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
print(ep.root.name, json.dumps({k: v for k, v in report.items() if k != "left_out"} | {"left_out": {k: len(v) for k, v in left_out.items()}}, ensure_ascii=False)[:900])
