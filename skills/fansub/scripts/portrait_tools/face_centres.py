"""Centre each cast portrait on a face found in the episode's cast photo (SCRFD det_10g ONNX, local, one thread).

The strongest --faces detections are named left to right by layout.json `order[<episode key>]`, which a person fills in per photo.
Writes photos.<episode key>.<name> = [centre x, centre y, square side] into <episode>/build/layout/layout.json.
The photo is layout.json `portrait_image` (relative to the episode); the episode key is build/telops/states_map.json `episode`.
Detection does not identify anyone: if extra faces outscore real ones the cast is mislabelled silently, so inspect the crops.
usage: python3 face_centres.py <det_10g.onnx> <episode_dir>... [--threshold 0.5] [--faces 4]
"""
import argparse
import json
import sys
from pathlib import Path

import numpy as np
from PIL import Image

SIZE, OVERLAP = 640, 0.4
STRIDES = (8, 16, 32)


def area(b):
    return (b[2] - b[0]) * (b[3] - b[1])


def inter(a, b):
    return max(0, min(a[2], b[2]) - max(a[0], b[0])) * max(0, min(a[3], b[3]) - max(a[1], b[1]))


def suppress(found):
    faces = []
    for score, box in sorted(found, key=lambda f: -f[0]):
        if all(inter(box, o) / (area(box) + area(o) - inter(box, o)) < OVERLAP for _, o in faces):
            faces.append((score, box))
    return faces


def decode(out, scale, threshold):
    found = []
    for stride, scores, boxes in zip(STRIDES, out[:3], out[3:6]):
        cells = SIZE // stride
        y, x = np.mgrid[:cells, :cells]
        centres = np.repeat(np.stack([x, y], -1).reshape(-1, 2) * stride, 2, axis=0)
        keep = scores[:, 0] > threshold
        d, c = boxes[keep] * stride, centres[keep]
        found += list(zip(scores[keep, 0], np.hstack([c - d[:, :2], c + d[:, 2:]]) / scale))
    return suppress(found)


def detect(session, photo, threshold):
    scale = SIZE / max(photo.size)
    canvas = Image.new("RGB", (SIZE, SIZE))
    canvas.paste(photo.resize((round(photo.width * scale), round(photo.height * scale)), Image.BILINEAR))
    blob = ((np.asarray(canvas, np.float32) - 127.5) / 128).transpose(2, 0, 1)[None]
    return decode(session.run(None, {session.get_inputs()[0].name: blob}), scale, threshold)


def main():
    import onnxruntime as ort

    p = argparse.ArgumentParser()
    p.add_argument("model", type=Path)
    p.add_argument("episodes", type=Path, nargs="+")
    p.add_argument("--threshold", type=float, default=0.5)
    p.add_argument("--faces", type=int, default=4)
    a = p.parse_args()
    options = ort.SessionOptions()
    options.intra_op_num_threads = 1
    session = ort.InferenceSession(str(a.model), options, providers=["CPUExecutionProvider"])
    for ep in (e.resolve() for e in a.episodes):
        path = ep / "build/layout/layout.json"
        layout = json.loads(path.read_text(encoding="utf-8"))
        number = str(json.loads((ep / "build/telops/states_map.json").read_text(encoding="utf-8"))["episode"])
        faces = detect(session, Image.open(ep / layout["portrait_image"]).convert("RGB"), a.threshold)
        if len(faces) < a.faces:
            sys.exit(f"{ep.name}: {len(faces)} faces above {a.threshold}")
        chosen = sorted(faces[:a.faces], key=lambda f: f[1][0])
        layout.setdefault("photos", {})[number] = {}
        for name, (score, (x0, y0, x1, y1)) in zip(layout["order"][number], chosen):
            side = round(max(x1 - x0, y1 - y0) * layout["bubble"]["face_zoom"] / 2) * 2
            layout["photos"][number][name] = [round(float(x0 + x1) / 2), round(float(y0 + y1) / 2), int(side)]
            print(ep.name, number, name, f"score {score:.3f}", "face", layout["photos"][number][name], f"detections {len(faces)}")
        path.write_text(json.dumps(layout, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
