"""graphics.config.json: the typeset parameters of the generated-graphics pipeline (every episode-specific number lives here).

Location: <episode_dir>/build/graphics/graphics.config.json; all pipeline files are read from and written to that folder.
Keys (see examples/sehasu/graphics.config.example.json):
  video          full-resolution master, relative to the episode directory
  inventory      tab-separated instances (default inventory.tsv): id kind first last box ink edge speaker jp en
  kinds_file     tracker kinds.json (default kinds.json), the file graphic_track.py reads; every inventory kind must exist there and here
  fonts          {"round": family, "serif": family}; the families must be present in <episode_dir>/fonts
  kinds          per tracker kind: skill_kind (talk|card|narration|comment|plate_role|plate_name), form (caption|boxed), family, stack,
                 ink/edge/edge_width, cap, height, squeeze, rigid, lines, cover (fixed|bubble), notch, entry_rule (sliding|title|plate),
                 soft, speech, hinted, motion_blur, normalise_fill, caption {size, min_size, room_min, gap}
  stacks         caption layer stacks {name: [{drop: [fraction, minimum], fill, edge, bord: [stroke multiple, add]}]}; fill/edge may be "row"
  covers         fixed {id: [x,y,w,h]}, plates [{role, name, x, y, w}], centred {ids, y, w, h}, flag {ids, rect}, bubble {band, corner}
  panel_titles   {title id: body id}: the title takes the body's motion and fade
  chains         {short id: long id}: progressive captions, the short one ends where the long one starts
  fades          {id: [first, last]}: reviewed fade-out spans (frames)
  lines, accents, splits, anchors, stack_above, skip_layers, drops, talk_floor, fade_floor, coverage_notes: per-id overrides
"""
import json
from pathlib import Path

import _bootstrap
from graphic_video import Source, read_inventory

DEFAULT_STACKS = {
    "talk": [{"drop": [0.07, 3], "fill": "&H00000000&", "edge": "&H00000000&", "bord": [2, 0]},
             {"drop": [0, 0], "fill": "&H00FFFFFF&", "edge": "&H00FFFFFF&", "bord": [2, 0]},
             {"drop": [0, 0], "fill": "row", "edge": "&H00000000&", "bord": [1, 0]}],
    "plain": [{"drop": [0, 0], "fill": "&H00FFFFFF&", "edge": "&H00303030&", "bord": [0, 2]}],
}
KIND_DEFAULTS = {"form": "boxed", "family": "round", "stack": "plain", "cover": "fixed", "cap": 96, "height": 1.12, "squeeze": 1.0}
REQUIRED = ("video", "fonts", "kinds")
SKILL_KINDS = {"talk", "card", "narration", "comment", "plate_role", "plate_name"}


class Graphics:
    def __init__(self, episode_dir):
        self.episode = Path(episode_dir).resolve()
        self.out = self.episode / "build" / "graphics"
        path = self.out / "graphics.config.json"
        if not path.is_file():
            raise SystemExit(f"{path} not found (copy examples/sehasu/graphics.config.example.json)")
        self.cfg = json.loads(path.read_text(encoding="utf-8"))
        missing = [k for k in REQUIRED if k not in self.cfg]
        if missing:
            raise SystemExit(f"{path.name} lacks {missing}")
        self.video = self.episode / self.cfg["video"]
        self.fonts = self.episode / "fonts"
        self.inventory_path = self.out / self.cfg.get("inventory", "inventory.tsv")
        self.kinds_path = self.out / self.cfg.get("kinds_file", "kinds.json")
        self.stacks = DEFAULT_STACKS | self.cfg.get("stacks", {})
        self.covers = self.cfg.get("covers", {})
        self.fixed = {k: tuple(v) for k, v in self.covers.get("fixed", {}).items()}
        for plate in self.covers.get("plates", []):
            x, y, w = plate["x"], plate["y"], plate["w"]
            self.fixed[plate["role"]] = (x, y - 54, w, 52)
            self.fixed[plate["name"]] = (x, y, w, 69)
        self.centred = {key: self.covers["centred"] for key in self.covers.get("centred", {}).get("ids", [])}
        self.flags = set(self.covers.get("flag", {}).get("ids", []))
        self.flag_rect = tuple(self.covers.get("flag", {}).get("rect", ()))

    def get(self, key, default=None):
        return self.cfg.get(key, default)

    def kind(self, name):
        if name not in self.cfg["kinds"]:
            raise SystemExit(f"kind '{name}' has no entry in graphics.config.json kinds")
        out = KIND_DEFAULTS | self.cfg["kinds"][name]
        if out.get("skill_kind") not in SKILL_KINDS:
            raise SystemExit(f"kind '{name}' skill_kind must be one of {sorted(SKILL_KINDS)}")
        return out

    def family(self, kind):
        return self.cfg["fonts"][self.kind(kind)["family"]]

    def source(self):
        return Source(self.video)

    def inventory(self):
        rows = read_inventory(self.inventory_path)
        kinds = json.loads(self.kinds_path.read_text(encoding="utf-8")) if self.kinds_path.is_file() else {}
        for row in rows:
            self.kind(row["kind"])
            if kinds and row["kind"] not in kinds:
                raise SystemExit(f"{row['id']}: kind '{row['kind']}' missing from {self.kinds_path.name}")
        return rows

    def json(self, name, default=None):
        path = self.out / name
        if path.is_file():
            return json.loads(path.read_text(encoding="utf-8"))
        if default is None:
            raise SystemExit(f"{path} not found; run the stage that writes it first")
        return default

    def write(self, name, data):
        (self.out / name).write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
