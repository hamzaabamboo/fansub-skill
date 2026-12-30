"""Throw-away episode stage for running the portrait composer on a different cue file or time window without touching the episode's build/layout.

The stage links assets, fonts, build/telops and build/src and copies build/layout/layout.json, so composer outputs (bubbles, composed.ass) land in the stage.
"""
import shutil
import subprocess
import sys
from pathlib import Path

LINKED = ("assets", "fonts", "build/telops", "build/src")


def make_stage(ep_root, stage, linked=LINKED):
    (stage / "build/layout").mkdir(parents=True)
    shutil.copy(ep_root / "build/layout/layout.json", stage / "build/layout/layout.json")
    for rel in linked:
        if (ep_root / rel).exists():
            (stage / rel).parent.mkdir(parents=True, exist_ok=True)
            (stage / rel).symlink_to(ep_root / rel)


def composer(ep_cfg, workspace):
    configured = ep_cfg.get("composer")
    return workspace / configured if configured else Path(__file__).resolve().parents[1] / "compose.py"


def compose_ass(ep_root, cues, out, composer_path, timeout=60):
    import tempfile

    with tempfile.TemporaryDirectory(dir=out.parent) as tmp:
        stage = Path(tmp) / ep_root.name
        make_stage(ep_root, stage)
        done = subprocess.run([sys.executable, str(composer_path), str(stage), "ass", str(cues)], capture_output=True, text=True, timeout=timeout)
        if done.returncode:
            sys.exit(f"compose.py: {done.stderr.strip()}")
        shutil.copy(stage / "build/layout/composed.ass", out)
