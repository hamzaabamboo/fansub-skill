"""Candidate record and export for a gated variant (variants.py output). Never marks a release accepted.

  prepare <variant> [--replace]   require every gates.json error list empty, every dialogue/graphics cps pass, unchanged source hashes and the
                                  known-issues file; copy variant.ass/srt to <dir>/<variant>-candidate/input.* and write manifest.json (hashes of ASS,
                                  source video and audio, weak ids, flagged cover count from build/graphics/contain.json when present)
  check <variant> <video.mp4>     hash-tied structure/audio/decode/frame checks: runs candidate_checks.py into the same folder (checks.json)
  export <variant> <video.mp4>    copy input.ass/srt next to the episode as <stem>.<label>-<variant>.ass/srt and move the video to .mp4;
                                  existing exports must equal the recorded last-exported hashes, else it aborts
episode.json `variants`: dir, label (default v1), known_issues (relative to the episode directory).
usage: run.sh sehasu_dialogue/candidate.py <episode_dir> prepare|check|export <variant> [video.mp4] [--replace]
"""
import hashlib
import json
import shutil
import subprocess
import sys
import time
from pathlib import Path

import _bootstrap
from kit import episode

SCRIPTS = _bootstrap.SCRIPTS
GATE_LISTS = ("row_errors", "timing_errors", "layout_errors", "graphics_errors")


def digest(path):
    value = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            value.update(block)
    return value.hexdigest()


def stem(ep, variant):
    return f"{ep.stem}.{ep.cfg['variants'].get('label', 'v1')}-{variant.replace('-', '')}"


def folders(ep, variant):
    root = ep.root / ep.cfg["variants"]["dir"]
    return root, root / variant, root / f"{variant}-candidate"


def flagged_covers(ep):
    path = ep.root / "build" / "graphics" / "contain.json"
    if not path.is_file():
        return None
    return sum(bool(v["bad"]) for v in json.loads(path.read_text(encoding="utf-8")).values())


def prepare(ep, variant, replace):
    root, folder, destination = folders(ep, variant)
    gates = json.loads((folder / "gates.json").read_text(encoding="utf-8"))
    failed = {k: gates[k] for k in GATE_LISTS if gates[k]}
    if failed:
        sys.exit(f"variant {variant} has gate errors: {failed}")
    if gates["dialogue_cps_pass"] != gates["cues"] or gates["graphics_cps_pass"] != len(gates["graphics_cps"]):
        sys.exit(f"variant {variant} has cps failures")
    for suffix in ("ass", "srt"):
        if digest(folder / f"variant.{suffix}") != gates.get(f"{suffix}_sha256"):
            sys.exit(f"variant.{suffix} changed since its gates ran; regenerate the variant")
    for path, expected in json.loads((root / "source-hashes.json").read_text(encoding="utf-8")).items():
        if digest(path) != expected:
            sys.exit(f"{path} changed since variants.py ran")
    issues = ep.root / ep.cfg["variants"]["known_issues"]
    if not issues.is_file():
        sys.exit(f"known issues file {issues} is required beside a candidate")
    destination.mkdir(parents=True, exist_ok=True)
    manifest_path = destination / "manifest.json"
    previous = json.loads(manifest_path.read_text(encoding="utf-8")) if manifest_path.exists() else None
    for suffix in ("ass", "srt", "mp4"):
        target = ep.root / f"{stem(ep, variant)}.{suffix}"
        if target.exists():
            if not (replace and previous):
                sys.exit(f"candidate export already exists: {target}")
            expected = previous.get(f"exported_{suffix}_sha256")
            if digest(target) != expected:
                sys.exit(f"existing candidate changed: {target}")
    for suffix in ("ass", "srt"):
        shutil.copyfile(folder / f"variant.{suffix}", destination / f"input.{suffix}")
    manifest = {"candidate": True, "release_accepted": False, "variant": variant, "started_unix": time.time(),
                "ass_sha256": digest(destination / "input.ass"), "srt_sha256": digest(destination / "input.srt"), "input_ass": str(destination / "input.ass"),
                "weak_ids": gates["weak_ids"],
                **{f"exported_{suffix}_sha256": previous.get(f"exported_{suffix}_sha256") if previous else None for suffix in ("ass", "srt", "mp4")},
                "flagged_covers": flagged_covers(ep), "source_sha256": digest(ep.video), "audio_sha256": digest(ep.audio)}
    manifest_path.write_text(json.dumps(manifest, indent=1), encoding="utf-8")
    print(f"CANDIDATE {variant}: {len(gates['weak_ids'])} unresolved speakers, {manifest['flagged_covers']} flagged covers; not release acceptance")


def check(ep, variant, video):
    _, _, destination = folders(ep, variant)
    manifest = json.loads((destination / "manifest.json").read_text(encoding="utf-8"))
    if digest(destination / "input.ass") != manifest["ass_sha256"]:
        sys.exit("input.ass changed since prepare")
    subprocess.run([sys.executable, str(SCRIPTS / "candidate_checks.py"), str(ep.video), str(ep.audio), str(video), str(destination / "input.ass"), str(destination)], check=True)


def export(ep, variant, video):
    _, _, destination = folders(ep, variant)
    manifest = json.loads((destination / "manifest.json").read_text(encoding="utf-8"))
    if digest(destination / "input.ass") != manifest["ass_sha256"]:
        sys.exit("input.ass changed since prepare")
    if digest(destination / "input.srt") != manifest["srt_sha256"]:
        sys.exit("input.srt changed since prepare")
    checks_path = destination / "checks.json"
    if not checks_path.is_file():
        sys.exit("candidate check is required before export")
    checks = json.loads(checks_path.read_text(encoding="utf-8"))
    expected = {"candidate_sha256": digest(video), "ass_sha256": manifest["ass_sha256"],
                "source_sha256": manifest["source_sha256"], "audio_sha256": manifest["audio_sha256"], "full_decode_exit": 0}
    if any(checks.get(key) != value for key, value in expected.items()):
        sys.exit("candidate checks are stale or failed; run check on the current inputs and video")
    for suffix in ("ass", "srt", "mp4"):
        target = ep.root / f"{stem(ep, variant)}.{suffix}"
        if target.exists() and digest(target) != manifest.get(f"exported_{suffix}_sha256"):
            sys.exit(f"{target} is not the previously exported candidate")
    for suffix in ("ass", "srt"):
        target = ep.root / f"{stem(ep, variant)}.{suffix}"
        shutil.copyfile(destination / f"input.{suffix}", target)
    Path(video).replace(ep.root / f"{stem(ep, variant)}.mp4")
    manifest.update({f"exported_{suffix}_sha256": manifest[f"{suffix}_sha256"] for suffix in ("ass", "srt")})
    manifest["exported_mp4_sha256"] = checks["candidate_sha256"]
    manifest["exported_unix"] = time.time()
    (destination / "manifest.json").write_text(json.dumps(manifest, indent=1), encoding="utf-8")


def main():
    ep = episode()
    args = [a for a in sys.argv[2:] if a != "--replace"]
    if len(args) < 2 or args[0] not in ("prepare", "check", "export"):
        sys.exit(__doc__)
    action, variant = args[:2]
    if action == "prepare":
        prepare(ep, variant, "--replace" in sys.argv)
    elif len(args) != 3:
        sys.exit(__doc__)
    else:
        {"check": check, "export": export}[action](ep, variant, args[2])


if __name__ == "__main__":
    main()
